"""Alarm notifications: phones, the frontend popup and snooze."""

from __future__ import annotations

from datetime import timedelta

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from homeassistant.components import frontend
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util

from custom_components.dusk_dawn.alerts import notify_targets
from custom_components.dusk_dawn.runtime import SNOOZE_MIN
from custom_components.dusk_dawn.state import default_state, normalize_auto


def test_auto_notify_options() -> None:
    auto = default_state()["auto"]
    assert auto["alarm_popup"] is True and auto["alarm_notify"] == []
    out = normalize_auto({"alarm_notify": ["notify.mobile_app_phone", "mobile_app_phone", "tablet"],
                          "alarm_popup": 0}, auto)
    assert out["alarm_notify"] == ["mobile_app_phone", "tablet"]
    assert out["alarm_popup"] is False
    for bad in (["Bad Name"], ["../x"], [""]):
        try:
            normalize_auto({"alarm_notify": bad}, auto)
        except ValueError:
            continue
        raise AssertionError(f"{bad} accepted")


async def test_notify_targets(hass: HomeAssistant) -> None:
    for name in ("telegram", "mobile_app_jakes_phone", "persistent_notification", "send_message"):
        async_mock_service(hass, "notify", name)
    assert notify_targets(hass) == [
        {"service": "mobile_app_jakes_phone", "name": "Jakes Phone", "mobile": True},
        {"service": "telegram", "name": "Telegram", "mobile": False},
    ]


async def test_phone_notification_and_actions(
    hass: HomeAssistant, setup_spot: MockConfigEntry, play_media_calls: list[ServiceCall]
) -> None:
    phone = async_mock_service(hass, "notify", "mobile_app_phone")
    other = async_mock_service(hass, "notify", "telegram")
    rt = setup_spot.runtime_data
    await rt.async_set_auto({"alarm_notify": ["mobile_app_phone", "telegram", "mobile_app_gone"]})

    await rt.async_ring("bells", 5, 0.5)
    await hass.async_block_till_done()
    assert len(phone) == 1 and len(other) == 1  # the missing phone is skipped, the others still get it
    data = phone[0].data
    assert "Bedroom" in data["title"]
    assert data["data"]["tag"] == f"dusk_dawn_alarm_{rt.entry_id}"
    assert [a["action"] for a in data["data"]["actions"]] == [
        f"DUSK_DAWN_SNOOZE_{rt.entry_id}", f"DUSK_DAWN_STOP_{rt.entry_id}"]
    assert data["data"]["push"] == {"interruption-level": "time-sensitive"}
    assert data["data"]["priority"] == "high" and data["data"]["ttl"] == 0
    assert "data" not in other[0].data  # other notify platforms only get title and message

    # "Snooze" on the phone: quiet now, the notification goes away, it rings again later
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"DUSK_DAWN_SNOOZE_{rt.entry_id}"})
    await hass.async_block_till_done()
    assert rt.state["alarm_ringing"] is False and rt.state["snooze_until"]
    assert phone[-1].data == {"message": "clear_notification", "data": {"tag": f"dusk_dawn_alarm_{rt.entry_id}"}}
    assert len(other) == 1  # nothing to clear there
    assert "snooze_until" not in rt._stored()

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=SNOOZE_MIN, seconds=5))
    await hass.async_block_till_done()
    assert rt.state["alarm_ringing"] is True and rt.state["snooze_until"] is None
    assert rt._last_ring == ("bells", 5.0, 0.5)
    assert len(phone) == 3 and phone[-1].data["message"] != "clear_notification"

    # an action of another spot is ignored, "Stop" ends it
    hass.bus.async_fire("mobile_app_notification_action", {"action": "DUSK_DAWN_STOP_other"})
    await hass.async_block_till_done()
    assert rt.state["alarm_ringing"] is True
    hass.bus.async_fire("mobile_app_notification_action", {"action": f"DUSK_DAWN_STOP_{rt.entry_id}"})
    await hass.async_block_till_done()
    assert rt.state["alarm_ringing"] is False
    assert phone[-1].data["message"] == "clear_notification"


async def test_stop_ends_snooze(hass: HomeAssistant, setup_spot: MockConfigEntry,
                                play_media_calls: list[ServiceCall]) -> None:
    rt = setup_spot.runtime_data
    await rt.async_snooze()  # nothing rings: nothing happens
    assert rt.state["snooze_until"] is None
    await rt.async_ring()
    await rt.async_snooze(3)
    assert rt.state["snooze_until"]
    await rt.async_stop_alarm()
    assert rt.state["snooze_until"] is None
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=10))
    await hass.async_block_till_done()
    assert rt.state["alarm_ringing"] is False


