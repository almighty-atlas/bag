from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BAG_", env_file=".env", extra="ignore")

    database_url: SecretStr
    user_name: str = Field(default="My Bag", min_length=1, max_length=200)
    max_request_bytes: int = Field(default=1_048_576, ge=1024)
    max_upload_bytes: int = Field(default=52_428_800, ge=1)
    storage_path: Path = Path("./data/storage")
    worker_port: int = Field(default=8001, ge=1, le=65535)
    worker_poll_seconds: float = Field(default=1.0, ge=0.01, le=60)
    job_lease_seconds: int = Field(default=300, ge=1, le=86_400)
    job_max_attempts: int = Field(default=5, ge=1, le=100)
    job_retry_seconds: float = Field(default=5.0, ge=0, le=3600)
    trash_retention_days: int = Field(default=30, ge=0, le=36_500)
    fetch_urls: bool = True
    fetch_max_bytes: int = Field(default=5_242_880, ge=1024)
    fetch_timeout_seconds: float = Field(default=10.0, ge=0.1, le=300)
    fetch_max_redirects: int = Field(default=5, ge=0, le=20)
    # Link watcher (vision P-02): saved links are checked again after this many days, at
    # most this many per maintenance run, one request per host per run with this pause in
    # between. 0 days turns the watcher off; it is also off while fetch_urls is false.
    # Page archives (vision P-01, ADR-0043): which images, styles and fonts of a saved page
    # are fetched into its standalone archive: none ("off"), those of the page's own site
    # ("same-site") or from any public host ("all"); at most so many, and so many bytes.
    archive_pages: Literal["off", "same-site", "all"] = "same-site"
    archive_max_resources: int = Field(default=80, ge=0, le=500)
    archive_max_bytes: int = Field(default=20 * 1024 * 1024, ge=0, le=200 * 1024 * 1024)
    # E-mail to the Bag (vision C-05, ADR-0044): an IMAP folder is read over TLS; only
    # mail from the allowed senders becomes items. Off until host, user, password and
    # senders are all set.
    mail_imap_host: str | None = None
    mail_imap_port: int = Field(default=993, ge=1, le=65535)
    mail_imap_security: Literal["tls", "starttls"] = "tls"
    mail_imap_user: str | None = None
    mail_imap_password: SecretStr | None = None
    mail_imap_folder: str = Field(default="Bag", min_length=1, max_length=200)
    mail_allowed_senders: str = ""
    mail_poll_minutes: float = Field(default=5.0, ge=0, le=1440)
    mail_max_bytes: int = Field(default=26_214_400, ge=1024)
    mail_batch: int = Field(default=50, ge=1, le=1000)
    link_check_days: int = Field(default=30, ge=0, le=3650)
    link_check_batch: int = Field(default=40, ge=1, le=1000)
    link_check_delay_seconds: float = Field(default=2.0, ge=0, le=60)
    cookie_secure: bool = True
    session_days: int = Field(default=30, ge=1, le=365)
    login_max_failures: int = Field(default=10, ge=1, le=1000)
    login_window_seconds: float = Field(default=900.0, ge=1, le=86_400)
    job_retention_days: int = Field(default=7, ge=0, le=3650)
    # Hours between automatic purge/gc runs in the worker; 0 leaves it to cron.
    maintenance_interval_hours: float = Field(default=24.0, ge=0, le=8760)
    # Share of stored objects re-hashed by each maintenance run (fsck); 0 turns it off.
    fsck_sample: float = Field(default=0.1, ge=0, le=1)
