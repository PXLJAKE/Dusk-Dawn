"""Tell people that the alarm rings: push notifications and the popup in the frontend.

* Phones: every chosen ``notify.*`` action gets a message. The Home Assistant
  companion apps (``notify.mobile_app_*``) get it time-sensitive, with the
  buttons "Snooze" and "Stop"; it is cleared again when the alarm ends.
* Frontend: ``alarm-popup.js`` is loaded on every page of the Home Assistant
  frontend (also inside the companion app) and shows a dialog while a spot
  rings. It gets its data from the ``dusk_dawn/alarm_popup`` subscription.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import NAME, PANEL_URL_PATH

if TYPE_CHECKING:
    from .runtime import SpotRuntime

_LOGGER = logging.getLogger(__name__)

NOTIFY_DOMAIN = "notify"
MOBILE_PREFIX = "mobile_app_"
ACTION_EVENT = "mobile_app_notification_action"
ACTION_STOP = "DUSK_DAWN_STOP"
ACTION_SNOOZE = "DUSK_DAWN_SNOOZE"
# notify actions that are no phones or people
SKIP_TARGETS = ("persistent_notification", "send_message", "notify")

TEXTS = {
    "de": {"title": "Wecker", "message": "Guten Morgen! Zeit aufzustehen.", "snooze": "Schlummern ({m} min)",
           "stop": "Wecker aus"},
    "en": {"title": "Alarm", "message": "Good morning! Time to get up.", "snooze": "Snooze ({m} min)",
           "stop": "Stop alarm"},
}


def notify_targets(hass: HomeAssistant) -> list[dict[str, Any]]:
    """The notify actions that can be chosen, phones with the companion app first."""
    names = [n for n in hass.services.async_services_for_domain(NOTIFY_DOMAIN) if n not in SKIP_TARGETS]
    names.sort(key=lambda n: (not n.startswith(MOBILE_PREFIX), n))
    return [{"service": n, "name": n.removeprefix(MOBILE_PREFIX).replace("_", " ").strip().title(),
             "mobile": n.startswith(MOBILE_PREFIX)} for n in names]


class AlarmAlerts:
    """Notifications of one spot."""

    def __init__(self, hass: HomeAssistant, runtime: SpotRuntime) -> None:
        self.hass = hass
        self.rt = runtime
        self._sent: list[str] = []  # notify actions that got the current alarm
        self._unsub: CALLBACK_TYPE | None = None

    @property
    def tag(self) -> str:
        return f"dusk_dawn_alarm_{self.rt.entry_id}"

    def _texts(self) -> dict[str, str]:
        return TEXTS["de" if str(self.hass.config.language).lower().startswith("de") else "en"]

    @callback
    def async_start(self) -> None:
        self._unsub = self.hass.bus.async_listen(ACTION_EVENT, self._action)

    @callback
    def async_stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    async def _action(self, event: Event) -> None:
        """A button of our notification was pressed on a phone."""
        action = str(event.data.get("action", ""))
        if action == f"{ACTION_STOP}_{self.rt.entry_id}":
            await self.rt.async_stop_alarm()
        elif action == f"{ACTION_SNOOZE}_{self.rt.entry_id}":
            await self.rt.async_snooze()

    def payload(self, service: str, snooze_min: int) -> dict[str, Any]:
        """Service data for one notify action."""
        texts = self._texts()
        now = dt_util.now().strftime("%H:%M")
        data: dict[str, Any] = {
            "title": f"{texts['title']} {now} · {self.rt.name}",
            "message": texts["message"],
        }
        if service.startswith(MOBILE_PREFIX):
            data["data"] = {
                "tag": self.tag,
                "actions": [
                    {"action": f"{ACTION_SNOOZE}_{self.rt.entry_id}", "title": texts["snooze"].format(m=snooze_min)},
                    {"action": f"{ACTION_STOP}_{self.rt.entry_id}", "title": texts["stop"]},
                ],
                "url": f"/{PANEL_URL_PATH}",          # iOS: opened by a tap
                "clickAction": f"/{PANEL_URL_PATH}",  # Android
                # iOS: shown through a focus mode
                "push": {"interruption-level": "time-sensitive"},
                # Android: delivered at once, stays until it is answered
                "ttl": 0,
                "priority": "high",
                "channel": f"{NAME} {texts['title']}",
                "importance": "high",
                "sticky": "true",
            }
        return data

    async def _call(self, service: str, data: dict[str, Any]) -> bool:
        if not self.hass.services.has_service(NOTIFY_DOMAIN, service):
            _LOGGER.warning("Notify action notify.%s does not exist (any more); choose another one in the panel",
                            service)
            return False
        try:
            await self.hass.services.async_call(NOTIFY_DOMAIN, service, data, blocking=True)
        except (HomeAssistantError, ValueError) as err:  # one broken phone must not stop the others
            _LOGGER.warning("Could not notify notify.%s: %s", service, err)
            return False
        return True

    async def async_ringing(self, snooze_min: int) -> None:
        """The alarm started."""
        sent = []
        for service in self.rt.state["auto"].get("alarm_notify", []):
            if await self._call(service, self.payload(service, snooze_min)):
                sent.append(service)
        self._sent = sent

    async def async_cleared(self) -> None:
        """The alarm ended: take the notification off the phones."""
        sent, self._sent = self._sent, []
        for service in sent:
            if service.startswith(MOBILE_PREFIX):
                await self._call(service, {"message": "clear_notification", "data": {"tag": self.tag}})
