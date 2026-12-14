"""Polling for Longbridge: the summary every minute, new events every 30 seconds."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import LongbridgeAuthError, LongbridgeClient, LongbridgeError
from .const import (
    DIRECTORY_INTERVAL,
    DOMAIN,
    EVENT_ALL_CHORES_DONE,
    EVENT_LONGBRIDGE,
    EVENTS_INTERVAL,
    FRIENDLY_EVENTS,
    SIGNAL_CHILD_EVENT,
    SUMMARY_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

type LongbridgeConfigEntry = ConfigEntry[LongbridgeCoordinator]


@dataclass
class LongbridgeData:
    """What the entities read: the latest summary, by child."""

    summary: dict[str, Any]
    children: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_summary(cls, summary: dict[str, Any]) -> LongbridgeData:
        """Index the summary's children by person id."""
        children = {c["person_id"]: c for c in summary.get("children") or [] if c.get("person_id")}
        return cls(summary=summary, children=children)


def all_chores_done(child: dict[str, Any]) -> bool:
    """Nothing left to do today (chores waiting for a parent count as done)."""
    chores = child.get("chores") or {}
    return (chores.get("left") or 0) <= 0


class LongbridgeCoordinator(DataUpdateCoordinator[LongbridgeData]):
    """Polls GET /v1/summary, and GET /v1/events for new events."""

    config_entry: LongbridgeConfigEntry

    def __init__(self, hass: HomeAssistant, entry: LongbridgeConfigEntry, client: LongbridgeClient) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SUMMARY_INTERVAL,
        )
        self.client = client
        self.family: dict[str, Any] = {}
        self.people: list[dict[str, Any]] = []
        self.triggers: list[dict[str, Any]] = []
        self.chores: list[dict[str, Any]] = []
        self._directory_at: datetime | None = None
        self.cursor: int | None = None
        self._all_done: dict[str, bool] = {}
        self._polling_events = False
        self._reauth_asked = False
        self.family_device_id: str | None = None

    @property
    def family_id(self) -> str:
        """The family's id (the config entry's unique id)."""
        return str(self.family.get("id") or self.config_entry.unique_id)

    @property
    def family_name(self) -> str:
        """The family's name."""
        return str(self.family.get("name") or self.config_entry.title)

    def person_name(self, person_id: str | None) -> str | None:
        """A person's name from the family's people."""
        if not person_id:
            return None
        for person in self.people:
            if person.get("id") == person_id:
                return person.get("name")
        child = self.data.children.get(person_id) if self.data else None
        return child.get("name") if child else None

    async def async_refresh_directory(self) -> None:
        """Fetch the family, its triggers and its chores (for names and dropdowns)."""
        family = await self.client.get_family()
        self.family = family.get("family") or {}
        self.people = family.get("people") or []
        try:
            self.triggers = await self.client.get_triggers()
            self.chores = await self.client.get_chores()
        except LongbridgeAuthError:
            raise
        except LongbridgeError as err:
            # The dropdowns are a nicety; the summary still works without them.
            _LOGGER.debug("Could not fetch triggers or chores: %s", err)
        self._directory_at = dt_util.utcnow()

    async def _async_update_data(self) -> LongbridgeData:
        try:
            if self._directory_at is None or dt_util.utcnow() - self._directory_at >= DIRECTORY_INTERVAL:
                await self.async_refresh_directory()
            summary = await self.client.get_summary()
        except LongbridgeAuthError as err:
            self._reauth_asked = True  # Home Assistant asks for the new key; the event poll stops trying the old one.
            raise ConfigEntryAuthFailed(err.message) from err
        except LongbridgeError as err:
            raise UpdateFailed(err.message) from err

        data = LongbridgeData.from_summary(summary)
        if self.cursor is None and (cursor := summary.get("cursor")) is not None:
            # Start from now: events from before start-up are never replayed.
            # The summary's cursor is null when the event log didn't answer;
            # starting from 0 then would replay the family's whole history,
            # so events wait (async_poll_events skips) until a summary has one.
            self.cursor = int(cursor)
        self._check_all_done(data)
        return data

    @callback
    def _check_all_done(self, data: LongbridgeData) -> None:
        """Fire all_chores_done when a child's last chore of the day is ticked off."""
        for person_id, child in data.children.items():
            done = all_chores_done(child) and (child.get("chores") or {}).get("due", 0) > 0
            was = self._all_done.get(person_id)
            self._all_done[person_id] = done
            if was is False and done:
                payload = {
                    "type": "all_chores_done",
                    "person_id": person_id,
                    "person_name": child.get("name"),
                    "data": {"chores": child.get("chores")},
                    "occurred_at": dt_util.utcnow().isoformat(),
                    "config_entry_id": self.config_entry.entry_id,
                }
                self.hass.bus.async_fire(EVENT_ALL_CHORES_DONE, payload)
                async_dispatcher_send(
                    self.hass,
                    SIGNAL_CHILD_EVENT.format(self.config_entry.entry_id),
                    person_id,
                    "all_chores_done",
                    payload,
                )

    @callback
    def async_start_event_polling(self) -> None:
        """Poll GET /v1/events every 30 seconds until the entry unloads."""
        self.config_entry.async_on_unload(
            async_track_time_interval(
                self.hass,
                self._async_poll_events,
                EVENTS_INTERVAL,
                name="Longbridge events",
                cancel_on_shutdown=True,
            )
        )

    async def _async_poll_events(self, _now: datetime | None = None) -> None:
        # Once the key is refused, no more tries with it until a new one reloads the entry.
        if self._polling_events or self.cursor is None or self._reauth_asked:
            return
        self._polling_events = True
        try:
            await self.async_poll_events()
        finally:
            self._polling_events = False

    async def async_poll_events(self) -> int:
        """Fetch events after the cursor and fire them on the bus. Returns how many."""
        try:
            page = await self.client.get_events(after=self.cursor)
        except LongbridgeAuthError:
            if not self._reauth_asked:
                self._reauth_asked = True
                self.config_entry.async_start_reauth(self.hass)
            return 0
        except LongbridgeError as err:
            _LOGGER.debug("Could not fetch Longbridge events: %s", err)
            return 0

        events = page.get("events") or []
        for event in events:
            self._fire(event)
            seq = event.get("seq")
            if seq is not None and (self.cursor is None or int(seq) > self.cursor):
                self.cursor = int(seq)
        cursor = page.get("cursor")
        if cursor is not None and (self.cursor is None or int(cursor) > self.cursor):
            self.cursor = int(cursor)
        if events:
            await self.async_request_refresh()
        return len(events)

    @callback
    def _fire(self, event: dict[str, Any]) -> None:
        etype = event.get("type") or ""
        person_id = event.get("person_id")
        data = event.get("data") or {}
        payload = {
            "type": etype,
            "person_id": person_id,
            "person_name": event.get("person_name") or self.person_name(person_id),
            "data": data,
            "occurred_at": event.get("occurred_at"),
            "config_entry_id": self.config_entry.entry_id,
        }
        self.hass.bus.async_fire(EVENT_LONGBRIDGE, payload)
        friendly = FRIENDLY_EVENTS.get(etype)
        if not friendly:
            return
        bus_event, entity_type = friendly
        self.hass.bus.async_fire(bus_event, payload)
        # A fired trigger names its people in data.person_ids.
        people = [person_id] if person_id else list(data.get("person_ids") or [])
        for pid in people:
            async_dispatcher_send(
                self.hass,
                SIGNAL_CHILD_EVENT.format(self.config_entry.entry_id),
                pid,
                entity_type,
                payload,
            )
