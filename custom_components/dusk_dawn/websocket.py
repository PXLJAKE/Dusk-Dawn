"""Websocket API for the panel (contract section 4)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_FRIENDLY_NAME, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import CONF_LIGHTS, CONF_PRESENCE, CONF_SPEAKERS, CONF_USERS, DOMAIN, SIGNAL_STATE
from .runtime import SNOOZE_MIN, SpotError
from .samples import DecodeError
from .uploads import get_library, refresh_engines

if TYPE_CHECKING:
    from .runtime import SpotRuntime

DEBOUNCE_S = 0.1
PRESENCE_CLASSES = ("occupancy", "motion", "presence")

ACTIONS = (
    "play", "stop", "toggle", "set_level", "set_volume", "apply_preset", "save_preset", "delete_preset",
    "set_timer", "good_night", "light", "set_alarm", "delete_alarm", "ring", "stop_alarm", "preview_tone",
    "set_auto", "activate_scene", "update_preset", "reorder_presets", "restore_presets",
    "snooze",
)


@callback
def async_setup_websocket(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_spots)
    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_alarm_popup)
    websocket_api.async_register_command(hass, ws_command)
    websocket_api.async_register_command(hass, ws_config)
    websocket_api.async_register_command(hass, ws_entities)
    websocket_api.async_register_command(hass, ws_users)
    websocket_api.async_register_command(hass, ws_sounds)
    websocket_api.async_register_command(hass, ws_sound_delete)
    websocket_api.async_register_command(hass, ws_sound_add)
    websocket_api.async_register_command(hass, ws_sound_rename)
    websocket_api.async_register_command(hass, ws_sound_remove)


def _spots(hass: HomeAssistant) -> list[SpotRuntime]:
    return [
        e.runtime_data for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED
    ]


def _spot(hass: HomeAssistant, entry_id: str) -> SpotRuntime | None:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        return None
    return entry.runtime_data


@websocket_api.websocket_command({vol.Required("type"): "dusk_dawn/spots"})
@callback
def ws_spots(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The spots of the connected user. Administrators get all of them, their own first."""
    user = connection.user
    spots = [rt for rt in _spots(hass) if rt.visible_to(user)]
    # explicitly mine, then shared ones, then (administrators only) those of other people
    spots.sort(key=lambda rt: 0 if user.id in rt.users else 1 if not rt.users else 2)
    connection.send_result(msg["id"], {"spots": [{**rt.spot_info(), "mine": rt.is_users(user)} for rt in spots]})


