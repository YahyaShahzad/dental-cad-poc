"""Report facts, constrained local planning, transport and deterministic fallback."""
import json
from contextlib import contextmanager
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from app.report import facts as facts_mod
from app.report import generate, guardrails, writer
from app.report.ollama import LocalModelError, Ollama

CASE = {"case_number": 1042, "target_fdi": 36, "jaw": "lower", "material": "zirconia", "shade": "A1",
        "restoration": "single_crown", "scans": [{"jaw": "lower", "metadata": {"faces": 170000, "units_check": "ok"}}]}
SEG = {"teeth": [{"fdi": 36, "confidence": 0.91, "status": "measured", "face_count": 9000}],
       "orientation": {"confidence": 0.964}, "steps_applied": ["connected_component_cleanup"]}
MODS = {
    "gumline": {"status": "measured", "values": {"length_mm": 31.2, "closed": True}},
    "margin": {"status": "low_confidence", "reason": "Candidate coverage was low.",
               "values": {"length_mm": 33.5, "mean_deviation_mm": 0.18, "max_deviation_mm": 0.9, "coverage": 0.42}},
    "contacts": {"status": "low_confidence", "values": {
        "mesial": {"status": "low_confidence", "neighbour_fdi": 35, "min_gap_mm": 0.04, "tolerance_mm": 0.05,
                   "area_within_tolerance_mm2": 1.2, "shared_boundary_mm": 2.4, "reason": "Joined along 2.4 mm."},
        "distal": {"status": "unavailable", "reason": "No neighbour tooth segmented (37)."}}},
    "insertion": {"status": "estimated", "values": {
        "angle_to_occlusal_axis_deg": 6.2, "angle_to_long_axis_deg": 4.1, "residual_undercut_area_mm2": 0.8}},
    "undercut": None,
}


def sheet(*, fragmented=True, declared=False, margin_failed=False):
    mods = deepcopy(MODS)
    if margin_failed:
        mods["margin"] = {"status": "unavailable", "reason": "Margin detection failed at coverage 41%."}
    scale = 2 if declared else 1
    unit = "mm" if declared else "native_unit"
    regions = {}
    for scope, width, area, count in (("full_region", 12.73 if fragmented else 12.02,
                                       206.90 if fragmented else 205.57, 385 if fragmented else 1),
                                      ("largest_component", 10.23 if fragmented else 12.02,
                                       68.96 if fragmented else 205.57, 1)):
        def metric(value, unit, period=1):
            return {"value": value * scale**period if value is not None else None, "unit": unit,
                    "quality_status": "low_confidence" if value is not None else "unavailable",
                    "warning_reason": "Disconnected fragments." if value is not None else "Cervical reference unavailable.",
                    "warning_codes": ["disconnected_fragments"] if value is not None else ["cervical_reference_unavailable"]}
        regions[scope] = {
            "mesiodistal_width": metric(width, unit),
            "buccolingual_width": metric(11.48 if fragmented else 11.23, unit),
            "visible_crown_height": metric(None if fragmented else 4.80, unit),
            "tooth_surface_area": metric(area, unit + "^2", 2),
            "connected_component_count": metric(count / scale, "count"),
            "surface_centroid": {"value": [101, 102, 103], "unit": unit, "quality_status": "measured",
                                 "warning_reason": None},
        }
    mods["dimensions"] = {"status": "low_confidence", "values": {
        "units": {"status": "declared" if declared else "unconfirmed",
                  "millimetres_per_native_unit": scale if declared else None,
                  "source": "Private text that must stay in the report artifact" if declared else None},
        "regions": regions,
        "component_comparison": {"significant_metrics": ["mesiodistal_width"] if fragmented else [],
                                 "relative_differences": {"mesiodistal_width": 0.196}},
    }}
    case = CASE | {"patient_name": "Private Patient", "scan_bytes": "raw scan data"}
    return facts_mod.build(case, SEG, mods)


def plan(source):
    return {"sections": {section: [{"lead": "direct", "facts": refs} for refs in reversed(groups)]
                         for section, groups in guardrails.section_facts(source.items).items()}}


def test_template_covers_all_sections_and_keeps_source_measurements():
    source = sheet()
    sections, log = generate.write_sections(source.items, "")
    assert tuple(sections) == tuple(guardrails.TITLES) and len(sections) == 10
    assert log["mode"] == "template" and log["attempts"] == [{"errors": {}}]
    text = " ".join(" ".join(paras) for paras in sections.values())
    for key in ("dimensions.full_region.mesiodistal_width", "dimensions.largest_component.mesiodistal_width",
                "dimensions.full_region.visible_crown_height", "contact.mesial.joined", "margin.length"):
        assert guardrails.fact_sentence(source.by_key(key)) in text
    assert "Full region · visible crown height is unavailable" in text
    assert "12.73 native scan units (low confidence)" in text and "10.23 native scan units (low confidence)" in text
    assert "Margin length: 33.5 native scan units (low confidence)" in text
    assert "Mesial joined scan surfaces" in text and "385" in text


def test_units_are_scoped_and_failed_margin_stays_unavailable():
    native = sheet()
    declared = sheet(fragmented=False, declared=True, margin_failed=True)
    assert native.by_key("gum.length")["unit"] == "native_unit"
    assert "2.4 native scan units" in native.by_key("contact.mesial.gap")["reason"]
    assert declared.by_key("gum.length")["value"] == pytest.approx(62.4)
    assert declared.by_key("contact.mesial.area")["value"] == pytest.approx(4.8)
    assert declared.by_key("dimensions.full_region.mesiodistal_width")["value"] == pytest.approx(24.04)
    assert declared.by_key("margin.length")["value"] is None
    text = " ".join(writer.TemplateWriter().draft(declared.items)["margin"])
    assert "Margin is unavailable" in text and "41%" in text and "Margin length" not in text


