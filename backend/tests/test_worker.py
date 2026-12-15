"""Phase 4: inspect + segmentation tasks end to end against Postgres + S3, with a stand-in model.

The stand-in replaces only DilatedToothSegNet.segment (the network call); the rest of the notebook pipeline
(base removal, simplification, orientation search, clean-up, transfer, extraction) runs for real.
Model parity with the notebook is tested separately by ai_engine/scripts/parity_check.py."""
import os
import uuid

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from .conftest import TEST_DB, binary_stl, requires_db
from .test_api import SENT, client, login  # noqa: F401  (reuse the module fixture)

dental_ai = pytest.importorskip("dental_ai.pipeline")
SAMPLE = os.environ.get("SAMPLE_SCAN", "/mnt/project-files/1/lower.stl")
pytestmark = [requires_db, pytest.mark.skipif(not os.path.exists(SAMPLE), reason="sample scan missing")]


class _Loaded:
    device = "cpu"


class FakeSeg:
    """Rotation-invariant stand-in: teeth by angle around the arch, gum on the lower half of the thin axis."""
    version = "FAKE model for tests"
    seed = 0
    model = _Loaded()

    def __init__(self):
        self.forward_passes = 0
        self.on_pass = None

    def segment(self, V, F):
        C = V[F].mean(1)
        C = C - C.mean(0)
        _, ev = np.linalg.eigh(np.cov(C.T))
        thin, a, b = C @ ev[:, 0], C @ ev[:, 2], C @ ev[:, 1]
        theta = np.arctan2(b, a) % np.pi
        cls = 1 + np.minimum((theta / np.pi * 14).astype(int), 13)
        cls = np.where(thin < np.median(thin), 0, cls)
        P = np.full((len(F), 17), 0.1 / 16, np.float32)
        P[np.arange(len(F)), cls] = 0.9
        self.forward_passes += 1
        if self.on_pass:
            self.on_pass(self.forward_passes)
        return P


def test_upload_to_segmented_case(client, monkeypatch):
    from app.pipeline import pipeline_worker as pw
    monkeypatch.setattr(pw, "get_model", lambda: FakeSeg())
    login(client)
    SENT.clear()
    with open(SAMPLE, "rb") as f:
        r = client.post("/api/v1/cases", files=[("files", ("1_lower.stl", f.read(), "model/stl"))],
                        data={"jaws": ["lower"], "target_fdi": "36", "restoration": "single_crown",
                              "material": "zirconia", "shade": "A2"})
    assert r.status_code == 201, r.text
    case_id = r.json()["case_id"]
    job_id = r.json()["jobs"]["segmentation"]["job_id"]
    assert SENT == [("pipeline.inspect_scan", job_id)]

    assert pw.run_job(pw.inspect_scan, job_id) is True
    c = client.get(f"/api/v1/cases/{case_id}").json()
    meta = c["scans"][0]["metadata"]
    assert meta["units_check"] == "ok" and meta["faces"] > 100000 and meta["original_name"] == "1_lower.stl"
    assert c["jobs"]["segmentation"]["progress"]["stage"] == "waiting_for_gpu"

    pw.run_job(pw.segment, job_id)
    c = client.get(f"/api/v1/cases/{case_id}").json()
    assert c["jobs"]["segmentation"]["status"] == "succeeded", c["jobs"]["segmentation"]
    assert c["status"] == "ready_for_review"
    assert c["teeth"] and all(31 <= t["fdi"] <= 48 for t in c["teeth"])
    seg = client.get(f"/api/v1/cases/{case_id}/segmentation").json()
    assert seg["model_version"] == "FAKE model for tests" and seg["face_count"] == meta["faces"]
    assert seg["flags"]["postprocess"] is True and seg["flags"]["min_faces"] == 100

    from app.gateways.storage import get_storage, seg_key, tooth_key
    st = get_storage()
    labels = np.frombuffer(st.get(seg_key(job_id, "labels.u8")), np.uint8)
    conf = np.frombuffer(st.get(seg_key(job_id, "confidence.f16")), np.float16)
    assert len(labels) == len(conf) == meta["faces"]  # one value per ORIGINAL face, original order
    fdi = c["teeth"][0]["fdi"]
    assert len(st.get(tooth_key(job_id, fdi))) > 84
    r = client.get(f"/api/v1/cases/{case_id}/teeth/{fdi}/mesh", follow_redirects=False)
    assert r.status_code == 302

    # tooth STL faces come from the original mesh, coordinates unchanged
    import trimesh
    orig = trimesh.load(SAMPLE, force="mesh")
    orig.merge_vertices()
    tooth = trimesh.load(trimesh.util.wrap_as_stream(st.get(tooth_key(job_id, fdi))), file_type="stl")
    assert np.isin(np.round(tooth.vertices, 4).view([("", float)] * 3),
                   np.round(orig.vertices, 4).view([("", float)] * 3)).all()

    from app.domain.models import Notification, ToothRegion
    with Session(create_engine(TEST_DB)) as s:
        assert s.scalars(select(ToothRegion).where(ToothRegion.job_id == uuid.UUID(job_id))).all()
        assert any("segmented" in n.text for n in s.scalars(select(Notification)))
    login(client, "admin@demo.lab")
    log = client.get("/api/v1/admin/audit", params={"case_id": case_id}).json()
    assert log[0]["actor"] == "System" and log[0]["action"].startswith("Segmentation completed")


