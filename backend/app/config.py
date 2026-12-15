"""Settings from environment (.env). See .env.example."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://dental:dental-dev-password@localhost:5432/dental_cad"
    redis_url: str = "redis://localhost:6379/0"
    s3_endpoint: str = "http://localhost:9000"
    s3_public_endpoint: str = "http://localhost:9000"
    s3_bucket: str = "dental-cad"
    minio_root_user: str = "dentalminio"
    minio_root_password: str = "dentalminio-dev-password"
    jwt_secret: str = "change-me"
    model_checkpoint: str = "/models/epoch=35-step=21104.ckpt"
    model_sha256: str = "b3f4d155b2d018a230345bf72dda191eca99ff1a70f414ecb65ec5f7c5e576de"
    torch_device: str = "auto"
    # "reference" = the parity-checked computation, unchanged. "fast" = CPU speed-ups in
    # ai_engine/dental_ai/fast_cpu.py (same model, same 16k mesh, same orientation search). docs/DECISIONS.md 2026-12-10.
    segmentation_mode: str = "reference"
    # Where segmentation runs (docs/KAGGLE_GPU.md). local = this worker's model (CPU or GPU, as before).
    # remote = a GPU server (Kaggle notebook running kaggle/seg_server.py) reached over HTTPS with a token;
    # if it is unreachable the job runs locally (REMOTE_SEG_FALLBACK=local) or fails (fail).
    segmentation_backend: str = "local"
    remote_seg_url: str = ""          # default; `python -m app.scripts.remote_seg set-url URL` overrides it (Redis)
    remote_seg_token: str = ""        # shared secret, >= 32 characters; the same value is a Kaggle Secret
    remote_seg_fallback: str = "local"
    max_upload_bytes: int = 100 * 1024 * 1024
    segmentation_timeout_s: int = 15 * 60  # GPU budget; a CPU run (about 45 min, not the target) needs more
    analysis_timeout_s: int = 5 * 60
    # Redis redelivers an unacked task after this long; must exceed the longest task (CPU segmentation).
    broker_visibility_timeout_s: int = 6 * 3600
    report_llm_provider: str = ""
    report_llm_api_key: str = ""
    report_ollama_url: str = "http://127.0.0.1:11434"
    report_ollama_model: str = ""
    # Per local model call (one report section), and for all sections together. A section that cannot be
    # written within its limits uses template text; the job stays well inside the analysis chain limit.
    report_ollama_timeout_s: float = Field(180.0, gt=0, le=240)
    report_llm_budget_s: float = Field(1200.0, gt=0, le=1500)
    report_ollama_num_ctx: int = Field(4096, ge=1024, le=8192)
    report_ollama_num_predict: int = Field(768, ge=128, le=2048)
    report_ollama_num_thread: int = Field(6, ge=0, le=16)  # 0 = runtime default; 6 of 8 cores keeps the UI responsive
    report_ollama_keep_alive: str = Field("2m", pattern=r"^\d{1,3}[sm]$")  # unload soon after the report


@lru_cache
def get_settings() -> Settings:
    return Settings()
