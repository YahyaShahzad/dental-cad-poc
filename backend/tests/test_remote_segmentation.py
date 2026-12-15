"""Kaggle GPU path (docs/KAGGLE_GPU.md): kaggle/seg_server.py <-> app.pipeline.remote_segmentation, with the stand-in
model of test_worker.py. Checks that remote results equal a local run, that auth and model checks refuse, and that
the worker falls back to local segmentation when the server is unreachable."""
import os
import sys
import threading
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

pytest.importorskip("dental_ai.pipeline")
SAMPLE = os.environ.get("SAMPLE_SCAN", "/mnt/project-files/1/lower.stl")
pytestmark = pytest.mark.skipif(not os.path.exists(SAMPLE), reason="sample scan missing")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "kaggle"))
import seg_server  # noqa: E402

TOKEN = "t" * 40
APPROVED = "DilatedToothSegNet poc14 e35 s21104 sha256:b3f4d155b2d0"


def _fake(version=APPROVED):
    from .test_worker import FakeSeg
    m = FakeSeg()
    m.version, m.mode = version, "reference"
    return m


@pytest.fixture
def server():
    started = []

    def start(model):
        state = seg_server.State(model, TOKEN)
        threading.Thread(target=seg_server.worker_loop, args=(state,), daemon=True).start()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), seg_server.make_handler(state))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}"
    yield start
    for s in started:
        s.shutdown()


@pytest.fixture(scope="module")
def scan():
    from dental_ai.io import load_scan
    return load_scan(SAMPLE)


def test_remote_result_equals_local_run(server, scan):
    from app.pipeline.remote_segmentation import RemoteClient
    from dental_ai.pipeline import Options, run_segmentation
    c = RemoteClient(server(_fake()), TOKEN)
    assert c.health()["model_version"] == APPROVED
    seen = []
    res = c.segment(scan.V, scan.F, "lower", on_progress=lambda s, n: seen.append(n))
    ref = run_segmentation(scan, "lower", _fake(), Options())
    for k in ("labels", "labels_raw", "excluded"):
        assert np.array_equal(getattr(res, k), getattr(ref, k)), k
    assert np.array_equal(res.confidence, ref.confidence.astype(np.float32))
    assert [t["fdi"] for t in res.teeth] == [t["fdi"] for t in ref.teeth]
    assert res.summary["segmentation_backend"] == "remote"
    assert res.summary["forward_passes"] == ref.summary["forward_passes"]
    assert res.model_version == APPROVED


def test_wrong_token_and_unapproved_model_are_refused(server):
    from app.pipeline.remote_segmentation import RemoteClient, RemoteUnavailable
    url = server(_fake())
    with pytest.raises(RemoteUnavailable, match="token"):
        RemoteClient(url, "x" * 40).health()
    with pytest.raises(RemoteUnavailable, match="32"):
        RemoteClient(url, "short")
    bad = server(_fake("DilatedToothSegNet poc16 e39 s99999 sha256:000000000000"))
    with pytest.raises(RemoteUnavailable, match="unapproved"):
        RemoteClient(bad, TOKEN).health()


def test_unreachable_server_is_unavailable():
    from app.pipeline.remote_segmentation import RemoteClient, RemoteUnavailable
    with pytest.raises(RemoteUnavailable, match="not reachable"):
        RemoteClient("http://127.0.0.1:9", TOKEN).health()
    with pytest.raises(RemoteUnavailable, match="no remote"):
        RemoteClient("", TOKEN)


def test_server_rejects_bad_input(server):
    import urllib.error
    import urllib.request
    url = server(_fake())
    req = urllib.request.Request(url + "/jobs", data=b"not an npz", method="POST",
                                 headers={"Authorization": "Bearer " + TOKEN})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 400


def test_worker_uses_remote_then_falls_back(server, scan, monkeypatch):
    """pipeline_worker._run_remote: remote result when the server is up; None (= run locally) when it is down."""
    from app.config import get_settings
    from app.pipeline import pipeline_worker as pw
    from app.pipeline import remote_segmentation as rs
    s = get_settings()
    monkeypatch.setattr(s, "remote_seg_token", TOKEN)
    monkeypatch.setattr(s, "remote_seg_fallback", "local")
    monkeypatch.setattr(pw, "write_progress", lambda *a, **k: None)
    url = server(_fake())
    monkeypatch.setattr(rs, "get_url", lambda: url)
    res = pw._run_remote("job", scan, "lower")
    assert res is not None and res.summary["segmentation_backend"] == "remote"
    summary = pw.segmentation_summary(res, res.device)
    assert summary["segmentation_backend"] == "remote" and summary["device"].startswith("cpu")
    monkeypatch.setattr(rs, "get_url", lambda: "http://127.0.0.1:9")
    assert pw._run_remote("job", scan, "lower") is None
    monkeypatch.setattr(s, "remote_seg_fallback", "fail")
    with pytest.raises(pw.UserFacingError, match="remote GPU is not available"):
        pw._run_remote("job", scan, "lower")


def test_stop_cancels_the_remote_job(scan, monkeypatch):
    """Stop button on the remote path: the client sends DELETE /jobs/<id>; the server drops the job."""
    import time

    from app.pipeline import remote_segmentation as rs
    from app.pipeline.remote_segmentation import RemoteClient, RemoteStopped
    monkeypatch.setattr(rs, "POLL_S", 0.2)

    class Slow:
        def __init__(self):
            self.m = _fake()

        def __getattr__(self, k):
            return getattr(self.m, k)

        def __setattr__(self, k, v):
            if k == "m":
                object.__setattr__(self, k, v)
            else:
                setattr(self.m, k, v)

        def segment(self, V, F):
            time.sleep(0.2)
            return self.m.segment(V, F)

    state = seg_server.State(Slow(), TOKEN)
    threading.Thread(target=seg_server.worker_loop, args=(state,), daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), seg_server.make_handler(state))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = RemoteClient(f"http://127.0.0.1:{srv.server_address[1]}", TOKEN)
        polls = []

        def should_stop():
            polls.append(1)
            return len(polls) > 2  # stop once the server has started the job
        with pytest.raises(RemoteStopped):
            c.segment(scan.V, scan.F, "lower", should_stop=should_stop)
        (job,) = state.jobs.values()
        for _ in range(200):
            if job["status"] != "running":
                break
            time.sleep(0.05)
        assert job["status"] == "cancelled" and "result" not in job
        r = c._req_once("GET", f"/jobs/{job['id']}", None, 10)
        assert r.json()["status"] == "cancelled"
    finally:
        srv.shutdown()