def test_bad_mesh_and_wrong_units_fail_with_reason(client):
    from app.pipeline import pipeline_worker as pw
    login(client)
    # valid header, metres instead of millimetres (largest extent 0.04)
    import struct
    pts = [(0, 0, 0), (0.04, 0, 0), (0, 0.03, 0), (0, 0, 0.01)]
    tris = [(0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)]
    body = b"".join(struct.pack("<12fH", 0, 0, 0, *pts[a], *pts[b], *pts[c], 0) for a, b, c in tris)
    stl_m = b"\0" * 80 + struct.pack("<I", 4) + body
    for data, expect in ((stl_m, "millimetres"), (binary_stl(), "triangles")):
        SENT.clear()
        r = client.post("/api/v1/cases", files=[("files", ("x_lower.stl", data, "model/stl"))],
                        data={"jaws": ["lower"], "target_fdi": "36", "restoration": "single_crown",
                              "material": "zirconia", "shade": "A1"})
        job_id = r.json()["jobs"]["segmentation"]["job_id"]
        assert pw.run_job(pw.inspect_scan, job_id) is None
        c = client.get(f"/api/v1/cases/{r.json()['case_id']}").json()
        assert c["status"] == "failed" and expect in c["status_reason"], c["status_reason"]


def test_analysis_chain_report_margin_edit_and_export(client, monkeypatch):
    """Continues from the segmented case above: confirm target -> analysis chain -> edit margin -> export."""
    import io
    import zipfile

    from app.pipeline import analysis_worker, export_worker
    from app.pipeline import pipeline_worker as pw
    login(client)
    case = next(c for c in client.get("/api/v1/cases").json() if c["status"] == "ready_for_review")
    detail = client.get(f"/api/v1/cases/{case['case_id']}").json()
    teeth = sorted(detail["teeth"], key=lambda t: -t["face_count"])
    target = teeth[0]["fdi"]
    assert detail["job_state"] == "AWAITING_TOOTH_CONFIRMATION"
    SENT.clear()  # JobController.confirmTarget (UC04); /cases/{id}/target is the same operation
    r = client.post(f"/api/v1/jobs/{detail['jobs']['segmentation']['job_id']}/confirm-target",
                    json={"target_fdi": target})
    assert r.status_code == 200 and [j["type"] for j in r.json()["jobs"]] == list(
        ("gumline", "margin", "contacts", "insertion", "undercut", "dimensions", "report"))
    (task, ids), = SENT
    assert task == "analysis.run_chain"
    analysis_worker.run_chain(ids)
    a = client.get(f"/api/v1/cases/{case['case_id']}/analysis").json()
    for m in ("gumline", "contacts", "insertion", "undercut", "dimensions", "report"):
        assert a[m]["job"]["status"] == "succeeded", (m, a[m]["job"])
        assert a[m]["result"]["status"] in ("measured", "estimated", "low_confidence", "unavailable")
    assert a["margin"]["job"]["status"] in ("succeeded", "failed")
    rep = a["report"]["result"]["values"]
    assert rep["writer"] == "template" and rep["html_url"].startswith("http") and rep["json_url"]
    from app.gateways.storage import get_storage
    doc = get_storage().get_json(rep["files"]["json"])
    assert all(not errs for errs in doc["guardrails"]["attempts"][0]["errors"].values()), doc["guardrails"]
    assert "Not a medical device" in get_storage().get(rep["files"]["html"]).decode()

    if a["margin"]["job"]["status"] == "succeeded":
        d = client.get(f"/api/v1/cases/{case['case_id']}").json()
        assert d["job_state"] == "DESIGNED" and d["latest_design"]["status"] == "designed"
        design_id = a["margin"]["result"]["values"]["design_id"]
        cp = a["margin"]["result"]["values"]["control_points"]
        SENT.clear()
        r = client.put(f"/api/v1/designs/{design_id}/margin", json={"control_points": cp})
        assert r.status_code == 201, r.text
        assert r.json()["version"] == 2 and r.json()["parent_id"] == design_id
        assert r.json()["margin"]["status"] == "estimated"
        (task, ids), = SENT
        analysis_worker.run_chain(ids)
        # the analysis view shows the edited margin, not the detected one
        m = client.get(f"/api/v1/cases/{case['case_id']}/analysis").json()["margin"]["result"]
        assert m["values"]["edited_by_user"] and m["values"]["version"] == 2
    else:
        assert client.get(f"/api/v1/cases/{case['case_id']}").json()["status"] == "failed"

    SENT.clear()
    r = client.post("/api/v1/exports", json={"case_id": case["case_id"],
                                             "items": [f"tooth_stl:{target}", "labelled_ply", "analysis_json",
                                                       "report_html"]})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    pw.run_job(export_worker.run, job_id)
    j = client.get(f"/api/v1/jobs/{job_id}").json()
    assert j["status"] == "succeeded", j
    export_id = client.get(f"/api/v1/jobs/{job_id}/result").json()["values"]["export_id"]
    links = client.get(f"/api/v1/exports/{export_id}").json()
    assert {f["name"].split("_", 1)[1] for f in links["files"]} == {"export.zip", "metadata.json"}
    from app.domain.models import ExportFile
    with Session(create_engine(TEST_DB)) as s:
        e = s.get(ExportFile, uuid.UUID(export_id))
        z = zipfile.ZipFile(io.BytesIO(get_storage().get(e.stl_key)))
    names = set(z.namelist())
    assert {f"teeth/tooth_{target}.stl", "labelled_lower.ply", "analysis.json", "report.html",
            "metadata.json"} <= names
    import trimesh
    ply = trimesh.load(io.BytesIO(z.read("labelled_lower.ply")), file_type="ply", process=False)
    assert len(ply.faces) == detail["scans"][0]["metadata"]["faces"]
    assert client.get(f"/api/v1/cases/{case['case_id']}").json()["status"] == "exported"
    assert client.get("/api/v1/usage").json()["used"] == 1
    assert client.post("/api/v1/exports", json={"case_id": case["case_id"], "items": ["crown_stl"]}).status_code == 501


