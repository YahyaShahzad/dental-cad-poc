"""Point segmentation at the Kaggle GPU (docs/KAGGLE_GPU.md). Run inside the worker-cpu-seg container:

  docker compose exec worker-cpu-seg python -m app.scripts.remote_seg set-url https://xxxx.trycloudflare.com
  docker compose exec worker-cpu-seg python -m app.scripts.remote_seg status
  docker compose exec worker-cpu-seg python -m app.scripts.remote_seg clear      (back to the .env default)

set-url checks the server first (token, approved epoch 35 model) and stores the URL in Redis; the worker reads it
at the start of every segmentation job, so no restart is needed.
"""
import sys

from ..config import get_settings
from ..pipeline import remote_segmentation as rs


def _status(url: str) -> int:
    s = get_settings()
    print(f"SEGMENTATION_BACKEND = {s.segmentation_backend}   REMOTE_SEG_FALLBACK = {s.remote_seg_fallback}")
    if s.segmentation_backend != "remote":
        print("note: SEGMENTATION_BACKEND is not 'remote' in .env, so jobs run on this computer")
    print(f"remote URL = {url or '(none)'}")
    try:
        h = rs.RemoteClient(url, s.remote_seg_token).health()
    except rs.RemoteUnavailable as e:
        print(f"NOT READY: {e}")
        return 1
    print(f"READY: {h.get('gpu') or h.get('device')}, torch {h.get('torch')}, {h.get('model_version')}, "
          f"busy={h.get('busy')}, queued={h.get('queued')}")
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("set-url", "status", "clear"):
        print(__doc__)
        return 2
    if argv[0] == "set-url":
        if len(argv) != 2:
            print("usage: set-url https://xxxx.trycloudflare.com")
            return 2
        url = argv[1].strip().rstrip("/")
        code = _status(url)
        if code != 0:
            print("URL not saved.")
            return code
        rs.set_url(url)
        print("Saved. New segmentation jobs go to this GPU.")
        return 0
    if argv[0] == "clear":
        rs.set_url(None)
        print("Cleared. Jobs use REMOTE_SEG_URL from .env, or this computer if that is empty or unreachable.")
        return 0
    return _status(rs.get_url())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
