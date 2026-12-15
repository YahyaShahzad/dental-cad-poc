"""Remote segmentation server for a Kaggle GPU notebook (docs/KAGGLE_GPU.md).

Runs the SAME ai_engine pipeline (dental_ai.pipeline.run_segmentation, default Options, epoch 35 checkpoint
verified by epoch, step and SHA-256) on a GPU. The PC's segmentation worker sends one mesh at a time and
polls for the result; nothing on the PC is exposed to the internet.

Security: every request needs `Authorization: Bearer <REMOTE_SEG_TOKEN>` (shared secret, at least 32
characters, compared in constant time). No pickles are loaded (np.load allow_pickle=False). Scans and
results stay in memory and are dropped after the result is fetched (or after 1 hour).

Protocol (each request is short, so tunnel request timeouts do not matter):
  GET  /health            -> {"ok", "model_version", "device", "gpu", "torch", "busy", "queued"}
  POST /jobs              body: .npz with V (n,3 float64), F (m,3 int64), jaw (str) -> {"id"}
  GET  /jobs/<id>         -> {"status": queued|running|done|failed|cancelled, "passes", "error"}
  GET  /jobs/<id>/result  -> .npz: labels, labels_raw, confidence, excluded, meta_json (teeth, summary, ...)
  DELETE /jobs/<id>       -> drops a queued job, stops a running one at its next model pass (Stop button)

Usage: REMOTE_SEG_TOKEN=... python seg_server.py --ckpt epoch=35-step=21104.ckpt --engine ai_engine --port 8765
Standard library only, besides what ai_engine itself needs.
"""
import argparse
import hmac
import io
import json
import logging
import os
import queue
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

log = logging.getLogger("seg_server")
MAX_BODY = 300 * 1024 * 1024
KEEP_S = 3600
PROTOCOL = 1


class State:
    def __init__(self, model, token: str):
        self.model, self.token = model, token
        self.jobs: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.q: queue.Queue = queue.Queue()

    def gc(self):
        now = time.time()
        with self.lock:
            for k in [k for k, j in self.jobs.items() if j["status"] in ("done", "failed", "cancelled") and now - j["ended"] > KEEP_S]:
                del self.jobs[k]