@websocket_api.websocket_command({vol.Required("type"): "dusk_dawn/subscribe"})
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Send ``{entry_id, state}`` whenever a spot changes (debounced per spot)."""
    msg_id = msg["id"]
    pending: dict[str, Any] = {}  # entry_id -> TimerHandle

    @callback
    def _send(entry_id: str) -> None:
        pending.pop(entry_id, None)
        if (rt := _spot(hass, entry_id)) is not None and rt.visible_to(connection.user):
            connection.send_message(websocket_api.event_message(msg_id, {"entry_id": entry_id,
                                                                         "state": rt.snapshot()}))

    @callback
    def _changed(entry_id: str) -> None:
        if entry_id not in pending:
            pending[entry_id] = hass.loop.call_later(DEBOUNCE_S, _send, entry_id)

    unsub = async_dispatcher_connect(hass, SIGNAL_STATE, _changed)

    @callback
    def _unsubscribe() -> None:
        unsub()
        for handle in pending.values():
            handle.cancel()
        pending.clear()

    connection.subscriptions[msg_id] = _unsubscribe
    connection.send_result(msg_id)
    for rt in _spots(hass):  # initial state, so the panel never misses a change
        if not rt.visible_to(connection.user):
            continue
        connection.send_message(websocket_api.event_message(msg_id, {"entry_id": rt.entry_id,
                                                                     "state": rt.snapshot()}))


@websocket_api.websocket_command({vol.Required("type"): "dusk_dawn/alarm_popup"})
@callback
def ws_alarm_popup(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """For alarm-popup.js: send ``{ringing: [...]}`` whenever the list of ringing spots changes."""
    msg_id = msg["id"]
    last: list[Any] = [None]

    def _ringing() -> list[dict[str, Any]]:
        return [
            {"entry_id": rt.entry_id, "name": rt.name, "snooze_min": SNOOZE_MIN}
            for rt in _spots(hass)
            if rt.state["alarm_ringing"] and rt.state["auto"].get("alarm_popup", True)
            and rt.is_users(connection.user)  # only the people the spot belongs to, not every administrator
        ]

    @callback
    def _changed(_entry_id: str | None = None) -> None:
        ringing = _ringing()
        if ringing != last[0]:
            last[0] = ringing
            connection.send_message(websocket_api.event_message(msg_id, {"ringing": ringing}))

    connection.subscriptions[msg_id] = async_dispatcher_connect(hass, SIGNAL_STATE, _changed)
    connection.send_result(msg_id)
    _changed()


def _opt_int(value: Any) -> int | None:
    return None if value is None else int(value)


async def _dispatch(rt: SpotRuntime, action: str, msg: dict[str, Any]) -> None:
    if action == "play":
        await rt.async_play(preset=msg.get("preset"), volume=msg.get("volume"),
                            timer=_opt_int(msg["timer"]) if "timer" in msg else -1)
    elif action == "stop":
        await rt.async_stop()
    elif action == "toggle":
        await rt.async_toggle()
    elif action == "set_level":
        await rt.async_set_level(msg["sound"], float(msg["level"]))
    elif action == "set_volume":
        await rt.async_set_volume(float(msg["volume"]))
    elif action == "apply_preset":
        await rt.async_apply_preset(msg["preset_id"])
    elif action == "save_preset":
        await rt.async_save_preset(msg["name"], msg.get("icon"),
                                   **{k: msg[k] for k in ("volume", "timer", "light") if k in msg})
    elif action == "activate_scene":
        await rt.async_activate_scene(msg["preset_id"])
    elif action == "update_preset":
        await rt.async_update_preset(msg["preset_id"], dict(msg.get("scene") or {}), bool(msg.get("take_mix")))
    elif action == "reorder_presets":
        await rt.async_reorder_presets([str(i) for i in msg["order"]])
    elif action == "restore_presets":
        await rt.async_restore_presets()
    elif action == "delete_preset":
        await rt.async_delete_preset(msg["preset_id"])
    elif action == "set_timer":
        await rt.async_set_timer(_opt_int(msg.get("minutes")))
    elif action == "good_night":
        await rt.async_good_night()
    elif action == "light":
        await rt.async_light(on=msg.get("on"), brightness=_opt_int(msg.get("brightness")),
                             kelvin=_opt_int(msg.get("kelvin")), effect=msg.get("effect"),
                             minutes=msg.get("minutes"))
    elif action == "set_alarm":
        await rt.async_set_alarm(dict(msg["alarm"]))
    elif action == "delete_alarm":
        # "id" is taken by the websocket message id, so the alarm id comes as alarm_id
        alarm_id = msg.get("alarm_id") or (msg.get("alarm") or {}).get("id")
        if not alarm_id:
            raise KeyError("alarm_id")
        await rt.async_delete_alarm(str(alarm_id))
    elif action == "ring":
        await rt.async_ring(msg.get("tone"), msg.get("duration"))
    elif action == "stop_alarm":
        await rt.async_stop_alarm()
    elif action == "snooze":
        await rt.async_snooze(msg.get("minutes"))
    elif action == "preview_tone":
        await rt.async_preview_tone(msg["tone"])
    elif action == "set_auto":
        await rt.async_set_auto(dict(msg["auto"]))


@websocket_api.websocket_command(
    vol.All(
        # the action's own arguments are extra keys, checked in _dispatch
        vol.Schema(
            {
                vol.Required("type"): "dusk_dawn/command",
                vol.Required("entry_id"): str,
                vol.Required("action"): vol.In(ACTIONS),
            },
            extra=vol.ALLOW_EXTRA,
        )
    )
)
@websocket_api.async_response
async def ws_command(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    rt = _spot(hass, msg["entry_id"])
    if rt is None or not rt.visible_to(connection.user):  # a spot of somebody else looks like no spot
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown spot")
        return
    try:
        await _dispatch(rt, msg["action"], msg)
    except KeyError as err:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, f"Missing field {err}")
        return
    except (SpotError, ValueError, TypeError) as err:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, str(err))
        return
    connection.send_result(msg["id"], {"state": rt.snapshot()})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "dusk_dawn/config",
        vol.Required("entry_id"): str,
        vol.Optional("name"): str,
        vol.Optional("speakers"): [str],
        vol.Optional("lights"): [str],
        vol.Optional("presence"): vol.Any(None, str),
        vol.Optional("users"): [str],
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_config(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown spot")
        return
    options = {**entry.data, **entry.options}
    for key, conf in (("name", CONF_NAME), ("speakers", CONF_SPEAKERS), ("lights", CONF_LIGHTS),
                      ("presence", CONF_PRESENCE)):
        if key in msg:
            options[conf] = msg[key] or None if key == "presence" else msg[key]
    if "users" in msg:
        known = {u.id for u in await hass.auth.async_get_users()}
        options[CONF_USERS] = [u for u in dict.fromkeys(msg["users"]) if u in known]
    title = options.get(CONF_NAME) or entry.title
    # the update listener reloads the entry with the new options
    hass.config_entries.async_update_entry(entry, options=options, title=title)
    connection.send_result(msg["id"], {"entry_id": entry.entry_id, "options": options})


@websocket_api.websocket_command({vol.Required("type"): "dusk_dawn/users"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_users(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The people who can log in, for "who uses this spot" in the settings."""
    users = [
        {"id": u.id, "name": u.name or "?", "admin": u.is_admin}
        for u in await hass.auth.async_get_users()
        if u.is_active and not u.system_generated
    ]
    users.sort(key=lambda u: u["name"].casefold())
    connection.send_result(msg["id"], {"users": users})


