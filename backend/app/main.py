"""FastAPI application (API layer of ARCH.png): routers, uniform error shape, health."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import get_settings
from .services.case_service import CaseError

app = FastAPI(title="Dental CAD POC API", version="0.1.0", root_path="")
API = "/api/v1"


def error_body(code: str, message: str, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}}}


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, exc: StarletteHTTPException):
    code = {401: "unauthenticated", 402: "quota_exceeded", 403: "forbidden", 404: "not_found", 409: "conflict",
            422: "validation_error", 501: "not_in_poc"}.get(exc.status_code, "error")
    return JSONResponse(error_body(code, str(exc.detail)), status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    fields = {".".join(str(p) for p in e["loc"][1:]): e["msg"] for e in exc.errors()}
    return JSONResponse(error_body("validation_error", "Some fields are missing or invalid.", {"fields": fields}),
                        status_code=422)


@app.exception_handler(NotImplementedError)
async def not_in_poc_error(_: Request, exc: NotImplementedError):
    """Structure-only diagram classes (not_in_poc.py, dental_ai.crown_design) raise NotImplementedError."""
    return JSONResponse(error_body("not_in_poc", str(exc) or "This feature is not part of the POC."), status_code=501)


@app.exception_handler(CaseError)
async def case_error(_: Request, exc: CaseError):
    return JSONResponse(error_body(exc.code, str(exc), {"field": exc.field} if exc.field else {}),
                        status_code=exc.status)


def _check(fn) -> str:
    try:
        fn()
        return "ok"
    except Exception as e:  # health must never raise
        return f"error: {type(e).__name__}"


def _db():
    from sqlalchemy import text

    from .db.session import engine
    with engine().connect() as c:
        c.execute(text("select 1"))


def _redis():
    import redis
    redis.Redis.from_url(get_settings().redis_url, socket_timeout=2).ping()


def _minio():
    from .gateways.storage import get_storage
    st = get_storage()
    st.s3.head_bucket(Bucket=st.bucket)


def _gpu_workers() -> int | None:
    """Number of Celery workers consuming the gpu queue (None when the broker cannot be asked)."""
    try:
        from .pipeline.celery_app import celery_app
        queues = celery_app.control.inspect(timeout=1.0).active_queues() or {}
        return sum(1 for qs in queues.values() if any(q.get("name") == "gpu" for q in qs))
    except Exception:
        return None


@app.get(f"{API}/health")
def health():
    checks = {"api": "ok", "postgres": _check(_db), "redis": _check(_redis), "minio": _check(_minio)}
    status = 200 if all(v == "ok" for v in checks.values()) else 503
    return JSONResponse({"status": "ok" if status == 200 else "degraded", "checks": checks}, status_code=status)


@app.get(f"{API}/system/workers")
def workers():
    """Lets the UI show "Queued: waiting for a GPU worker" (ARCHITECTURE §7)."""
    return {"gpu_workers": _gpu_workers()}


from .api.routers import (admin, analysis, auth, cases, designs, exports, invitations, jobs, labs,  # noqa: E402
                          platform, stubs, usage)

for r in (auth.router, labs.router, invitations.router, cases.router, analysis.router, jobs.router, designs.router,
          exports.router, usage.router, admin.router, platform.router, stubs.router):
    app.include_router(r, prefix=API)
