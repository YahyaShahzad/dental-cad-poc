"""Local model narrative: fact markers, semantic validation, section fallback, time budget. No real inference."""
import json

import pytest

from app.report import generate, guardrails, narrative, writer
from app.report.ollama import LocalModelError, Ollama

from .test_report import CASE, local_stub, sheet


def markers(user: str) -> list[str]:
    return json.loads(user)["required_markers"]


def good(system, user, schema=None, timeout=None):
    return json.dumps({"paragraphs": [f"This section cites {', '.join(markers(user))}."]})


def stub(complete, monkeypatch, name="stub"):
    monkeypatch.setitem(writer.PROVIDERS, name, lambda: narrative.NarrativeWriter(name, complete, "local-stub"))


def ids(source, *keys):
    return [source.by_key(k)["id"] for k in keys]


def required(source, section):
    return [fid for group in guardrails.section_facts(source.items)[section] for fid in group]


def test_narrative_inserts_trusted_values_reasons_and_scopes(monkeypatch):
    source = sheet()
    prompts = []

    def complete(system, user, schema=None, timeout=None):
        prompts.append(user)
        return good(system, user)

    stub(complete, monkeypatch)
    sections, log = generate.write_sections(source.items, "stub")
    assert log["mode"] == "local_llm" and log["fallback_sections"] == [] and log["reason"] is None
    assert len(prompts) == 10 and log["metrics"]["validation_success_rate"] == 1.0
    text = " ".join(sections["dimensions"])
    full = source.by_key("dimensions.full_region.mesiodistal_width")
    assert f"12.73 native scan units (low confidence; full tooth region) [{full['id']}]" in text
    assert "10.23 native scan units (low confidence; largest connected component)" in text
    assert f"unavailable [{source.by_key('dimensions.full_region.visible_crown_height')['id']}]" in text
    assert "Recorded reason for" in text and "Disconnected fragments." in text
    assert "Joined along 2.4 native scan units" in " ".join(sections["contacts"])
    joined = " ".join(prompts)
    assert all(s not in joined for s in ("Private Patient", "raw scan data", "Private text", "Disconnected fragments"))
    html = generate.render_html(CASE, source.items, sections, log, "fixture")
    assert "(local AI, fact-checked)" in html and "local language model wrote the explanatory text" in html


def bad_sentence(source, case):
    md, lc_md, area, height = ids(source, "dimensions.full_region.mesiodistal_width",
                                  "dimensions.largest_component.mesiodistal_width",
                                  "dimensions.full_region.tooth_surface_area",
                                  "dimensions.full_region.visible_crown_height")
    return {
        "digit": ("dimensions", "The width is about 12.7 units."),
        "number_word": ("dimensions", "There are three fragments."),
        "unit": ("dimensions", f"The full region mesiodistal width is {{{md}}} mm."),
        "confidence": ("dimensions", f"The full region mesiodistal width {{{md}}} is reliable."),
        "absent": ("dimensions", f"The visible crown height {{{height}}} is absent."),
        "measured_claim": ("dimensions", f"The visible crown height {{{height}}} was measured."),
        "scope": ("dimensions", f"The largest connected component mesiodistal width is {{{md}}}."),
        "metric": ("dimensions", f"The buccolingual width is {{{md}}}."),
        "direction": ("dimensions", f"The largest component mesiodistal width {{{lc_md}}} is wider than the full region "
                                    f"mesiodistal width {{{md}}}."),
        "units_compare": ("dimensions", f"The value {{{md}}} is larger than {{{area}}}."),
        "single_compare": ("dimensions", f"The full region mesiodistal width {{{md}}} is larger."),
        "clinical": ("dimensions", "The tooth needs treatment before a crown can fit."),
        "markup": ("dimensions", "See https://example.org for details."),
        "foreign_marker": ("dimensions", f"The gum line is {{{source.by_key('gum.length')['id']}}}."),
        "side": ("contacts", f"The distal contact gap is {{{source.by_key('contact.mesial.gap')['id']}}}."),
        "module": ("margin", f"The margin length is {{{source.by_key('gum.length')['id']}}}."),
        "status": ("segmentation", f"The number of segmented teeth {{{source.by_key('seg.teeth_count')['id']}}} "
                                   f"is uncertain."),
        "no_issues": ("technician_review", "There are no issues for the technician."),
    }[case]


@pytest.mark.parametrize("case", ["digit", "number_word", "unit", "confidence", "absent", "measured_claim", "scope",
                                  "metric", "direction", "units_compare", "single_compare", "clinical", "markup",
                                  "foreign_marker", "side", "module", "status", "no_issues"])