def test_viewer_contract_fields(client):
    """Frontend notes N1-N5: label-compatible mesh, download link, target flag, depth field, arrow origin."""
    login(client)
    case = next(c for c in client.get("/api/v1/cases").json() if c["status"] == "exported")
    d = client.get(f"/api/v1/cases/{case['case_id']}").json()
    assert d["target_confirmed"] is True and d["scans"][0]["download_url"].startswith("http")
    seg = client.get(f"/api/v1/cases/{case['case_id']}/segmentation").json()
    assert "/seg/mesh.stl" in seg["urls"]["mesh"]
    from app.gateways.storage import get_storage
    st = get_storage()
    mesh = st.get(f"jobs/{seg['job_id']}/seg/mesh.stl")
    n_faces = int.from_bytes(mesh[80:84], "little")
    assert n_faces == len(st.get(f"jobs/{seg['job_id']}/seg/labels.u8"))
    a = client.get(f"/api/v1/cases/{case['case_id']}/analysis").json()
    u = a["undercut"]["result"]["values"]
    depth = np.frombuffer(st.get(u["files"]["depth_field"]), np.float32)
    assert len(depth) == n_faces and np.isfinite(depth).sum() > 0 and u["depth_field_url"].startswith("http")
    assert len(a["insertion"]["result"]["values"]["origin"]) == 3
    rep = st.get_json(a["report"]["result"]["values"]["files"]["json"])
    assert {"case_number", "target_fdi", "created_at", "model_version", "writer", "sections", "facts",
            "disclaimer"} <= set(rep) and rep["sections"][0]["source"] == "template"
    assert client.get("/api/v1/review/demo").status_code == 200


def test_stop_during_local_segmentation(client, monkeypatch):
    """Stop button while the model runs: the worker stops at the next pass, saves nothing, keeps 'cancelled'."""
    from app.pipeline import pipeline_worker as pw

    class StoppedAfterFirstPass(FakeSeg):
        def segment(self, V, F):
            if self.forward_passes == 1:
                client.post(f"/api/v1/cases/{case_id}/stop")
            return super().segment(V, F)

    monkeypatch.setattr(pw, "get_model", lambda: StoppedAfterFirstPass())
    login(client)
    with open(SAMPLE, "rb") as f:
        r = client.post("/api/v1/cases", files=[("files", ("1_lower.stl", f.read(), "model/stl"))],
                        data={"jaws": ["lower"], "target_fdi": "36", "restoration": "single_crown",
                              "material": "zirconia", "shade": "A2"})
    case_id = r.json()["case_id"]
    job_id = r.json()["jobs"]["segmentation"]["job_id"]
    assert pw.run_job(pw.inspect_scan, job_id) is True
    pw.run_job(pw.segment, job_id)
    c = client.get(f"/api/v1/cases/{case_id}").json()
    assert c["jobs"]["segmentation"]["status"] == "cancelled"
    assert c["jobs"]["segmentation"]["error"] == "Stopped by the user"
    assert c["status"] == "failed" and c["action"] == "retry" and not c["teeth"]
    from app.gateways.storage import get_storage, seg_key
    assert get_storage().get_json_or_none(seg_key(job_id, "summary.json")) is None