@pytest.mark.parametrize("tamper", ["value", "unit", "metric", "fdi", "scope", "status", "reason", "missing",
                                     "wrong_section", "unknown", "duplicate", "clinical", "zero_height"])
def test_plan_rejects_mismatched_or_invented_claims(tamper):
    source = sheet()
    draft = plan(source)
    paragraph = draft["sections"]["dimensions"][0]
    if tamper in {"value", "unit", "metric", "fdi", "scope", "status", "reason"}:
        paragraph[tamper] = {"value": 99, "unit": "mm", "metric": "crown height", "fdi": 37,
                             "scope": "largest_component", "status": "measured", "reason": "none"}[tamper]
    elif tamper == "missing":
        paragraph["facts"].pop()
    elif tamper == "wrong_section":
        paragraph["facts"][0] = source.by_key("gum.length")["id"]
    elif tamper == "unknown":
        paragraph["facts"][0] = "F999"
    elif tamper == "duplicate":
        paragraph["facts"].append(paragraph["facts"][0])
    elif tamper == "clinical":
        paragraph["lead"] = "Clinically proven. Treatment is recommended."
    else:
        paragraph["facts"].append({"id": source.by_key("dimensions.full_region.visible_crown_height")["id"], "value": 0})
    with pytest.raises(guardrails.InvalidDraft):
        guardrails.render_plan(draft, source.items)


def test_failed_margin_cannot_be_replaced_by_another_result():
    source = sheet(margin_failed=True)
    draft = plan(source)
    failed = source.by_key("margin.length")["id"]
    paragraph = next(p for p in draft["sections"]["margin"] if failed in p["facts"])
    paragraph["facts"][paragraph["facts"].index(failed)] = source.by_key("dimensions.full_region.mesiodistal_width")["id"]
    with pytest.raises(guardrails.InvalidDraft):
        guardrails.render_plan(draft, source.items)


def test_retry_then_use_verified_model_plan(monkeypatch):
    source = sheet(declared=True)
    good = plan(source)
    bad = deepcopy(good)
    bad["sections"]["dimensions"].pop()
    calls = []

    def complete(system, user):
        calls.append(json.loads(user))
        return json.dumps(bad if len(calls) == 1 else good)

    monkeypatch.setitem(writer.PROVIDERS, "stub", lambda: writer.LLMReportWriter("stub", complete, "local-stub"))
    sections, log = generate.write_sections(source.items, "stub")
    assert log["mode"] == "local_llm" and log["model"] == "local-stub"
    assert len(calls) == 2 and "validation_feedback" in calls[-1]
    assert sections == guardrails.render_plan(good, source.items)
    prompt = json.dumps(calls[0])
    assert all(secret not in prompt for secret in ("Private Patient", "raw scan data", "Private text", "surface_centroid"))
    assert "case_overview" in prompt and "largest_component" in prompt
    assert "raw_outputs" not in log


def test_invalid_local_output_uses_the_complete_template(monkeypatch):
    source = sheet()
    monkeypatch.setitem(writer.PROVIDERS, "stub",
                        lambda: writer.LLMReportWriter("stub", lambda *_: '{"sections": {}}'))
    sections, log = generate.write_sections(source.items, "stub")
    assert sections == writer.TemplateWriter().draft(source.items)
    assert log["mode"] == "template_fallback" and log["fallback_sections"] == list(writer.SECTIONS)
    assert len(log["attempts"]) == 2
    html = generate.render_html(CASE, source.items, sections, log, "fixture checkpoint")
    assert "Template fallback" in html and "did not pass fact validation" in html


@contextmanager
def local_stub(reply, status=200):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/unexpected")
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


def test_ollama_interface_checks_structured_reply_and_never_uses_proxy(monkeypatch):
    source = sheet(fragmented=False)
    draft = plan(source)
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    with local_stub({"message": {"content": json.dumps(draft)}}) as (url, requests):
        # The plan writer remains available; the default ollama provider writes narrative sections.
        monkeypatch.setitem(writer.PROVIDERS, "plan", lambda: writer.LLMReportWriter(
            "ollama", Ollama(url, "local-stub:3b", 2), "local-stub:3b"))
        sections, log = generate.write_sections(source.items, "plan")
    assert log["mode"] == "local_llm" and len(requests) == 1
    route, payload = requests[0]
    assert route == "/api/chat" and payload["model"] == "local-stub:3b" and payload["stream"] is False
    assert payload["format"]["additionalProperties"] is False
    assert sections == guardrails.render_plan(draft, source.items)


@pytest.mark.parametrize("status", [302, 404, 503])
def test_local_runtime_failure_or_redirect_uses_template(status, monkeypatch):
    source = sheet()
    with local_stub({}, status) as (url, requests):
        monkeypatch.setitem(writer.PROVIDERS, "stub", lambda: writer.LLMReportWriter("stub", Ollama(url, "local-stub", 2)))
        sections, log = generate.write_sections(source.items, "stub")
    assert sections == writer.TemplateWriter().draft(source.items)
    assert log["mode"] == "template_fallback" and log["reason"]
    assert len(requests) == 1 and requests[0][0] == "/api/chat"


@pytest.mark.parametrize("url,model", [("https://cloud.example:443", "model"), ("http://127.0.0.2:11434", "model"),
                                      ("http://ollama:11434", "model:cloud"), ("http://127.0.0.1:11434", "registry/model")])
def test_transport_rejects_nonlocal_endpoints_and_cloud_models_without_connecting(url, model):
    with pytest.raises(LocalModelError):
        Ollama(url, model, 1)
