"""ReportWriter implementations for a fixed template and a local model plan."""
import json
import re
from collections.abc import Callable
from typing import Protocol

from ..config import get_settings
from . import guardrails
from .ollama import LocalModelError, Ollama

SECTIONS = tuple(guardrails.TITLES)
PROMPT_VERSION = "report-plan-2"
SYSTEM_PROMPT = """Organize a technical research report from the supplied structured facts.
For each section, return an array of paragraphs with only a lead and a list of fact IDs.
Choose the paragraph grouping, ordering and a suitable lead from the supplied lead choices.
Use every required fact in its designated section exactly once. Use an empty array for a section with no required facts.
The review lead requires a flagged status. The scopes lead requires facts from both measurement scopes in that paragraph.
Return JSON with sections as its only top-level property. Do not write free text or reproduce values, units, or measurements."""


class ReportWriter(Protocol):
    name: str

    def draft(self, facts: list[dict], feedback: str | None = None) -> dict[str, list[str]]: ...


class TemplateWriter:
    name = "template"

    def draft(self, facts: list[dict], feedback=None) -> dict[str, list[str]]:
        coverage = guardrails.section_facts(facts)
        plan = {section: [{"lead": "direct", "facts": refs} for refs in groups] for section, groups in coverage.items()}
        return guardrails.render_plan({"sections": plan}, facts)


def _model_fact(fact: dict) -> dict:
    value = fact["value"]
    # All eligible text values are controlled enums or fixed statements. Warning
    # text and caller-supplied provenance are restored by the renderer only.
    if isinstance(value, str) and not (
        (fact["key"] in ("case.jaw", "gum.closed", "margin.edited", "dimensions.unit_evidence")
         and value in ("lower", "upper", "yes", "no", "unconfirmed", "declared", "verified"))
        or (fact["group"] == "method" and value in guardrails.MODEL_CARD["limitations"])
    ):
        value = None
    flags = [flag for flag in fact.get("warning_codes", []) if re.fullmatch(r"[a-z_]{1,50}", flag)]
    return {k: fact[k] for k in ("id", "group", "label", "unit", "status", "metric", "scope")
            if k in fact} | {"value": value, "warning_codes": flags}


class LLMReportWriter:
    def __init__(self, provider: str, complete: Callable[[str, str], str], model: str | None = None):
        self.provider, self.complete, self.model = provider, complete, model
        self.name = f"llm:{provider}"

    def user_prompt(self, facts: list[dict], feedback: str | None = None) -> str:
        coverage = guardrails.section_facts(facts)
        required = {section: [fid for part in groups for fid in part] for section, groups in coverage.items()}
        refs = {fid for group in required.values() for fid in group}
        payload = {
            "required_facts_by_section": required,
            "lead_choices": guardrails.LEADS,
            "facts": [_model_fact(f) for f in facts if f["id"] in refs],
        }
        if feedback:
            payload["validation_feedback"] = feedback
        return json.dumps(payload, ensure_ascii=False)

    def draft(self, facts: list[dict], feedback=None) -> dict[str, list[str]]:
        text = self.complete(SYSTEM_PROMPT, self.user_prompt(facts, feedback))
        try:
            plan = json.loads(text)
        except (ValueError, TypeError) as exc:
            raise guardrails.InvalidDraft("The model did not return a JSON report plan.") from exc
        return guardrails.render_plan(plan, facts)


def _ollama():
    from .narrative import NarrativeWriter
    settings = get_settings()
    complete = Ollama(settings.report_ollama_url, settings.report_ollama_model, settings.report_ollama_timeout_s,
                      num_ctx=getattr(settings, "report_ollama_num_ctx", 4096),
                      num_predict=getattr(settings, "report_ollama_num_predict", 768),
                      num_thread=getattr(settings, "report_ollama_num_thread", 0),
                      keep_alive=getattr(settings, "report_ollama_keep_alive", "2m"))
    return NarrativeWriter("ollama", complete, complete.model)


# A provider returns a NarrativeWriter (section prose with fact markers) or an LLMReportWriter (plan only).
PROVIDERS: dict[str, Callable[[], object]] = {"ollama": _ollama}


def get_writer(provider: str) -> ReportWriter:
    if not provider:
        return TemplateWriter()
    factory = PROVIDERS.get(provider)
    if factory is None:
        raise LocalModelError("The configured local report provider is unavailable.")
    return factory()
