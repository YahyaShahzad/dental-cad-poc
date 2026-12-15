"""Dimension jobs using archived labels, with no model calls."""
import hashlib
import json
import os
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from .conftest import TEST_DB, requires_db
from .test_api import SENT, client, login, new_case

pytestmark = requires_db


def _fixture(name):
    root = os.getenv("DENTAL_DIMENSIONS_FIXTURE_DIR")
    if not root or not (Path(root) / name / "summary.json").exists():
        pytest.skip("saved dimensions fixture is unavailable")
    return Path(root) / name


def _stage(db, job, directory, *, manifest=False):
    from app.gateways.storage import get_storage, seg_key
    from app.services import job_queue

    storage = get_storage()
    summary = json.loads((directory / "summary.json").read_text())
    files = {name: (directory / name).read_bytes() for name in ("labels.u8", "labels_raw.u8", "confidence.f16", "mesh.stl")}
    for name, content in files.items():
        storage.put(seg_key(job.job_id, name), content)
    summary.pop("source_integrity", None)
    if manifest:
        summary["source_integrity"] = {
            "scan_id": job_queue.params(job)["scan_id"], "segmentation_run_id": str(job.job_id),
            "scan_sha256": hashlib.sha256(next(directory.glob("original.*")).read_bytes()).hexdigest(),
            "artifact_sha256": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
        }
    storage.put_json(seg_key(job.job_id, "summary.json"), summary)
    job_queue.set_status(db, job, "succeeded")


def _case(client, directory, *, staged=True):
    from app.domain.models import Job

    login(client)
    mesh = next(directory.glob("original.*"))
    with mesh.open("rb") as stream:
        response = new_case(client, files=[("files", (mesh.name, stream, "application/octet-stream"))])
    assert response.status_code == 201, response.text
    data = response.json()
    seg_id = data["jobs"]["segmentation"]["job_id"]
    if staged:
        with Session(create_engine(TEST_DB)) as db:
            _stage(db, db.get(Job, UUID(seg_id)), directory)
            db.commit()
    SENT.clear()
    return "/api/v1/cases/" + data["case_id"], seg_id


def _execute():
    from app.pipeline.analysis_worker import run_chain

    (task, ids), = SENT
    SENT.clear()
    assert task == "analysis.run_chain"
    run_chain(ids)


def _enqueue(client, path, options=None):
    response = client.post(path + "/analysis", json={"modules": ["dimensions"], "options": options})
    assert response.status_code == 202, response.text
    return response.json()["jobs"][0]["job_id"]


def _latest(client, path):
    response = client.get(path + "/analysis/dimensions")
    assert response.status_code == 200, response.text
    return response.json()


def test_dimensions_persist_and_feed_report_facts(client):
    from app.gateways.storage import get_storage, job_result_key

    path, seg_id = _case(client, _fixture("fragmented"))
    job_id = _enqueue(client, path)
    assert _latest(client, path)["result"] is None
    _execute()
    latest = _latest(client, path)
    assert latest["job"]["status"] == "succeeded", latest["job"]
    result = latest["result"]
    values = result["values"]
    assert result["processing_time_ms"] > 0
    assert values["case_id"] == path.rsplit("/", 1)[1] and values["segmentation_run_id"] == seg_id
    assert values["scan_id"] == latest["job"]["scan_id"] and values["target_fdi"] == 36
    assert values["coordinate_space"] == "original_scan_native"
    assert values["units"]["status"] == "unconfirmed"
    full, main = (values["regions"][scope] for scope in ("full_region", "largest_component"))
    assert full["mesiodistal_width"]["value"] == pytest.approx(12.73, abs=0.01)
    assert main["mesiodistal_width"]["value"] == pytest.approx(10.233, abs=0.01)
    assert full["mesiodistal_width"]["unit"] == "native_unit"
    assert full["mesiodistal_width"]["endpoints"]["start"]
    assert full["connected_component_count"]["value"] > 1
    assert full["visible_crown_height"]["value"] is None and full["visible_crown_height"]["quality_status"] == "unavailable"
    assert "mesiodistal_width" in values["component_comparison"]["significant_metrics"]
    aggregate = client.get(path + "/analysis").json()
    persisted = get_storage().get_json(job_result_key(job_id))
    assert aggregate["dimensions"]["result"] == persisted
    assert client.get(f"/api/v1/jobs/{job_id}/result").json() == persisted
    report = get_storage().get_json(aggregate["report"]["result"]["values"]["files"]["json"])
    height_fact = next(f for f in report["facts"] if f.get("metric") == "visible_crown_height" and f["scope"] == "full_region")
    assert height_fact["value"] is None and height_fact["status"] == "unavailable" and height_fact["reason"]
    assert report["inputs"]["dimensions"] == job_id