@websocket_api.websocket_command({vol.Required("type"): "dusk_dawn/entities"})
@callback
def ws_entities(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    out = []
    for state in hass.states.async_all(("media_player", "light", "binary_sensor")):
        device_class = state.attributes.get(ATTR_DEVICE_CLASS)
        if state.domain == "binary_sensor" and device_class not in PRESENCE_CLASSES:
            continue
        out.append({
            "entity_id": state.entity_id,
            "name": state.attributes.get(ATTR_FRIENDLY_NAME) or state.entity_id,
            "domain": state.domain,
            "device_class": device_class,
        })
    out.sort(key=lambda e: (e["domain"], e["name"].casefold()))
    connection.send_result(msg["id"], {"entities": out})


@websocket_api.websocket_command({vol.Required("type"): "dusk_dawn/sounds"})
@callback
def ws_sounds(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The own sounds: ``{sounds: [{id, name, files: [{id, name, duration, added}]}]}``."""
    connection.send_result(msg["id"], get_library(hass).listing())


@websocket_api.websocket_command({vol.Required("type"): "dusk_dawn/sound_delete", vol.Required("file_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_sound_delete(hass: HomeAssistant, connection: websocket_api.ActiveConnection,
                          msg: dict[str, Any]) -> None:
    """Delete one recording of an own sound."""
    library = get_library(hass)
    entry = await hass.async_add_executor_job(library.delete, msg["file_id"])
    if entry is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown file")
        return
    refresh_engines(hass, entry.sound)
    connection.send_result(msg["id"], library.listing())


@websocket_api.websocket_command({vol.Required("type"): "dusk_dawn/sound_add", vol.Required("name"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_sound_add(hass: HomeAssistant, connection: websocket_api.ActiveConnection,
                       msg: dict[str, Any]) -> None:
    """Create a new, empty own sound with a name."""
    library = get_library(hass)
    try:
        sound = await hass.async_add_executor_job(library.add_sound, msg["name"])
    except DecodeError as err:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, str(err))
        return
    refresh_engines(hass)
    connection.send_result(msg["id"], {**library.listing(), "sound": sound.id})


@websocket_api.websocket_command({
    vol.Required("type"): "dusk_dawn/sound_rename", vol.Required("sound"): str, vol.Required("name"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_sound_rename(hass: HomeAssistant, connection: websocket_api.ActiveConnection,
                          msg: dict[str, Any]) -> None:
    library = get_library(hass)
    try:
        await hass.async_add_executor_job(library.rename_sound, msg["sound"], msg["name"])
    except DecodeError as err:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, str(err))
        return
    refresh_engines(hass)
    connection.send_result(msg["id"], library.listing())


@websocket_api.websocket_command({vol.Required("type"): "dusk_dawn/sound_remove", vol.Required("sound"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_sound_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection,
                          msg: dict[str, Any]) -> None:
    """Delete an own sound together with all its recordings."""
    library = get_library(hass)
    gone = await hass.async_add_executor_job(library.delete_sound, msg["sound"])
    refresh_engines(hass)
    connection.send_result(msg["id"], {**library.listing(), "removed": len(gone)})
