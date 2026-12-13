"""Screen brightness settings: app/brightness.json.

One place for the rules, used by everything that touches the file:
  - the viewer applies it (a software dimming overlay, checked every 2 s);
  - the bot changes it with /brightness;
  - the LAN dashboard changes it on its /brightness page.

Settings (all optional in the file; missing ones take DEFAULTS):
  auto         False: always `level`; True: `day_level` from `day_start`,
               `night_level` from `night_start` (local time, "HH:MM")
  level        0-100, the manual brightness
  day_level    0-100
  night_level  0-100
  day_start    "HH:MM"
  night_start  "HH:MM"

No imports beyond the standard library: the dashboard loads this file by path.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

FILE = Path(__file__).resolve().parent / "brightness.json"

DEFAULTS = {
    "auto": False, "level": 100,
    "day_level": 100, "night_level": 20,
    "day_start": "07:00", "night_start": "22:00",
}

_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def valid_time(value: str) -> bool:
    """"HH:MM", 00:00 to 23:59."""
    return bool(_TIME.match(value or ""))


def clamp(value) -> int:
    return max(0, min(100, int(value)))


def load(path: Path | None = None) -> dict:
    """The settings, DEFAULTS filled in; DEFAULTS if the file is missing or unreadable."""
    try:
        return {**DEFAULTS, **json.loads(Path(path or FILE).read_text())}
    except Exception:
        return dict(DEFAULTS)


def save(data: dict, path: Path | None = None) -> None:
    """Write the settings in one step (a temporary file, then a rename), so the viewer
    never reads a half-written file."""
    path = Path(path or FILE)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    os.replace(tmp, path)


def is_night(data: dict, hhmm: str) -> bool:
    """With auto on: night from night_start until day_start."""
    return hhmm >= data.get("night_start", "22:00") or hhmm < data.get("day_start", "07:00")


def level_at(data: dict, hhmm: str) -> int:
    """The brightness (0-100) these settings give at local time hhmm ("HH:MM")."""
    if data.get("auto"):
        key = "night_level" if is_night(data, hhmm) else "day_level"
        return clamp(data.get(key, DEFAULTS[key]))
    return clamp(data.get("level", 100))