def test_validator_rejects_wrong_meaning(case):
    source = sheet()
    section, sentence = bad_sentence(source, case)
    rest = " ".join("{" + f + "}" for f in required(source, section))
    with pytest.raises(guardrails.InvalidDraft):
        narrative.render_section([sentence, f"The section also cites {rest}."], section, source.items)


def test_validator_requires_every_marker_and_accepts_supported_comparison():
    source = sheet()
    req = required(source, "dimensions")
    with pytest.raises(guardrails.InvalidDraft, match="missing"):
        narrative.render_section([f"Cites {', '.join('{' + f + '}' for f in req[:-1])}."], "dimensions", source.items)
    md, lc_md = ids(source, "dimensions.full_region.mesiodistal_width", "dimensions.largest_component.mesiodistal_width")
    prose = [f"The largest connected component mesiodistal width {{{lc_md}}} is narrower than the full region "
             f"mesiodistal width {{{md}}}, so fragments widen the full region and both values are uncertain.",
             f"The section also cites {', '.join('{' + f + '}' for f in req)}."]
    text = " ".join(narrative.render_section(prose, "dimensions", source.items))
    assert "10.23 native scan units (low confidence; largest connected component)" in text


def test_millimetres_only_with_declared_evidence():
    declared, native = sheet(declared=True), sheet()
    for source, ok in ((declared, True), (native, False)):
        prose = [f"Lengths are reported in millimetres; cites {', '.join('{' + f + '}' for f in required(source, 'reliability'))}."]
        if ok:
            assert narrative.render_section(prose, "reliability", source.items)
        else:
            with pytest.raises(guardrails.InvalidDraft):
                narrative.render_section(prose, "reliability", source.items)


def test_failed_section_falls_back_alone(monkeypatch):
    source = sheet()

    def complete(system, user, schema=None, timeout=None):
        if json.loads(user)["section"] == guardrails.TITLES["dimensions"]:
            return json.dumps({"paragraphs": ["All dimensions are accurate."]})
        return good(system, user)

    stub(complete, monkeypatch)
    sections, log = generate.write_sections(source.items, "stub")
    template = writer.TemplateWriter().draft(source.items)
    assert log["mode"] == "local_llm" and log["fallback_sections"] == ["dimensions"]
    assert sections["dimensions"] == template["dimensions"] and sections["margin"] != template["margin"]
    assert len(log["sections"]["dimensions"]["attempts"]) == 2
    assert log["metrics"]["validation_success_rate"] == pytest.approx(9 / 11, abs=1e-3)
    assert "1 of 10 sections use template text" in log["reason"]


def test_runtime_failure_stops_model_use(monkeypatch):
    source = sheet()
    calls = []

    def complete(system, user, schema=None, timeout=None):
        calls.append(user)
        if len(calls) == 3:
            raise LocalModelError("The local Ollama runtime is unavailable or timed out.")
        return good(system, user)

    stub(complete, monkeypatch)
    sections, log = generate.write_sections(source.items, "stub")
    assert len(calls) == 3 and log["mode"] == "local_llm" and log["metrics"]["ai_sections"] == 2
    assert "timed out" in log["reason"]


def test_time_budget_limits_calls(monkeypatch):
    source = sheet()
    calls = []
    monkeypatch.setattr(generate, "get_settings", lambda: type("S", (), {"report_llm_budget_s": 1.0})())
    stub(lambda *a, **k: calls.append(1) or good(*a), monkeypatch)
    sections, log = generate.write_sections(source.items, "stub")
    assert calls == [] and log["mode"] == "template_fallback" and "budget" in log["reason"]
    assert sections == writer.TemplateWriter().draft(source.items)


def test_ollama_narrative_request_is_bounded(monkeypatch):
    source = sheet(fragmented=False)
    section = "case_overview"
    reply = {"paragraphs": [f"This report covers case {{{source.by_key('case.number')['id']}}}, tooth "
                            f"{{{source.by_key('case.target_fdi')['id']}}} in the {{{source.by_key('case.jaw')['id']}}} jaw."]}
    with local_stub({"message": {"content": json.dumps(reply)}, "eval_count": 40, "prompt_eval_count": 300}) as (url, requests):
        w = narrative.NarrativeWriter("ollama", Ollama(url, "local-stub:3b", 5, num_ctx=4096, num_predict=768,
                                                       num_thread=6), "local-stub:3b")
        paragraphs, stats = w.draft_section(source.items, section)
    route, payload = requests[0]
    assert route == "/api/chat" and payload["keep_alive"] == "2m"
    assert payload["options"]["num_ctx"] == 4096 and payload["options"]["num_predict"] == 768
    assert payload["format"]["properties"]["paragraphs"]["maxItems"] == narrative.MAX_PARAGRAPHS
    assert stats["eval_count"] == 40 and paragraphs[0].startswith("This report covers case 1042 [")
