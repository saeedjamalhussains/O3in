"""Filename and path sanitisation."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
MAX_COMPONENT = 150


def safe_component(name: str, fallback: str = "untitled") -> str:
    """Make one path component safe on Windows, macOS and Linux."""
    name = unicodedata.normalize("NFC", str(name or ""))
    name = _BAD_CHARS.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name or set(name) <= {"_", "."}:
        name = fallback
    if name.split(".")[0].upper() in _RESERVED:
        name = "_" + name
    encoded = name.encode("utf-8")
    if len(encoded) > MAX_COMPONENT:
        name = encoded[:MAX_COMPONENT].decode("utf-8", "ignore").rstrip(" .")
    return name


def safe_join(root: Path, *parts: str) -> Path:
    """Join sanitised components under root, refusing anything that escapes it."""
    root = Path(root).expanduser().resolve()
    target = root.joinpath(*(safe_component(p) for p in parts)).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"Refusing path outside download root: {target}")
    return target


def render_template(template: str, fields: dict[str, object]) -> list[str]:
    """Render a folder/filename template like '{platform}/{uploader}/{title} [{id}]'
    into sanitised path components. Unknown fields become 'unknown'."""
    class _D(dict):
        def __missing__(self, key):
            return "unknown"

    clean = _D({k: ("unknown" if v in (None, "") else str(v)) for k, v in fields.items()})
    out = []
    for piece in template.split("/"):
        rendered = piece.format_map(clean)
        out.append(safe_component(rendered))
    return out
