"""Build and store a grounded report from the selected tooth's saved results."""
import html
import logging
import time
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.models import Case, Job
from ..gateways.storage import get_storage, job_result_key, scan_metadata_key, seg_key
from ..services import case_service, dimensions_service
from . import facts as facts_mod
from . import guardrails, writer
from .ollama import LocalModelError, LocalModelTimeout

logger = logging.getLogger(__name__)

DISCLAIMER = ("Research prototype. Not a medical device. Results are not clinically validated. "
              "A local language model wrote the explanatory text from the source facts only. Every value, unit, "
              "status and scope is inserted from those facts, and the text passed automatic fact and wording checks.")
DISCLAIMER_TEMPLATE = ("Research prototype. Not a medical device. Results are not clinically validated. "
                       "Text generated from a fixed template from the measured values below.")
BADGE = {"measured": "measured", "estimated": "estimated", "low_confidence": "low confidence",
         "unavailable": "unavailable"}


def collect(db: Session, case: Case) -> tuple[dict, dict | None, dict, dict]:
    st = get_storage()
    jobs = list(case.jobs)
    latest = case_service.latest_by_key(jobs)
    case_d = {"case_number": case.case_number, "target_fdi": case.target_fdi, "material": case.material,
              "shade": case.shade, "restoration": case.restoration,
              "scans": [{"jaw": s.jaw, "metadata": st.get_json_or_none(scan_metadata_key(case.case_id, s.scan_id))}
                        for s in case.scans]}
    jaw = case_service.jaw_of_fdi(case.target_fdi)
    scan = next((s for s in case.scans if s.jaw == jaw), None)
    seg_job = latest.get(("segmentation", str(scan.scan_id))) if scan else None
    seg = (st.get_json_or_none(seg_key(seg_job.job_id, "summary.json"))
           if seg_job and seg_job.status == "succeeded" else None)
    case_d["jaw"] = scan.jaw if scan else None

    def current_result(result):
        if result is None or not seg_job or not scan or seg_job.status != "succeeded":
            return None
        inputs = result.get("inputs") or {}
        if (inputs.get("target_fdi"), inputs.get("scan_id"), inputs.get("segmentation_job_id")) != (
                case.target_fdi, str(scan.scan_id), str(seg_job.job_id)):
            return {"status": "unavailable", "reason": "The saved result does not match the current tooth and segmentation."}
        return result

    mods, job_ids = {}, {}
    for m in ("gumline", "margin", "contacts", "insertion", "undercut"):
        j = latest.get((m, None))
        mods[m] = current_result(st.get_json_or_none(job_result_key(j.job_id))) if j and j.status in ("succeeded", "failed") else None
        job_ids[m] = str(j.job_id) if j else None
    dimension_job = dimensions_service.current(case, jobs)
    mods["dimensions"] = dimensions_service.result_for(dimension_job)
    job_ids["dimensions"] = str(dimension_job.job_id) if mods["dimensions"] else None
    if case.designs:  # an edited margin (latest design) wins over the detected one
        d = max(case.designs, key=lambda d: d.version)
        if d.margin_key:
            edited = current_result(st.get_json_or_none(d.margin_key))
            if edited and edited.get("values", {}).get("edited_by_user"):
                mods["margin"] = edited
    return case_d, seg, mods, job_ids


def write_sections(facts: list[dict], provider: str) -> tuple[dict, dict]:
    template = writer.TemplateWriter().draft(facts)
    log = {"writer": "template", "prompt_version": writer.PROMPT_VERSION, "attempts": [], "fallback_sections": [],
           "mode": "template", "provider": provider or None, "model": None, "reason": None}
    if not provider:
        log["attempts"].append({"errors": {}})
        return template, log
    try:
        w = writer.get_writer(provider)
        log["model"] = getattr(w, "model", None)
        if hasattr(w, "draft_section"):
            return _write_narrative(w, facts, template, log)
        feedback = None
        for _ in range(2):
            try:
                sections = w.draft(facts, feedback)
            except guardrails.InvalidDraft as exc:
                feedback = str(exc)
                log["attempts"].append({"errors": {"validation": [feedback]}})
            else:
                log["attempts"].append({"errors": {}})
                log.update(writer=w.name, mode="local_llm")
                return sections, log
        reason = "The local model draft did not pass fact validation."
    except LocalModelError as exc:
        reason = str(exc)
        log["attempts"].append({"errors": {"runtime": [reason]}})
    except Exception:
        logger.exception("Unexpected local report provider failure")
        reason = "The local report provider could not generate a draft."
        log["attempts"].append({"errors": {"runtime": [reason]}})
    log.update(mode="template_fallback", reason=reason, fallback_sections=list(writer.SECTIONS))
    return template, log


