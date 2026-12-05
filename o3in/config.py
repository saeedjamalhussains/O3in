"""Local-only settings. Nothing here ever leaves the device."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path


def data_dir() -> Path:
    if env := os.environ.get("O3IN_HOME"):
        return Path(env).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "O3in"
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", Path.home())) / "O3in"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "o3in"


@dataclass
class Config:
    download_dir: str = str(Path.home() / "Downloads" / "O3in")
    folder_template: str = "{platform}/{uploader}"
    filename_template: str = "{title} [{id}]"
    concurrency: int = 3
    retries: int = 3
    default_mode: str = "original"
    write_metadata: bool = True
    write_subtitles: bool = True
    write_thumbnail: bool = True
    rate_limit: str | None = None
    # platform -> browser whose existing sign-in O3in may use, e.g. {"instagram": "chrome"}.
    # Only cookies are read, locally; no password is ever asked for or stored.
    signin: dict = field(default_factory=dict)
    # Ask GitHub for a newer O3in when the app opens (one request; nothing about you is sent).
    check_updates: bool = True
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls) -> "Config":
        path = data_dir() / "config.json"
        try:
            raw = json.loads(path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self) -> None:
        d = data_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.json").write_text(json.dumps(asdict(self), indent=2), "utf-8")