def _json_default(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


class Cancelled(Exception):
    """DELETE /jobs/<id> arrived while the job was running (the lab pressed Stop)."""


def run_one(state: State, job: dict):
    from dental_ai.io import Scan, faces_hash
    from dental_ai.pipeline import Options, run_segmentation
    model = state.model
    V, F, jaw = job.pop("V"), job.pop("F"), job["jaw"]
    start = model.forward_passes
    def on_pass(n):
        job["passes"] = n - start
        if job.get("cancel"):
            raise Cancelled()
    model.on_pass = on_pass
    try:
        res = run_segmentation(Scan(V=V, F=F), jaw, model, Options())
    finally:
        model.on_pass = None
    import torch
    meta = {"protocol": PROTOCOL, "teeth": res.teeth, "summary": res.summary, "faces_sha256": faces_hash(F),
            "model_version": model.version, "device": model.model.device,
            "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
            "torch": torch.__version__}
    buf = io.BytesIO()
    extra = {k: getattr(res, k) for k in ("labels_clean", "labels_baseline", "probs16", "transfer_src",
                                          "transfer_dist", "margin") if getattr(res, k, None) is not None}
    np.savez_compressed(buf, labels=res.labels, labels_raw=res.labels_raw, confidence=res.confidence,
                        excluded=res.excluded, **extra, meta_json=np.frombuffer(
                            json.dumps(meta, default=_json_default).encode(), dtype=np.uint8))
    return buf.getvalue()


def worker_loop(state: State):
    while True:
        job = state.q.get()
        if job.get("cancel"):  # dropped while queued
            job.pop("V", None), job.pop("F", None)
            job["status"], job["ended"] = "cancelled", time.time()
            continue
        job["status"], job["started"] = "running", time.time()
        log.info("job %s: %s jaw, %d faces", job["id"], job["jaw"], len(job["F"]))
        try:
            job["result"] = run_one(state, job)
            job["status"] = "done"
            log.info("job %s done in %.1f s", job["id"], time.time() - job["started"])
        except Cancelled:
            log.info("job %s cancelled after %d passes", job["id"], job.get("passes", 0))
            job["status"] = "cancelled"
        except Exception as e:
            log.error("job %s failed:\n%s", job["id"], traceback.format_exc())
            job["status"], job["error"] = "failed", f"{type(e).__name__}: {e}"[:500]
        job.pop("V", None), job.pop("F", None)
        job["ended"] = time.time()
        state.gc()


def make_handler(state: State):
    class H(BaseHTTPRequestHandler):
        server_version = "dental-seg/1"

        def log_message(self, fmt, *args):
            log.info("%s %s", self.command, self.path.split("?")[0])

        def _send(self, code: int, body: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj):
            self._send(code, json.dumps(obj, default=_json_default).encode())

        def _authorised(self) -> bool:
            got = self.headers.get("Authorization", "")
            ok = got.startswith("Bearer ") and hmac.compare_digest(got[7:].encode(), state.token.encode())
            if not ok:
                self._json(401, {"error": "unauthorised"})
            return ok

        def do_GET(self):
            if not self._authorised():
                return
            parts = [p for p in self.path.split("?")[0].split("/") if p]
            if parts == ["health"]:
                import torch
                with state.lock:
                    busy = any(j["status"] == "running" for j in state.jobs.values())
                return self._json(200, {"ok": True, "protocol": PROTOCOL, "model_version": state.model.version,
                                        "device": state.model.model.device, "mode": state.model.mode,
                                        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
                                        "torch": torch.__version__, "busy": busy, "queued": state.q.qsize()})
            if len(parts) in (2, 3) and parts[0] == "jobs":
                job = state.jobs.get(parts[1])
                if job is None:
                    return self._json(404, {"error": "unknown job"})
                if len(parts) == 2:
                    return self._json(200, {"id": job["id"], "status": job["status"], "passes": job.get("passes", 0),
                                            "error": job.get("error")})
                if parts[2] == "result":
                    if job["status"] != "done":
                        return self._json(409, {"error": f"job is {job['status']}"})
                    return self._send(200, job["result"], "application/octet-stream")
            self._json(404, {"error": "not found"})

        def do_POST(self):
            if not self._authorised():
                return
            if self.path.split("?")[0].rstrip("/") != "/jobs":
                return self._json(404, {"error": "not found"})
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= MAX_BODY:
                return self._json(413, {"error": "body missing or too large"})
            try:
                z = np.load(io.BytesIO(self.rfile.read(n)), allow_pickle=False)
                V = np.asarray(z["V"], dtype=np.float64)
                F = np.asarray(z["F"], dtype=np.int64)
                jaw = str(z["jaw"])
                if V.ndim != 2 or V.shape[1] != 3 or F.ndim != 2 or F.shape[1] != 3 or len(F) == 0:
                    raise ValueError("V must be (n,3) and F (m,3)")
                if F.min() < 0 or F.max() >= len(V):
                    raise ValueError("face index out of range")
                if jaw not in ("upper", "lower"):
                    raise ValueError("jaw must be upper or lower")
            except Exception as e:
                return self._json(400, {"error": f"bad request: {e}"})
            job = {"id": uuid.uuid4().hex, "status": "queued", "jaw": jaw, "V": V, "F": F, "created": time.time()}
            with state.lock:
                state.jobs[job["id"]] = job
            state.q.put(job)
            self._json(202, {"id": job["id"]})

        def do_DELETE(self):
            if not self._authorised():
                return
            parts = [p for p in self.path.split("?")[0].split("/") if p]
            if len(parts) != 2 or parts[0] != "jobs":
                return self._json(404, {"error": "not found"})
            with state.lock:
                job = state.jobs.get(parts[1])
                if job is None:
                    return self._json(404, {"error": "unknown job"})
                if job["status"] in ("queued", "running"):
                    job["cancel"] = True
                    if job["status"] == "queued":
                        job["status"], job["ended"] = "cancelled", time.time()
            self._json(200, {"id": job["id"], "status": job["status"]})

    return H


def load_model(ckpt: str, engine: str, mode: str):
    sys.path.insert(0, os.path.abspath(engine))
    from dental_ai.checkpoint import load_checkpoint
    from dental_ai.segmentation import DilatedToothSegNet
    lm = load_checkpoint(ckpt)  # refuses anything but epoch 35 / step 21104 / pinned SHA-256
    return DilatedToothSegNet(lm, mode=mode)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--engine", required=True, help="folder that contains the dental_ai package")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--mode", default="reference", help="reference (parity-checked, default) or fast")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    token = os.environ.get("REMOTE_SEG_TOKEN", "")
    if len(token) < 32:
        sys.exit("REMOTE_SEG_TOKEN must be set to a secret of at least 32 characters")
    model = load_model(a.ckpt, a.engine, a.mode)
    log.info("model %s on %s (%s mode)", model.version, model.model.device, model.mode)
    state = State(model, token)
    threading.Thread(target=worker_loop, args=(state,), daemon=True).start()
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(state))
    log.info("listening on http://%s:%d", a.host, a.port)
    print("SERVER_READY", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