async def test_popup_subscription(
    hass: HomeAssistant, setup_spot: MockConfigEntry, hass_ws_client: WebSocketGenerator,
    play_media_calls: list[ServiceCall],
) -> None:
    # the popup script is loaded on every frontend page
    assert any("alarm-popup.js" in url for url in hass.data[frontend.DATA_EXTRA_MODULE_URL].urls)
    rt = setup_spot.runtime_data
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "dusk_dawn/alarm_popup"})
    assert (await ws.receive_json())["success"]
    assert (await ws.receive_json())["event"] == {"ringing": []}

    await rt.async_ring()
    assert (await ws.receive_json())["event"] == {
        "ringing": [{"entry_id": rt.entry_id, "name": "Bedroom", "snooze_min": SNOOZE_MIN}]}

    await ws.send_json_auto_id({"type": "dusk_dawn/command", "entry_id": rt.entry_id, "action": "snooze"})
    messages = [await ws.receive_json(), await ws.receive_json()]
    assert {"ringing": []} in [m.get("event") for m in messages]
    result = next(m for m in messages if m["type"] == "result")
    assert result["success"] and result["result"]["state"]["snooze_until"]
    await rt.async_stop_alarm()

    # switched off in the panel: no popup
    await rt.async_set_auto({"alarm_popup": False})
    await rt.async_ring()
    await hass.async_block_till_done()
    await ws.send_json_auto_id({"type": "dusk_dawn/spots"})
    msg = await ws.receive_json()
    assert msg["type"] == "result" and msg["result"]["spots"][0]["notify_targets"] == []
    await rt.async_stop_alarm()


async def test_spots_belong_to_users(
    hass: HomeAssistant, setup_spot: MockConfigEntry, hass_ws_client: WebSocketGenerator,
    hass_admin_user, hass_read_only_user, hass_read_only_access_token: str,
    play_media_calls: list[ServiceCall],
) -> None:
    """A spot with users is only shown to them (and to administrators); the popup only to them."""
    entry_id = setup_spot.entry_id
    admin = await hass_ws_client(hass)
    child = await hass_ws_client(hass, hass_read_only_access_token)

    async def call(ws, payload):
        await ws.send_json_auto_id(payload)
        return await ws.receive_json()

    # nobody chosen: everybody sees it and it counts as their own
    for ws in (admin, child):
        spots = (await call(ws, {"type": "dusk_dawn/spots"}))["result"]["spots"]
        assert [(s["entry_id"], s["mine"], s["users"]) for s in spots] == [(entry_id, True, [])]

    users = (await call(admin, {"type": "dusk_dawn/users"}))["result"]["users"]
    assert {u["id"] for u in users} >= {hass_admin_user.id, hass_read_only_user.id}
    assert not (await call(child, {"type": "dusk_dawn/users"}))["success"]

    # the spot becomes the child's (unknown ids are dropped); the entry reloads
    msg = await call(admin, {"type": "dusk_dawn/config", "entry_id": entry_id,
                             "users": [hass_read_only_user.id, "nobody"]})
    assert msg["result"]["options"]["users"] == [hass_read_only_user.id]
    await hass.async_block_till_done()
    rt = setup_spot.runtime_data
    assert rt.users == [hass_read_only_user.id]

    spots = (await call(admin, {"type": "dusk_dawn/spots"}))["result"]["spots"]
    assert [(s["entry_id"], s["mine"]) for s in spots] == [(entry_id, False)]  # the administrator manages it
    spots = (await call(child, {"type": "dusk_dawn/spots"}))["result"]["spots"]
    assert [(s["entry_id"], s["mine"]) for s in spots] == [(entry_id, True)]

    # popup: only for the child
    for ws in (admin, child):
        assert (await call(ws, {"type": "dusk_dawn/alarm_popup"}))["success"]
        assert (await ws.receive_json())["event"] == {"ringing": []}
    await rt.async_ring()
    assert (await child.receive_json())["event"]["ringing"][0]["entry_id"] == entry_id
    await child.send_json_auto_id({"type": "dusk_dawn/command", "entry_id": entry_id, "action": "stop_alarm"})
    got = [await child.receive_json(), await child.receive_json()]  # the result and the popup event, in any order
    assert any(m.get("success") for m in got) and any(m.get("event") == {"ringing": []} for m in got)
    # the administrator got no popup event in between: the next message is the answer to this call
    assert (await call(admin, {"type": "dusk_dawn/spots"}))["type"] == "result"

    # now it is the administrator's: the child neither sees nor controls it
    await call(admin, {"type": "dusk_dawn/config", "entry_id": entry_id, "users": [hass_admin_user.id]})
    await hass.async_block_till_done()
    assert (await call(child, {"type": "dusk_dawn/spots"}))["result"]["spots"] == []
    msg = await call(child, {"type": "dusk_dawn/command", "entry_id": entry_id, "action": "play"})
    assert not msg["success"] and msg["error"]["code"] == "not_found"
    assert setup_spot.runtime_data.state["playing"] is False


async def test_options_flow_keeps_users(hass: HomeAssistant, setup_spot: MockConfigEntry) -> None:
    hass.config_entries.async_update_entry(setup_spot, options={**setup_spot.data, "users": ["abc"]})
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(setup_spot.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": "Bedroom", "speakers": ["media_player.bedroom"], "lights": []})
    assert result["data"]["users"] == ["abc"]
