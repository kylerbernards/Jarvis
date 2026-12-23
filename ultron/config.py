"""Settings, read from environment variables (or a .env file next to the code)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines, # comments. Real env vars win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass
class Settings:
    anthropic_api_key: str = ""
    model: str = "claude-opus-5-5"
    github_token: str = ""  # lets Ultron open pull requests for its own new abilities (never merges)
    github_repo: str = "kylerbernards/jarvis"
    icloud_username: str = ""
    icloud_app_password: str = ""
    token: str = ""
    city: str = "Eugene, OR"
    lat: float = 44.0521
    lon: float = -123.0868
    timezone: str = "America/Los_Angeles"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    owner_phone: str = ""
    public_base_url: str = ""
    telegram_bot_token: str = ""
    telegram_owner_chat: str = ""  # optional; normally saved when Kyler first opens the bot
    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    canvas_url: str = "https://canvas.uoregon.edu"
    canvas_token: str = ""
    canvas_token_expires: str = ""
    # Ultron's own voice (ElevenLabs). The voice is found by name in Kyler's account.
    elevenlabs_api_key: str = ""
    elevenlabs_voice: str = "Ultron British"
    elevenlabs_speed: float = 1.0
    free_voice: bool = True  # free Microsoft British voice when ElevenLabs is out of credits
    free_voice_name: str = "en-GB-RyanNeural"
    widget_fire_url: str = ""  # starts the Atlas widget update when new numbers land (widget_watch.py)
    widget_fire_token: str = ""
    data_dir: Path = field(default_factory=lambda: Path("./data"))

    @property
    def icloud_configured(self) -> bool:
        return bool(self.icloud_username and self.icloud_app_password)

    @property
    def sms_configured(self) -> bool:
        return bool(
            self.twilio_account_sid
            and self.twilio_auth_token
            and self.twilio_from_number
            and self.owner_phone
        )

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token)

    @property
    def widget_watch_configured(self) -> bool:
        return bool(self.widget_fire_url and self.widget_fire_token)

    @property
    def db_path(self) -> Path:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return self.data_dir / "ultron.db"


def load_settings(env_file: str | os.PathLike | None = ".env") -> Settings:
    if env_file:
        _load_dotenv(Path(env_file))
    e = os.environ.get
    return Settings(
        anthropic_api_key=e("ANTHROPIC_API_KEY", ""),
        model=e("ULTRON_MODEL", "claude-opus-5-5"),
        github_token=e("GITHUB_TOKEN", "").strip(),
        github_repo=e("GITHUB_REPO", "kylerbernards/jarvis"),
        icloud_username=e("ICLOUD_USERNAME", ""),
        icloud_app_password=e("ICLOUD_APP_PASSWORD", ""),
        token=e("ULTRON_TOKEN", ""),
        city=e("ULTRON_CITY", "Eugene, OR"),
        lat=float(e("ULTRON_LAT", "44.0521")),
        lon=float(e("ULTRON_LON", "-123.0868")),
        timezone=e("ULTRON_TIMEZONE", "America/Los_Angeles"),
        twilio_account_sid=e("TWILIO_ACCOUNT_SID", ""),
        twilio_auth_token=e("TWILIO_AUTH_TOKEN", ""),
        twilio_from_number=e("TWILIO_FROM_NUMBER", ""),
        owner_phone=e("OWNER_PHONE", ""),
        public_base_url=e("PUBLIC_BASE_URL", "").rstrip("/"),
        telegram_bot_token=e("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_owner_chat=e("TELEGRAM_OWNER_CHAT", "").strip(),
        spotify_client_id=e("SPOTIFY_CLIENT_ID", "").strip(),
        spotify_client_secret=e("SPOTIFY_CLIENT_SECRET", "").strip(),
        canvas_url=e("CANVAS_URL", "").strip() or "https://canvas.uoregon.edu",
        canvas_token=e("CANVAS_TOKEN", "").strip(),
        canvas_token_expires=e("CANVAS_TOKEN_EXPIRES", "").strip(),
        elevenlabs_api_key=e("ELEVENLABS_API_KEY", "").strip(),
        elevenlabs_voice=e("ELEVENLABS_VOICE", "").strip() or "Ultron British",
        elevenlabs_speed=float(e("ELEVENLABS_SPEED", "") or 1.0),
        free_voice=e("FREE_VOICE", "1").strip().lower() not in ("0", "false", "no", "off"),
        free_voice_name=e("FREE_VOICE_NAME", "").strip() or "en-GB-RyanNeural",
        widget_fire_url=e("WIDGET_FIRE_URL", "").strip(),
        widget_fire_token=e("WIDGET_FIRE_TOKEN", "").strip(),
        # Railway tells us where an attached volume is mounted; use it so memory survives updates.
        data_dir=Path(e("RAILWAY_VOLUME_MOUNT_PATH", "") or e("ULTRON_DATA_DIR", "./data")),
    )
