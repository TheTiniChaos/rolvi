"""User settings: defaults, saved changes, and one-time overrides.

Order: default -> saved (settings.json) -> one-time override for a single call.
"""

import json
import os
from pathlib import Path

from .config import DEFAULTS, PREFS, SOURCES


def home_dir() -> Path:
    env = os.environ.get("ROLVI_HOME")
    if env:
        return Path(env)
    home = Path.home() / ".rolvi"
    if not home.exists():
        _move_old_home(Path.home() / ".project_x", home)
    return home


def _move_old_home(old: Path, new: Path) -> None:
    """Rolvi was called Project X: copy saved jobs and settings over once (the old folder is kept)."""
    if not old.is_dir():
        return
    import shutil
    try:
        shutil.copytree(old, new, ignore=shutil.ignore_patterns("data"))   # data downloads again
        if (new / "projectx.db").exists():
            (new / "projectx.db").rename(new / "rolvi.db")
    except OSError:
        pass


def settings_file() -> Path:
    return home_dir() / "settings.json"


def _validate_pref(key: str, value):
    kind = PREFS[key][1]
    if kind.startswith("choice:"):
        options = kind.split(":", 1)[1].split(",")
        if value not in options:
            raise ValueError(f"{key} must be one of: {', '.join(options)}")
        return value
    if kind == "bool":
        if isinstance(value, str) and value.lower() in ("true", "on", "yes", "1", "false", "off", "no", "0"):
            return value.lower() in ("true", "on", "yes", "1")
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true or false")
        return value
    if kind == "zip":
        if value in (None, ""):
            return None
        z = str(value).strip()
        if not z.isdigit() or len(z) > 5:
            raise ValueError(f"'{z}' is not a 5 digit ZIP code")
        return z.zfill(5)
    raise ValueError(f"Unknown kind for {key}")


def validate(key: str, value):
    if key in PREFS:
        return _validate_pref(key, value)
    if key not in DEFAULTS:
        raise ValueError(f"Unknown setting '{key}'. Use show_settings to see the list.")
    kind = DEFAULTS[key][1]
    if kind == "rates":
        if not isinstance(value, list) or len(value) != len(DEFAULTS[key][0]):
            raise ValueError(f"{key} needs a list of {len(DEFAULTS[key][0])} rates")
        if any(not isinstance(v, (int, float)) or not 0 <= v <= 1 for v in value):
            raise ValueError(f"{key}: each rate must be between 0 and 1 (e.g. 0.22 for 22%)")
        return [float(v) for v in value]
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{key} must be a number")
    if kind == "rate" and not 0 <= value <= 1:
        raise ValueError(f"{key} must be between 0 and 1 (e.g. 0.05 for 5%)")
    if value < 0:
        raise ValueError(f"{key} cannot be negative")
    return float(value)


def load_saved() -> dict:
    f = settings_file()
    if not f.exists():
        return {}
    try:
        data = json.loads(f.read_text())
    except (json.JSONDecodeError, OSError):
        return {}
    return {k: v for k, v in data.items() if k in DEFAULTS or k in PREFS}


def save(key: str, value) -> dict:
    value = validate(key, value)
    saved = load_saved()
    saved[key] = value
    settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings_file().write_text(json.dumps(saved, indent=2))
    return saved


def reset(key: str | None = None) -> dict:
    saved = load_saved()
    if key:
        if key not in DEFAULTS and key not in PREFS:
            raise ValueError(f"Unknown setting '{key}'")
        saved.pop(key, None)
    else:
        saved = {}
    settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings_file().write_text(json.dumps(saved, indent=2))
    return saved


def resolve(overrides: dict | None = None) -> tuple[dict, list[dict]]:
    """Return (values, custom) where custom lists every value that is not the default."""
    values = {k: d[0] for k, d in DEFAULTS.items()}
    values.update({k: d[0] for k, d in PREFS.items()})
    saved = load_saved()
    values.update(saved)
    once = {k: validate(k, v) for k, v in (overrides or {}).items()}
    values.update(once)
    custom = []
    for k, v in values.items():
        if k in DEFAULTS and v != DEFAULTS[k][0]:
            custom.append({"setting": k, "value": v, "default": DEFAULTS[k][0],
                           "type": "one-time" if k in once else "saved"})
    return values, custom


def describe() -> list[dict]:
    values, _ = resolve()
    saved = load_saved()
    return [
        {"setting": k, "current": values[k], "default": d[0], "changed": k in saved,
         "description": d[3], "source": SOURCES[d[2]][0], "source_url": SOURCES[d[2]][1]}
        for k, d in DEFAULTS.items()
    ] + [
        {"setting": k, "current": values[k], "default": d[0], "changed": k in saved,
         "description": d[2], "source": "Your preference", "source_url": None}
        for k, d in PREFS.items()
    ]


def prefs() -> dict:
    values, _ = resolve()
    return {k: values[k] for k in PREFS}