MIN_SECTION_S = 20.0  # do not start a model call with less time than this left in the budget


def _write_narrative(w, facts: list[dict], template: dict, log: dict) -> tuple[dict, dict]:
    """One model call per section, one retry with validator feedback, then template text for that section only.
    A runtime failure (unreachable, timeout, refused) stops model use for the remaining sections."""
    from . import narrative
    settings = get_settings()
    budget = float(getattr(settings, "report_llm_budget_s", 1200.0))
    started = time.monotonic()
    required = guardrails.section_facts(facts)
    out, per_section, stop = {}, {}, None
    log.update(prompt_version=narrative.PROMPT_VERSION, writer=w.name)
    for section in writer.SECTIONS:
        entry = {"source": "template", "attempts": []}
        per_section[section] = entry
        out[section] = template[section]
        if not any(required[section]):
            entry["reason"] = "no source facts"
            continue
        if stop:
            entry["reason"] = stop
            continue
        feedback = None
        for _ in range(2):
            remaining = budget - (time.monotonic() - started)
            if remaining < MIN_SECTION_S:
                stop = entry["reason"] = "report time budget reached"
                break
            call_started = time.monotonic()
            try:
                paragraphs, stats = w.draft_section(facts, section, feedback, timeout=remaining)
            except guardrails.InvalidDraft as exc:
                feedback = str(exc)
                entry["attempts"].append({"valid": False, "error": feedback[:600],
                                          **(getattr(w.complete, "last_stats", None) or {}),
                                          "seconds": round(time.monotonic() - call_started, 2)})
                entry["reason"] = "model text failed validation twice"
                continue
            except LocalModelTimeout as exc:  # this section only; no retry, later sections may still fit
                entry["reason"] = str(exc)
                entry["attempts"].append({"valid": False, "runtime_error": str(exc),
                                          "seconds": round(time.monotonic() - call_started, 2)})
                break
            except LocalModelError as exc:
                stop = entry["reason"] = str(exc)
                entry["attempts"].append({"valid": False, "runtime_error": str(exc)})
                break
            entry["attempts"].append({"valid": True, **stats})
            entry.update(source="llm", reason=None)
            out[section] = paragraphs
            break
    ai = [s for s, e in per_section.items() if e["source"] == "llm"]
    fallback = [s for s in writer.SECTIONS if s not in ai]
    attempts = [a for e in per_section.values() for a in e["attempts"]]
    log["attempts"] = [{"section": s, **a} for s, e in per_section.items() for a in e["attempts"]]
    log["sections"] = per_section
    log["fallback_sections"] = fallback
    log["metrics"] = {
        "duration_s": round(time.monotonic() - started, 1),
        "model_calls": len(attempts),
        "valid_calls": sum(a.get("valid", False) for a in attempts),
        "validation_success_rate": round(sum(a.get("valid", False) for a in attempts) / len(attempts), 3)
        if attempts else None,
        "ai_sections": len(ai), "template_sections": len(fallback),
        "eval_tokens": sum(a.get("eval_count", 0) for a in attempts),
        "prompt_tokens": sum(a.get("prompt_eval_count", 0) for a in attempts),
    }
    if not ai:
        log.update(mode="template_fallback", writer="template",
                   reason=stop or "The local model text did not pass fact validation.")
    else:
        log["mode"] = "local_llm"
        if fallback:
            model_failed = [s for s in fallback if per_section[s].get("reason") != "no source facts"]
            log["reason"] = (f"{len(model_failed)} of {len(writer.SECTIONS)} sections use template text"
                             f" ({'; '.join(sorted({per_section[s]['reason'] for s in model_failed}))})."
                             if model_failed else None)
    return out, log


