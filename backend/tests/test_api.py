"""Phase 3: auth, roles, lab isolation, case creation with upload, audit, users, stubs."""
import uuid

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from .conftest import TEST_DB, alembic_cfg, binary_stl, requires_db

pytestmark = requires_db
SENT: list = []


@pytest.fixture(scope="module")
def client():
    cfg = alembic_cfg()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    from app.config import get_settings
    get_settings.cache_clear()
    from app.db import session as dbs
    dbs.engine.cache_clear()
    dbs.session_factory.cache_clear()
    from app.gateways.storage import get_storage
    get_storage.cache_clear()
    get_storage().ensure_bucket()
    from app.scripts.seed import seed
    with Session(create_engine(TEST_DB)) as s:
        seed(s)
        from app.domain.models import Lab, User
        from app.services.passwords import hash_password
        other = Lab(name="Other lab", status="active")
        s.add(other)
        s.flush()
        s.add(User(lab_id=other.lab_id, email="tech@other.lab", password_hash=hash_password("demo1234"),
                   role="lab_technician", active=True, display_name="Other Tech"))
        s.commit()
    from app.services import job_queue
    job_queue.dispatcher = lambda task, payload: SENT.append((task, payload))
    from app.main import app
    return TestClient(app)


def login(client, email="tech@demo.lab", password="demo1234") -> dict:
    client.cookies.clear()
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["user"]


def new_case(client, files=None, jaws=("lower",), fdi=36, material="zirconia", shade="A1"):
    files = files or [("files", ("1_lower.stl", binary_stl(), "model/stl"))]
    data = {"jaws": list(jaws), "target_fdi": str(fdi), "restoration": "single_crown", "material": material,
            "shade": shade}
    return client.post("/api/v1/cases", files=files, data=data)


