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


def default_download_dir() -> Path:
    return Path.home() / "Downloads"


SORT_BY_SITE = "{platform}/{uploader}"
SETTINGS_VERSION = 3


@dataclass
class Config:
    # Where downloads go: the person's choice (the app shows it next to the Download button).
    download_dir: str = str(default_download_dir())
    # "" saves straight into download_dir; SORT_BY_SITE makes site/account folders inside it.
    folder_template: str = ""
    filename_template: str = "{title} [{id}]"
    concurrency: int = 3
    retries: int = 3
    default_mode: str = "original"
    # A .o3in.json record (link, account, time) beside each download. Off: only the media is
    # saved. "Complete post" still writes it, because that's what that option is for.
    write_metadata: bool = False
    write_subtitles: bool = True
    # The cover image (.webp/.jpg) as a separate file beside each video. Off: only the video is
    # saved. "Complete post" still saves it, because that option is for everything.
    write_thumbnail: bool = False
    rate_limit: str | None = None
    # platform -> browser whose existing sign-in O3in may use, e.g. {"instagram": "chrome"}.
    # Only cookies are read, locally; no password is ever asked for or stored.
    signin: dict = field(default_factory=dict)
    # Ask GitHub for a newer O3in when the app opens (one request; nothing about you is sent).
    check_updates: bool = True
    last_version: str | None = None  # to say "Updated to …" once after an update
    extra: dict = field(default_factory=dict)
    settings_version: int = SETTINGS_VERSION

    @classmethod
    def load(cls) -> "Config":
        path = data_dir() / "config.json"
        try:
            raw = json.loads(path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in _migrate(raw).items() if k in known})

    def save(self) -> None:
        d = data_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.json").write_text(json.dumps(asdict(self), indent=2), "utf-8")


def _migrate(raw: dict) -> dict:
    """Settings saved by older versions held our old defaults, which the app never let anyone
    change. Replace those defaults; keep anything the person set themselves."""
    raw = dict(raw)
    version = int(raw.get("settings_version") or 1)
    if version < 2:
        # One O3in folder sorted by site and account, and a .o3in.json record beside every download.
        if raw.get("download_dir") == str(Path.home() / "Downloads" / "O3in"):
            raw["download_dir"] = str(default_download_dir())
        if raw.get("folder_template") == SORT_BY_SITE:
            raw["folder_template"] = ""
        if raw.get("write_metadata") is True:
            raw["write_metadata"] = False
    if version < 3:
        # The cover image saved as its own file beside every video.
        if raw.get("write_thumbnail") is True:
            raw["write_thumbnail"] = False
    if isinstance(raw.get("signin"), dict):
        raw["signin"] = {k: v for k, v in raw["signin"].items() if k != "threads"}  # Threads was removed
    raw["settings_version"] = SETTINGS_VERSION
    return raw