def render_html(case_d: dict, facts: list[dict], sections: dict, log: dict, model_version: str | None) -> str:
    e = html.escape
    llm = log["mode"] == "local_llm"
    rows = "".join(
        f"<tr><td>{e(f['id'])}</td><td>{e(f['label'])}</td><td>{e(str(f['value'])) if f['value'] is not None else 'Unavailable'}"
        f"{(' ' + e(guardrails.display_unit(f['unit']))) if f.get('unit') and f['value'] is not None else ''}</td>"
        f"<td><span class='b {e(f['status'])}'>{e(BADGE[f['status']])}</span></td>"
        f"<td>{e(f.get('reason') or '')}</td></tr>" for f in facts)
    body = ""
    for s in writer.SECTIONS:
        tag = (" <small>(template text)</small>" if s in log.get("fallback_sections", [])
               else " <small>(local AI, fact-checked)</small>" if llm else "")
        body += f"<h2>{e(guardrails.TITLES[s])}{tag}</h2>" + "".join(f"<p>{e(p)}</p>" for p in sections.get(s, []))
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    generation = {"local_llm": "Local AI report", "template": "Template report",
                  "template_fallback": "Template fallback"}[log["mode"]]
    detail = f" · {e(log['model'])}" if llm and log["model"] else ""
    fallback = f"<p>{e(log['reason'])}</p>" if log["reason"] else ""
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>Analysis report, case #{case_d['case_number']}</title>
<style>body{{font-family:Inter,system-ui,sans-serif;color:#0f172a;max-width:860px;margin:32px auto;padding:0 16px}}
h1{{font-size:22px}}h2{{font-size:16px;margin-top:24px}}table{{border-collapse:collapse;width:100%;font-size:13px}}
td,th{{border-bottom:1px solid #e3e8ee;padding:6px;text-align:left;vertical-align:top}}th{{background:#f4f8fa}}
.b{{border-radius:999px;padding:2px 8px;font-size:11px}}.measured{{background:#e6f6ea;color:#1b7a3a}}
.estimated{{background:#e0f4f5;color:#0a8792}}.low_confidence{{background:#fff7e6;color:#895c12}}
.unavailable{{background:#eef0f3;color:#556}}.disc{{background:#fff7e6;border:1px solid #f5d48a;color:#895c12;
padding:10px;border-radius:8px}}small{{color:#667}}</style></head><body>
<h1>Analysis report: case #{case_d['case_number']}, tooth {case_d['target_fdi']}</h1>
<p><small>{e(now)} · segmentation model {e(model_version or 'n/a')} · {generation}{detail}</small></p>
{fallback}
<p class="disc">{e(DISCLAIMER if llm else DISCLAIMER_TEMPLATE)}</p>
{body}
<h2>All values</h2><table><tr><th>ID</th><th>Value</th><th></th><th>Status</th><th>Reason</th></tr>{rows}</table>
</body></html>"""


def build_and_store(db: Session, case: Case, job: Job) -> dict:
    from datetime import UTC as _UTC
    st = get_storage()
    case_d, seg, mods, job_ids = collect(db, case)
    f = facts_mod.build(case_d, seg, mods)
    sections, log = write_sections(f.items, get_settings().report_llm_provider)
    model_version = (seg or {}).get("model_version")
    llm = log["mode"] == "local_llm"
    doc = {"case_number": case.case_number, "target_fdi": case.target_fdi,
           "created_at": datetime.now(_UTC).isoformat(timespec="seconds"), "model_version": model_version,
           "writer": log["writer"],
           "generation": {k: log[k] for k in ("mode", "provider", "model", "reason")} | (
               {"metrics": log["metrics"]} if "metrics" in log else {}),
           "sections": [{"key": k, "title": guardrails.TITLES[k], "paragraphs": sections.get(k, []),
                         "source": "llm" if llm and k not in log["fallback_sections"] else "template"}
                        for k in writer.SECTIONS],
           "facts": [{k: x[k] for k in ("id", "group", "label", "value", "unit", "status", "reason", "metric", "scope", "warning_codes")
                      if k in x} for x in f.items],
           "disclaimer": DISCLAIMER if llm else DISCLAIMER_TEMPLATE,
           "case": {k: v for k, v in case_d.items() if k != "scans"}, "facts_sha256": f.digest(),
           "guardrails": log, "inputs": job_ids}
    html_key, json_key = f"jobs/{job.job_id}/report.html", f"jobs/{job.job_id}/report.json"
    st.put(html_key, render_html(case_d, f.items, sections, log, model_version).encode(), "text/html; charset=utf-8")
    st.put_json(json_key, doc)
    from dental_ai.analysis.common import result  # same envelope as the other modules
    return result("measured", {"files": {"html": html_key, "json": json_key}, "writer": log["writer"],
                               "generation": doc["generation"], "fallback_sections": log["fallback_sections"],
                               "facts": len(f.items)},
                  None, inputs=job_ids, parameters={"prompt_version": writer.PROMPT_VERSION})
