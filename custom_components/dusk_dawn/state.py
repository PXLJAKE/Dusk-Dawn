"""Runtime state model (contract section 2): defaults, validation, helpers."""

from __future__ import annotations

import copy
import re
import secrets
from datetime import datetime, time, timedelta
from typing import Any

from .const import ALARM_TONES, BUILTIN_PRESETS, REMOVED_TONES, SOUNDS
from .samples import is_own

TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
NOTIFY_RE = re.compile(r"^[a-z0-9_]{1,80}$")

DEFAULT_AUTO: dict[str, Any] = {
    "presence_start": False,
    "presence_from": "20:00",
    "presence_to": "02:00",
    "presence_stop_min": 15,
    "presence_mode": "presence",  # "presence": only with someone there; "window": by time only
    "presence_min": 10,           # presence mode: somebody must be there this long (minutes) before sounds start
    "pause_on_music": False,
    "night_light_with_sound": False,
    "start_scene": "gute_nacht",  # scene started by the presence automation and the good-night action
    "alarm_popup": True,          # dialog in the Home Assistant frontend while the alarm rings
    "alarm_notify": [],           # notify actions (without "notify.") that get a message when the alarm rings
}

DEFAULT_ALARM: dict[str, Any] = {
    "enabled": True,
    "time": "07:00",
    "days": [0, 1, 2, 3, 4],
    "tone": "bells",
    "duration_min": 10,
    "volume": 0.6,
    "sunrise": True,
    "sunrise_min": 30,
}


def default_state() -> dict[str, Any]:
    """A fresh runtime state."""
    return {
        "playing": False,
        "preset": None,
        "levels": dict.fromkeys(SOUNDS, 0.0),
        "volume": 0.5,
        "timer": {"minutes": None, "ends_at": None},
        # "effect" is an addition to the contract: the running light effect, if any
        "light": {"on": False, "brightness": 128, "kelvin": 2700, "effect": None, "rgb": None},
        "alarms": [],
        # addition to the contract: master switch behind switch.alarms_enabled
        "alarms_enabled": True,
        "auto": dict(DEFAULT_AUTO),
        "presets": copy.deepcopy(BUILTIN_PRESETS),
        "hidden_presets": [],  # built-in suggestions the user removed
        "alarm_ringing": False,
        "snooze_until": None,  # ISO time at which a snoozed alarm rings again
        "next_alarm": None,
    }


def merge_stored(stored: dict[str, Any] | None) -> dict[str, Any]:
    """Merge a stored state over the defaults; transient fields are reset."""
    state = default_state()
    if not stored:
        return state
    for key in ("preset", "volume", "alarms", "alarms_enabled"):
        if key in stored:
            state[key] = stored[key]
    state["levels"].update({k: float(v) for k, v in stored.get("levels", {}).items() if k in SOUNDS or is_own(k)})
    state["timer"]["minutes"] = stored.get("timer", {}).get("minutes")
    light = stored.get("light", {})
    state["light"].update({k: light[k] for k in ("brightness", "kelvin") if k in light})
    state["auto"].update({k: v for k, v in stored.get("auto", {}).items() if k in DEFAULT_AUTO})
    state["presets"] = merge_presets(stored.get("presets", []), stored.get("hidden_presets", []))
    state["hidden_presets"] = [i for i in stored.get("hidden_presets", []) if i in {p["id"] for p in BUILTIN_PRESETS}]
    state["alarms"] = [normalize_alarm(a) for a in state["alarms"]]
    return state


def _clamp(value: Any, lo: float, hi: float) -> float:
    return min(max(float(value), lo), hi)


# ---------------------------------------------------------------- scenes (presets)
# A scene ("Klangwelt") is a preset with optional extras: volume, sleep timer and light. Missing extras leave the
# current value alone. Built-ins are suggestions: they can be edited (stored with ``edited``) and removed (hidden).
LIGHT_MODES = ("keep", "off", "white", "color", "gradient", "candle", "fade")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
SCENE_EXTRAS = ("volume", "timer", "light")


def _hex(value: Any, default: str) -> str:
    value = str(value or "")
    return value.lower() if HEX_RE.match(value) else default