def test_login_logout_me(client):
    r = client.post("/api/v1/auth/login", json={"email": "tech@demo.lab", "password": "wrong"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"
    u = login(client)
    assert u["role"] == "lab_technician" and u["display_name"] == "Sam Lee"
    assert client.get("/api/v1/auth/me").json()["email"] == "tech@demo.lab"
    client.post("/api/v1/auth/logout")
    client.cookies.clear()
    assert client.get("/api/v1/auth/me").status_code == 401


def test_create_case_uploads_and_queues_segmentation(client):
    login(client)
    SENT.clear()
    r = new_case(client)
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["case_number"] == 1001 and c["status"] == "queued" and c["target_fdi"] == 36
    assert c["scans"][0]["original_name"] == "1_lower.stl" and c["scans"][0]["format"] == "stl"
    assert c["jobs"]["segmentation"]["status"] == "queued"
    assert SENT == [("pipeline.inspect_scan", c["jobs"]["segmentation"]["job_id"])]
    from app.gateways.storage import get_storage
    from app.domain.models import Scan
    with Session(create_engine(TEST_DB)) as s:
        scan = s.get(Scan, uuid.UUID(c["scans"][0]["scan_id"]))
        assert get_storage().get(scan.file_key) == binary_stl()
    lst = client.get("/api/v1/cases").json()
    assert lst[0]["case_number"] == 1001 and lst[0]["action"] is None
    assert new_case(client).json()["case_number"] == 1002


@pytest.mark.parametrize("kwargs,field", [
    (dict(files=[("files", ("scan.txt", b"hello", "text/plain"))]), "files"),
    (dict(files=[("files", ("bad.stl", b"\0" * 84 + b"junk", "model/stl"))]), "files"),
    (dict(fdi=16), "target_fdi"),
    (dict(fdi=19), "target_fdi"),
    (dict(material="gold"), "material"),
    (dict(files=[("files", ("a.stl", binary_stl(), "m")), ("files", ("b.stl", binary_stl(), "m"))],
          jaws=("lower", "lower")), "jaws"),
])
def test_case_validation(client, kwargs, field):
    login(client)
    r = new_case(client, **kwargs)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["details"].get("field") == field


def test_two_scans_one_per_jaw(client):
    login(client)
    SENT.clear()
    files = [("files", ("u.stl", binary_stl(), "m")), ("files", ("l.stl", binary_stl(), "m"))]
    r = new_case(client, files=files, jaws=("upper", "lower"), fdi=16)
    assert r.status_code == 201, r.text
    assert {s["jaw"] for s in r.json()["scans"]} == {"upper", "lower"}
    assert len(SENT) == 2 and len(r.json()["jobs"]["segmentation_by_scan"]) == 2


def test_lab_isolation_and_roles(client):
    login(client)
    case_id = client.get("/api/v1/cases").json()[0]["case_id"]
    login(client, "tech@other.lab")
    assert client.get(f"/api/v1/cases/{case_id}").status_code == 404
    assert client.get("/api/v1/cases").json() == []
    assert client.get("/api/v1/admin/audit").status_code == 403
    login(client, "platform@demo.lab")
    assert client.get("/api/v1/cases").status_code == 403
    assert len(client.get("/api/v1/platform/material-rules").json()) == 3


def test_target_override_is_audited(client):
    login(client)
    case_id = client.get("/api/v1/cases").json()[-1]["case_id"]
    r = client.post(f"/api/v1/cases/{case_id}/target", json={"target_fdi": 37})
    assert r.status_code == 200 and r.json()["changed"] is True and r.json()["jobs"] == []  # not segmented yet
    login(client, "admin@demo.lab")
    log = client.get("/api/v1/admin/audit", params={"case_id": case_id}).json()
    assert log[0]["action"] == "Target tooth override → 37" and log[0]["actor"] == "Sam Lee"
    assert any(e["action"].endswith("created") for e in log)
    assert client.get("/api/v1/admin/audit/filters").json()["cases"]


def test_users_and_roles(client):
    me = login(client, "admin@demo.lab")
    r = client.post("/api/v1/admin/users", json={"email": "new@demo.lab", "display_name": "New Person",
                                                 "role": "lab_technician", "password": "longenough"})
    assert r.status_code == 201
    uid = r.json()["user_id"]
    assert client.post("/api/v1/admin/users", json={"email": "new@demo.lab", "display_name": "x",
                                                     "password": "longenough"}).status_code == 409
    assert client.patch(f"/api/v1/admin/users/{uid}", json={"role": "lab_admin"}).json()["role"] == "lab_admin"
    assert client.delete(f"/api/v1/admin/users/{me['user_id']}").status_code == 409
    assert client.delete(f"/api/v1/admin/users/{uid}").status_code == 204
    assert all(u["user_id"] != uid for u in client.get("/api/v1/admin/users").json())
    actions = [e["action"] for e in client.get("/api/v1/admin/audit").json()]
    assert "User New Person removed" in actions
    from app.domain.models import User
    with Session(create_engine(TEST_DB)) as s:  # User state machine: active -> removed
        u = s.get(User, uuid.UUID(uid))
        assert u.status == "removed" and u.active is False
    assert client.post("/api/v1/auth/login", json={"email": "new@demo.lab", "password": "longenough"}).status_code == 401


def test_user_and_lab_state_machines():
    from app.domain.models import Design, InvalidTransition, Invitation, Lab, User
    u = User(status="active")
    u.remove()
    assert u.status == "removed" and u.active is False
    with pytest.raises(InvalidTransition):
        u.move_to("active")
    lab = Lab(status="pending")
    lab.move_to("active"); lab.move_to("suspended"); lab.move_to("active")
    with pytest.raises(InvalidTransition):
        lab.move_to("pending")
    d = Design(status="designed")
    d.move_to("approved")
    inv = Invitation(status="pending")
    inv.move_to("pending"); inv.move_to("expired")
    with pytest.raises(InvalidTransition):
        inv.move_to("accepted")


def test_stubs_return_not_in_poc(client):
    login(client, "admin@demo.lab")
    assert client.get("/api/v1/usage").json()["plan"] == "Starter"
    for method, path in [("post", "/api/v1/usage/plan"), ("post", "/api/v1/review/abc/approve"),
                         ("put", f"/api/v1/designs/{uuid.uuid4()}/crown"),
                         ("post", "/api/v1/admin/invitations"), ("delete", f"/api/v1/admin/invitations/{uuid.uuid4()}"),
                         ("post", f"/api/v1/admin/invitations/{uuid.uuid4()}/resend")]:
        kw = {"json": {"email": "x@demo.lab", "role": "lab_technician"}} if path.endswith("/invitations") else {}
        r = getattr(client, method)(path, **kw)
        assert r.status_code == 501 and r.json()["error"]["code"] == "not_in_poc", path
    # LabController and InvitationController (no sign-in needed, structure only)
    client.post("/api/v1/auth/logout")
    for path, body in [("/api/v1/labs/register", {"lab_name": "L", "admin_name": "A", "email": "a@l.b",
                                                   "password": "longenough"}),
                       ("/api/v1/labs/confirm", {"token": "t"}),
                       ("/api/v1/invitations/t/accept", {"id_token": "x"})]:
        r = client.post(path, json=body)
        assert r.status_code == 501 and r.json()["error"]["code"] == "not_in_poc", path


def test_crown_design_classes_are_structure_only():
    from dental_ai.analysis.undercut import UndercutAnalyzer
    from dental_ai.crown_design import (CementGapBuilder, ConstraintChecker, ContactAdjuster, CrownDesigner,
                                        CrownGenerator, DimensionFitter, GeometryValidator, MeshRepairer,
                                        NotInPocError, OcclusionAdjuster)
    calls = [lambda: CrownDesigner().design(None, None, None), lambda: CrownGenerator().generate(None, None, None, None),
             lambda: ConstraintChecker().check_thickness(None, None), lambda: CementGapBuilder(0.05).apply(None, None),
             lambda: DimensionFitter().set_crown_height(None, None), lambda: ContactAdjuster().adjust_contacts(None, None),
             lambda: OcclusionAdjuster().adjust_clearance(None, None), lambda: GeometryValidator().validate(None, None),
             lambda: MeshRepairer().is_watertight(None), lambda: UndercutAnalyzer.block_out(None, None)]
    for call in calls:
        with pytest.raises(NotInPocError):
            call()


def test_retry_only_failed_jobs(client):
    login(client)
    c = client.get("/api/v1/cases").json()[0]
    detail = client.get(f"/api/v1/cases/{c['case_id']}").json()
    job_id = detail["jobs"]["segmentation"]["job_id"]
    assert client.post(f"/api/v1/jobs/{job_id}/retry").status_code == 409
    from app.domain.models import Job
    with Session(create_engine(TEST_DB)) as s:
        j = s.get(Job, uuid.UUID(job_id))
        j.status, j.error = "failed", "scan units look wrong"
        s.commit()
    cs = client.get("/api/v1/cases").json()
    row = next(x for x in cs if x["case_id"] == c["case_id"])
    assert row["status"] == "failed" and row["status_reason"] == "scan units look wrong"
    assert row["action"] == "retry" and row["retry_job_id"] == job_id
    SENT.clear()
    r = client.post(f"/api/v1/jobs/{job_id}/retry")
    assert r.status_code == 202 and r.json()["job_id"] != job_id
    assert SENT == [("pipeline.inspect_scan", r.json()["job_id"])]
    assert client.get(f"/api/v1/cases/{c['case_id']}").json()["status"] == "queued"


def test_stop_case_cancels_jobs_and_allows_retry(client):
    """Stop button: queued/running jobs become cancelled, the case shows failed + Retry, and a worker that
    finishes afterwards cannot overwrite the stop (job_queue.set_status guard)."""
    login(client)
    r = new_case(client)
    assert r.status_code == 201, r.text
    case_id = r.json()["case_id"]
    job_id = r.json()["jobs"]["segmentation"]["job_id"]
    row = next(x for x in client.get("/api/v1/cases").json() if x["case_id"] == case_id)
    assert row["can_stop"] is True

    r = client.post(f"/api/v1/cases/{case_id}/stop")
    assert r.status_code == 200, r.text
    assert [j["job_id"] for j in r.json()["stopped"]] == [job_id]
    assert r.json()["stopped"][0]["status"] == "cancelled"
    c = r.json()["case"]
    assert c["status"] == "failed" and c["status_reason"] == "Stopped by the user"
    assert c["action"] == "retry" and c["retry_job_id"] == job_id and c["can_stop"] is False
    assert client.post(f"/api/v1/cases/{case_id}/stop").status_code == 409

    from app.domain.models import Job
    from app.services import job_queue
    with Session(create_engine(TEST_DB)) as s:
        with s.no_autoflush:
            stale = s.get(Job, uuid.UUID(job_id))
            stale.status = "running"  # what a worker still holds in memory
            assert job_queue.set_status(s, stale, "succeeded") is False
        s.commit()
        s.expire_all()
        assert s.get(Job, uuid.UUID(job_id)).status == "cancelled"

    SENT.clear()
    r = client.post(f"/api/v1/jobs/{job_id}/retry")
    assert r.status_code == 202 and SENT == [("pipeline.inspect_scan", r.json()["job_id"])]
    assert client.get(f"/api/v1/cases/{case_id}").json()["status"] == "queued"
    login(client, "admin@demo.lab")
    actions = [e["action"] for e in client.get("/api/v1/admin/audit", params={"case_id": case_id}).json()]
    assert "Stopped by the user (segmentation)" in actions


def test_stop_needs_lab_access(client):
    login(client)
    case_id = new_case(client).json()["case_id"]
    login(client, "tech@other.lab")
    assert client.post(f"/api/v1/cases/{case_id}/stop").status_code == 404
