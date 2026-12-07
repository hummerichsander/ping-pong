"""Application settings, read from environment variables (see docs/spec.md, Configuration)."""

from functools import lru_cache
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_KEY = "dev-insecure-key"


def _split_list(value: str) -> list[str]:
    """Split a comma list, trimming spaces and dropping empty items."""
    return [item.strip() for item in value.split(",") if item.strip()]


def _month_day(value: str) -> tuple[int, int]:
    """Parse an `MM-DD` string into `(month, day)`."""
    month, day = value.strip().split("-")
    return int(month), int(day)


class Settings(BaseSettings):
    """All configuration; one field per environment variable."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    base_url: str = "http://localhost:8000"
    root_path: str = ""
    secret_key: str = ""
    database_url: str = "sqlite:///./data/spin.db"
    debug: bool = False
    allowed_email_domains: str = "uni-heidelberg.de"
    # Stored raw so the `admin_emails` property can hold the parsed list; both spellings are accepted.
    admin_emails_raw: str = Field("", validation_alias=AliasChoices("ADMIN_EMAILS", "admin_emails"))
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: str = "starttls"
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = "Spin Physics <noreply@localhost>"
    timezone: str = "Europe/Berlin"
    semester_summer_start: str = "04-01"
    semester_winter_start: str = "10-01"
    session_days: int = 90
    privacy_contact: str = "the institute's table-tennis organisers"

    @model_validator(mode="after")
    def _require_secret_key(self) -> "Settings":
        """Fall back to a fixed key in debug mode; otherwise a missing key is an error."""
        if not self.secret_key:
            if not self.debug:
                raise ValueError("SECRET_KEY is required unless DEBUG is set")
            self.secret_key = DEV_SECRET_KEY
        return self

    @property
    def email_domains(self) -> list[str]:
        """Allowed sign-in email domains, lower-cased; empty means all are allowed."""
        return [d.lower() for d in _split_list(self.allowed_email_domains)]

    @property
    def admin_emails(self) -> list[str]:
        """Admin email addresses, lower-cased."""
        return [e.lower() for e in _split_list(self.admin_emails_raw)]

    @property
    def secure_cookies(self) -> bool:
        """True when the public URL is https."""
        return self.base_url.startswith("https://")

    @property
    def base_origin(self) -> str:
        """`scheme://host[:port]` of `base_url`, lower-cased as browsers send it in `Origin`."""
        parts = urlsplit(self.base_url)
        return f"{parts.scheme}://{parts.netloc}".lower()

    @property
    def tzinfo(self) -> ZoneInfo:
        """The local time zone."""
        return ZoneInfo(self.timezone)

    @property
    def summer_start(self) -> tuple[int, int]:
        """Start of the summer semester as `(month, day)`."""
        return _month_day(self.semester_summer_start)

    @property
    def winter_start(self) -> tuple[int, int]:
        """Start of the winter semester as `(month, day)`."""
        return _month_day(self.semester_winter_start)


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, read once."""
    return Settings()
