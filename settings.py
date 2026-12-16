import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str = field(repr=False)
    weather_api_key: str = field(repr=False)
    mongodb_uri: str = field(repr=False)

    @classmethod
    def load(cls, path: Path | None = None):
        names = ("TELEGRAM_BOT_TOKEN", "WEATHER_API_KEY", "MONGODB_URI")
        values = dotenv_values(
            path or Path(__file__).with_name(".env"), interpolate=False
        )
        config = {k: (os.environ.get(k, values.get(k)) or "").strip() for k in names}
        missing = [key for key, value in config.items() if not value]
        if missing:
            raise ValueError("Missing settings: " + ", ".join(missing))
        if not config["MONGODB_URI"].startswith(("mongodb://", "mongodb+srv://")):
            raise ValueError("Invalid MONGODB_URI")
        return cls(**{key.lower(): value for key, value in config.items()})
