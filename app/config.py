"""Application settings, read from environment variables (see docs/spec.md, Configuration)."""

from functools import lru_cache
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_KEY = "dev-insecure-key"


def _month_day(value: str) -> tuple[int, int]:
    """Parse an `MM-DD` string into `(month, day)`."""
    month, day = value.strip().split("-")
    return int(month), int(day)


class Settings(BaseSettings):
    """All configuration; one field per environment variable."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    base_url: str = "http://localhost:8000"
    secret_key: str = ""
    database_url: str = "sqlite:///./data/spin.db"
    debug: bool = False
    timezone: str = "Europe/Berlin"
    semester_summer_start: str = "04-01"
    semester_winter_start: str = "10-01"
    session_days: int = 365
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