def normalize_light(light: Any) -> dict[str, Any] | None:
    """Validate a scene's light setting; ``None`` = leave the light alone."""
    if not isinstance(light, dict):
        return None
    mode = light.get("mode", "keep")
    if mode not in LIGHT_MODES:
        raise ValueError(f"unknown light mode {mode!r}")
    if mode == "keep":
        return None
    out: dict[str, Any] = {"mode": mode}
    bri = int(_clamp(light.get("brightness", 40), 1, 100))
    if mode in ("white", "fade"):
        out.update(brightness=bri, kelvin=int(_clamp(light.get("kelvin", 2200), 1800, 6500)))
    elif mode == "color":
        out.update(brightness=bri, color=_hex(light.get("color"), "#ff8a3d"))
    elif mode == "candle":
        out.update(brightness=bri)
    elif mode == "gradient":
        out.update(
            color=_hex(light.get("color"), "#ff8a3d"), brightness=bri,
            to_color=_hex(light.get("to_color"), "#3b1f6e"),
            to_brightness=int(_clamp(light.get("to_brightness", 0), 0, 100)),
            minutes=int(_clamp(light.get("minutes", 30), 1, 180)),
        )
    return out


def normalize_scene(data: dict[str, Any], current: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate the editable fields of a scene (name, icon, levels, volume, timer, light)."""
    out = dict(current or {})
    if "name" in data:
        name = str(data["name"]).strip()[:40]
        if not name:
            raise ValueError("A scene needs a name")
        out["name"] = name
    if "icon" in data and str(data["icon"] or "").startswith("mdi:"):
        out["icon"] = str(data["icon"])
    if "levels" in data:
        out["levels"] = {
            str(k): round(_clamp(v, 0, 1), 3) for k, v in dict(data["levels"]).items()
            if (k in SOUNDS or is_own(str(k))) and float(v) > 0
        }
    if "volume" in data:
        out["volume"] = None if data["volume"] is None else round(_clamp(data["volume"], 0, 1), 3)
    if "timer" in data:  # "keep" = leave the sleep timer alone, None = off, minutes
        t = data["timer"]
        out["timer"] = "keep" if t == "keep" else (int(_clamp(t, 1, 240)) if t else None)
    if "light" in data:
        out["light"] = normalize_light(data["light"])
    return out


def merge_presets(stored: list[dict[str, Any]], hidden: list[str]) -> list[dict[str, Any]]:
    """Built-ins from the code (or their edited copy) plus the user's scenes, in the stored order,
    the user's own scenes always first."""
    builtins = {p["id"]: p for p in copy.deepcopy(BUILTIN_PRESETS)}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in stored:
        pid = str(raw.get("id", ""))
        if pid in seen:
            continue
        if pid in builtins:
            if pid in hidden:
                continue
            p = builtins[pid]
            if raw.get("edited"):
                try:
                    p = {**p, **normalize_scene(raw), "edited": True}
                except (ValueError, TypeError):
                    pass
        elif pid.startswith("user_"):
            try:
                p = {"id": pid, "builtin": False, "icon": "mdi:playlist-music", "levels": {},
                     **normalize_scene({k: raw[k] for k in ("name", "icon", "levels", *SCENE_EXTRAS) if k in raw})}
            except (ValueError, TypeError):
                continue
            if "name" not in p:
                continue
        else:
            continue
        out.append(p)
        seen.add(pid)
    out += [p for pid, p in builtins.items() if pid not in seen and pid not in hidden]
    return sort_presets(out)


def sort_presets(presets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Own scenes first, built-in suggestions after; the order inside each group is kept."""
    return [p for p in presets if not p.get("builtin")] + [p for p in presets if p.get("builtin")]


def normalize_alarm(alarm: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate an alarm dict, filling gaps from ``existing`` or the defaults."""
    out = dict(DEFAULT_ALARM)
    if existing:
        out.update(existing)
    out.update({k: v for k, v in alarm.items() if k in DEFAULT_ALARM or k == "id"})
    if not TIME_RE.match(str(out["time"])):
        raise ValueError(f"invalid time {out['time']!r}, expected HH:MM")
    days = sorted({int(d) for d in out["days"]})
    if any(d < 0 or d > 6 for d in days):
        raise ValueError("days must be 0..6 (Monday = 0)")
    out["tone"] = REMOVED_TONES.get(out["tone"], out["tone"])  # alarms with the removed bird chorus ring bells
    if out["tone"] not in ALARM_TONES:
        raise ValueError(f"unknown tone {out['tone']!r}")
    return {
        "id": str(out.get("id") or secrets.token_hex(4)),
        "enabled": bool(out["enabled"]),
        "time": str(out["time"]),
        "days": days,
        "tone": out["tone"],
        "duration_min": int(_clamp(out["duration_min"], 1, 120)),
        "volume": _clamp(out["volume"], 0, 1),
        "sunrise": bool(out["sunrise"]),
        "sunrise_min": int(_clamp(out["sunrise_min"], 1, 120)),
    }


def normalize_auto(auto: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    out = dict(current)
    for key, value in auto.items():
        if key not in DEFAULT_AUTO:
            raise ValueError(f"unknown auto option {key!r}")
        if key in ("presence_from", "presence_to"):
            if not TIME_RE.match(str(value)):
                raise ValueError(f"invalid time {value!r}, expected HH:MM")
            out[key] = str(value)
        elif key == "presence_stop_min":
            out[key] = int(_clamp(value, 0, 240))
        elif key == "presence_min":
            out[key] = int(_clamp(value, 0, 120))
        elif key == "start_scene":
            out[key] = str(value or "")[:40]
        elif key == "alarm_notify":
            names = [str(v).removeprefix("notify.") for v in (value or [])]
            if any(not NOTIFY_RE.match(n) for n in names):
                raise ValueError("alarm_notify must be a list of notify action names")
            out[key] = list(dict.fromkeys(names))[:10]
        elif key == "presence_mode":
            if value not in ("presence", "window"):
                raise ValueError(f"invalid presence_mode {value!r}")
            out[key] = value
        else:
            out[key] = bool(value)
    return out


def parse_hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def in_window(now: time, start: str, end: str) -> bool:
    """Is ``now`` within [start, end)? Windows may wrap around midnight."""
    s, e = parse_hhmm(start), parse_hhmm(end)
    if s <= e:
        return s <= now < e
    return now >= s or now < e


def next_ring(alarm: dict[str, Any], after: datetime) -> datetime | None:
    """Next ring time of ``alarm`` strictly after ``after`` (timezone-aware)."""
    t = parse_hhmm(alarm["time"])
    days = alarm["days"]
    base = after.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    for offset in range(8):
        # aware datetime arithmetic keeps the wall clock time across DST changes
        candidate = base + timedelta(days=offset)
        if candidate > after and (not days or candidate.weekday() in days):
            return candidate
    return None


def find_preset(presets: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    """Look a preset up by id or (case-insensitive) name."""
    for p in presets:
        if p["id"] == key:
            return p
    low = key.casefold()
    for p in presets:
        if p["name"].casefold() == low:
            return p
    return None


# Volume taper of the synthesised sounds. The old slider (0 dB at 100 %, -20 dB at 50 %) was too loud next to
# music from AirPlay / Music Assistant, so the slider now tops out at -18 dB and falls off at the same rate (about 54 dB
# down at 10 %). ``master_taper`` converts a slider position into the value the engines' own curve needs.
TAPER_TOP = 0.13     # gain at slider 100 %  (-18 dB, about half as loud as before to the ear)
TAPER_SLOPE = 2.0    # decades of gain over the slider range


def _engine_gain(m: float) -> float:
    """Gain the engines' ``volume_curve`` gives to master value ``m`` (same formula as the Rust core)."""
    return 0.0 if m <= 0 else 10 ** ((m - 1.0) * 2.0) * min(1.0, m * 10)


def master_gain(v: float) -> float:
    """Target gain for slider position ``v`` (0..1)."""
    v = min(max(float(v), 0.0), 1.0)
    return 0.0 if v <= 0 else TAPER_TOP * 10 ** ((v - 1.0) * TAPER_SLOPE) * min(1.0, v * 10)


def _engine_master_for(gain: float) -> float:
    """Inverse of ``_engine_gain``: the engine value that gives ``gain``."""
    if gain <= 0:
        return 0.0
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if _engine_gain(mid) < gain:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def master_taper(v: float) -> float:
    """Master value for the engines (0..1) that yields ``master_gain(v)``."""
    return _engine_master_for(master_gain(v))


ALARM_TRIM = 0.25  # alarm tones were still too loud: -12 dB at every slider position


def alarm_taper(v: float) -> float:
    """Alarm volume for the engines that is ``ALARM_TRIM`` times as loud as the slider position ``v`` used to be."""
    return _engine_master_for(ALARM_TRIM * _engine_gain(min(max(float(v), 0.0), 1.0)))
