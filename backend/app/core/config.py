"""Unified Application configuration, loaded from environment variables / .env.

Combines settings for Data Curation (App B) and Dataset Annotation (App A).
"""

import math
from functools import lru_cache
import os
from pathlib import Path
from typing import List, Set, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_ENV_FILE = _PROJECT_ROOT / ".env"
if not _DEFAULT_ENV_FILE.exists():
    _DEFAULT_ENV_FILE = _BACKEND_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_DEFAULT_ENV_FILE, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # -- General Application -------------------------------------------------
    app_env: str = "production"
    app_name: str = "DataNexus — Unified AI Data & Annotation Platform"
    app_secret_key: str = "insecure-dev-secret-key-change-in-production"
    public_base_url: str = "http://localhost"
    allowed_origins: str = "http://localhost,http://localhost:80,http://localhost:8080,http://127.0.0.1,http://127.0.0.1:8080,http://localhost:3000,http://localhost:3001,http://localhost:3002"

    # -- Database ------------------------------------------------------------
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5436/unified_platform"
    postgres_host: str = "localhost"
    postgres_port: int = 5436
    postgres_db: str = "unified_platform"
    postgres_user: str = "postgres"
    postgres_password: str = "postgres"

    # -- Redis (Broker, Cache, Pub/Sub, Rate Limiting, Locks) ----------------
    redis_url: str = "redis://localhost:6378/0"
    redis_host: str = "localhost"
    redis_port: int = 6378

    # -- Authentication & Session Security -----------------------------------
    access_token_expire_minutes: int = 60 * 24 * 7  # 7 days
    session_cookie_name: str = "nas_session"
    csrf_cookie_name: str = "nas_csrf"
    bootstrap_admin_token: str = ""
    api_keys: str = "dev-local-key"
    credential_encryption_key: str = "kY1a4-H6qN5rT8sU9vW2xZ3bC5dE7fG9hI1jK3mO5pQ="

    # -- Sourcing & Ingestion Storage ----------------------------------------
    nas_root: Path = Path("./nas_data")
    work_root: Path = Path("./work_data")
    nas_cache_max_gb: float = 5.0
    nas_sftp_max_concurrency: int = 6
    nas_sftp_upload_pacing_s: float = 0.2
    nas_offload_cooldown_s: int = 180
    nas_log_file: Path = Path("./logs/nas.log")

    # -- Annotation Batch & Lease Policies -----------------------------------
    default_batch_size: int = 100
    max_assignment_count: int = 10000
    heartbeat_interval_seconds: int = 30
    lease_duration_seconds: int = 120
    lease_grace_seconds: int = 60
    supported_image_extensions: str = "jpg,jpeg,png,bmp,webp,tif,tiff"
    excluded_patterns: str = ".Trash/**,**/.Trash/**,**/.DS_Store,**/.thumbnails/**,**/tmp/**"

    # -- Storage Paths & Policies --------------------------------------------
    default_remote_name: str = "annotation_nas"
    dataset_root: str = "datasets"
    annotation_workspace_root: str = "workspaces"
    annotation_output_policy: str = "WORKSPACE"

    # -- Rclone Transfer Settings --------------------------------------------
    rclone_config_path: str = "/secrets/rclone.conf"
    rclone_bin: str = "rclone"
    rclone_transfers: int = 2
    rclone_checkers: int = 2
    rclone_sftp_concurrency: int = 2
    rclone_bandwidth: str = "25M"
    rclone_timeout: str = "30s"
    rclone_connect_timeout: str = "10s"
    transfer_timeout_seconds: int = 1800
    max_upload_size_bytes: int = 10 * 1024 * 1024  # 10 MB
    staging_max_disk_percent: int = 90

    # -- NAS Direct Connection (SFTP / SMB) ----------------------------------
    nas_health_check_interval_seconds: float = 15.0
    nas_health_stale_ttl_seconds: float = 60.0
    nas_storage_type: str = "sftp"
    nas_host: Optional[str] = None
    nas_port: int = 22
    nas_user: Optional[str] = None
    nas_password: Optional[str] = None
    nas_key_file: Optional[str] = None
    nas_root_path: str = ""

    # -- Hand-off Automation -------------------------------------------------
    auto_handoff_on_complete: bool = False

    # -- Celery & Hardware Limits --------------------------------------------
    celery_worker_concurrency: int = 8
    torch_num_threads: int = 2
    torch_cuda_memory_fraction: float = 0.55
    celery_task_soft_time_limit_s: int = 1800
    celery_task_hard_time_limit_s: int = 2100

    # -- Curation Watchdog & Tuning -------------------------------------------
    watchdog_stall_threshold_s: int = 900
    filtering_stall_threshold_s: int = 600
    watchdog_restart_grace_s: int = 120
    youtube_socket_timeout_s: int = 30
    youtube_rate_limit_cooldown_s: int = 600
    fast_path_enabled: bool = True
    fast_path_max_target_count: int = 50
    topup_max_rounds: int | None = None
    target_overfetch_buffer: float = 1.5
    overfetch_percentage: float = 25.0
    over_download_buffer_pct: float = 25.0
    roboflow_api_key: str = ""
    kaggle_username: str = ""
    kaggle_key: str = ""
    kaggle_api_token: str = ""
    kaggle_max_dataset_bytes: int = 5 * 1024 * 1024 * 1024  # 5 GB cap per dataset
    kaggle_lazy_batch_size: int = 50
    youtube_api_key: str = ""
    batch_accepted_target: int = 600
    download_candidate_window: int = 600
    ram_buffer_max_bytes: int = 1024 * 1024 * 1024
    local_staging_path: Path = Path("./staging")
    local_staging_max_bytes: int = 50 * 1024 * 1024 * 1024
    local_staging_high_watermark: float = 0.80
    local_staging_resume_watermark: float = 0.65
    download_pause_when_storage_full: bool = True
    nas_max_concurrency: int = 1
    nas_upload_max_batch_files: int = 600
    nas_upload_retry_limit: int = 5
    nas_upload_cooldown_seconds: int = 180
    nas_cache_max_gb: float = 5.0
    nas_sftp_max_concurrency: int = 6
    nas_sftp_upload_pacing_s: float = 0.2
    nas_offload_cooldown_s: int = 180
    nas_log_file: Path = Path("./logs/nas.log")
    nas_root: Path = Path("./nas_data")
    work_root: Path = Path("./work_data")
    dedup_scope: str = "job"
    dedup_phash_hamming_threshold: int = 5
    dedup_clip_cosine_threshold: float = 0.95
    dedup_ssim_threshold: float = 0.85
    dedup_orb_inlier_threshold: float = 0.60
    dedup_orb_min_inliers: int = 15

    @property
    def celery_task_time_limit_s(self) -> int:
        return self.celery_task_hard_time_limit_s

    # Rate limiting
    login_rate_limit_attempts: int = 5
    login_rate_limit_window_s: int = 300

    @property
    def api_key_set(self) -> set[str]:
        return {k.strip() for k in self.api_keys.split(",") if k.strip()}

    @property
    def cors_allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def supported_extensions_set(self) -> set[str]:
        return {
            "." + ext.strip().lower().lstrip(".")
            for ext in self.supported_image_extensions.split(",")
            if ext.strip()
        }

    @property
    def excluded_patterns_list(self) -> list[str]:
        return [p.strip() for p in self.excluded_patterns.split(",") if p.strip()]

    def safe_dict(self) -> dict:
        """Return configuration dictionary with sensitive values redacted."""
        d = self.model_dump()
        redacted_keys = {
            "app_secret_key",
            "postgres_password",
            "database_url",
            "bootstrap_admin_token",
            "nas_password",
            "api_keys",
            "credential_encryption_key",
        }
        for k in redacted_keys:
            if k in d and d[k]:
                d[k] = "******"
        return d


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


def resolve_overfetch_buffer(job_config: dict | None = None) -> float:
    """Resolves the configurable over-download multiplier for candidate collection."""
    s = get_settings()
    if job_config and isinstance(job_config, dict):
        for key in ("overfetch_percentage", "over_download_buffer_pct"):
            if key in job_config:
                try:
                    pct = float(job_config[key])
                    return max(1.0, 1.0 + (max(0.0, pct) / 100.0))
                except (ValueError, TypeError):
                    pass
        for key in ("over_download_buffer", "target_overfetch_buffer"):
            if key in job_config:
                try:
                    return max(1.0, float(job_config[key]))
                except (ValueError, TypeError):
                    pass

    return 1.25


def calculate_initial_candidates(
    required_images: int,
    overfetch_percentage: float | None = None,
    job_config: dict | None = None,
) -> int:
    """Calculates the initial candidate requirement:
    initial_candidates = math.ceil(required_images * (1 + overfetch_percentage / 100.0))
    """
    if overfetch_percentage is not None:
        multiplier = 1.0 + max(0.0, float(overfetch_percentage)) / 100.0
    else:
        multiplier = resolve_overfetch_buffer(job_config)
    return math.ceil(required_images * multiplier)