def test_target_options_and_segmentation_rerun_invalidate_latest(client):
    from app.domain.models import Case
    from app.services import analysis_service, dimensions_service, job_queue

    fixture = _fixture("lower")
    path, _ = _case(client, fixture)
    assert client.post(path + "/target", json={"target_fdi": 39}).status_code == 422
    assert client.post(path + "/analysis", json={"modules": ["dimensions"], "options": {
        "unit_evidence": {"status": "verified", "millimetres_per_native_unit": 1}
    }}).status_code == 422
    old = _enqueue(client, path, {"labels": "raw"})
    _execute()
    previous = _latest(client, path)["result"]["values"]
    assert previous["label_variant"] == "raw"
    old_width = previous["regions"]["full_region"]["mesiodistal_width"]
    stale_id = _enqueue(client, path, {"labels": "clean"})
    (_, stale_chain), = SENT
    SENT.clear()
    new = _enqueue(client, path, {"labels": "raw", "unit_evidence": {
        "status": "declared", "millimetres_per_native_unit": 2, "source": "fixture scale test"
    }})
    assert new != old and _latest(client, path)["result"] is None
    from app.pipeline.analysis_worker import run_chain
    run_chain(stale_chain)
    assert client.get(f"/api/v1/jobs/{stale_id}").json()["status"] == "cancelled"
    assert client.get(f"/api/v1/jobs/{stale_id}/result").status_code == 404
    _execute()
    values = _latest(client, path)["result"]["values"]
    width = values["regions"]["full_region"]["mesiodistal_width"]
    assert values["label_variant"] == "raw" and values["units"]["status"] == "declared"
    assert width["unit"] == "mm" and width["value"] == pytest.approx(old_width["value"] * 2)
    assert width["endpoints"] == old_width["endpoints"]

    assert client.post(path + "/target", json={"target_fdi": 35, "run_analysis": False}).status_code == 200
    assert _latest(client, path) is None
    _enqueue(client, path, {"labels": "clean", "unit_evidence": {"status": "unconfirmed"}})
    _execute()
    assert _latest(client, path)["result"]["values"]["target_fdi"] == 35
    assert client.get(f"/api/v1/jobs/{old}/result").json()["inputs"]["target_fdi"] == 36
    with Session(create_engine(TEST_DB)) as db:
        case = db.get(Case, UUID(path.rsplit("/", 1)[1]))
        scan = case.scans[0]
        seg = job_queue.create(db, case.case_id, "segmentation", {"scan_id": str(scan.scan_id)})
        seg_id = str(seg.job_id)
        db.commit()
        assert _latest(client, path) is None
        _stage(db, seg, fixture, manifest=True)
        jobs = dimensions_service.after_segmentation(db, case, seg)
        db.commit()
        analysis_service.enqueue(jobs)
    _execute()
    current = _latest(client, path)["result"]
    assert current["values"]["segmentation_run_id"] == seg_id
    assert current["values"]["label_variant"] == "clean"


def test_confirming_before_segmentation_defers_the_pinned_request(client):
    from app.domain.models import Job
    from app.services import analysis_service, dimensions_service

    fixture = _fixture("lower")
    path, seg_id = _case(client, fixture, staged=False)
    confirmed = client.post(path + "/target", json={"target_fdi": 36, "options": {"labels": "raw"}})
    assert confirmed.status_code == 200 and confirmed.json()["jobs"] == [] and not SENT
    waiting = _latest(client, path)
    assert waiting["job"]["status"] == "queued" and waiting["result"] is None
    with Session(create_engine(TEST_DB)) as db:
        job = db.get(Job, UUID(seg_id))
        _stage(db, job, fixture)
        jobs = dimensions_service.after_segmentation(db, job.case, job)
        assert str(jobs[0].job_id) == waiting["job"]["job_id"]
        db.commit()
        analysis_service.enqueue(jobs)
    _execute()
    assert _latest(client, path)["result"]["values"]["label_variant"] == "raw"


@pytest.mark.parametrize("tamper", ["face_hash", "legacy_mesh", "labels"])
def test_integrity_mismatches_are_unavailable(client, tamper):
    from app.domain.models import Job
    from app.gateways.storage import get_storage, seg_key

    fixture = _fixture("lower")
    path, seg_id = _case(client, fixture)
    storage = get_storage()
    if tamper == "face_hash":
        key = seg_key(seg_id, "summary.json")
        storage.put_json(key, storage.get_json(key) | {"faces_sha256": "bad"})
    elif tamper == "legacy_mesh":
        key = seg_key(seg_id, "mesh.stl")
        mesh = bytearray(storage.get(key))
        mesh[96:100] = b"\x00" * 4  # alter a vertex, preserving file size and reported face hash
        storage.put(key, bytes(mesh))
    else:
        with Session(create_engine(TEST_DB)) as db:
            _stage(db, db.get(Job, UUID(seg_id)), fixture, manifest=True)
            db.commit()
        key = seg_key(seg_id, "labels.u8")
        labels = storage.get(key)
        storage.put(key, bytes([(labels[0] + 1) % 17]) + labels[1:])
    _enqueue(client, path)
    _execute()
    latest = _latest(client, path)
    assert latest["job"]["status"] == "failed"
    assert latest["result"]["status"] == "unavailable" and latest["result"]["values"] is None
    assert "does not match" in latest["result"]["reason"]
