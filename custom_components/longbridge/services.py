"""Services for Longbridge: trigger, assign and complete chores, approve completions."""

from __future__ import annotations

from collections.abc import Awaitable
import copy
from datetime import date as date_type, time as time_type
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_set_service_schema
from homeassistant.util.yaml import load_yaml_dict
import probatio as vol

from .api import LongbridgeAuthError, LongbridgeConnectionError, LongbridgeError
from .const import (
    ATTR_ASSIGN_TO,
    ATTR_AVAILABLE_AT,
    ATTR_CHORE,
    ATTR_COMPLETION_ID,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DATE,
    ATTR_DUE_BY,
    ATTR_FCFS,
    ATTR_NOTE,
    ATTR_PEOPLE,
    ATTR_PERSON,
    ATTR_SCHEDULE_ID,
    ATTR_TRIGGER,
    DOMAIN,
    SERVICE_APPROVE_ALL,
    SERVICE_APPROVE_COMPLETION,
    SERVICE_ASSIGN_CHORE,
    SERVICE_COMPLETE_CHORE,
    SERVICE_REJECT_COMPLETION,
    SERVICE_TRIGGER_CHORE,
)
from .coordinator import LongbridgeConfigEntry, LongbridgeCoordinator

DATA_SERVICES_YAML = f"{DOMAIN}_services_yaml"
DATA_SERVICE_OPTIONS = f"{DOMAIN}_service_options"


def _hhmm(value: Any) -> str:
    """A time of day as HH:MM (the time selector sends HH:MM:SS)."""
    parsed: time_type = value if isinstance(value, time_type) else cv.time(value)
    return f"{parsed.hour:02d}:{parsed.minute:02d}"


def _iso_date(value: Any) -> str:
    parsed: date_type = value if isinstance(value, date_type) else cv.date(value)
    return parsed.isoformat()


def _id(value: Any) -> str:
    return str(cv.string(value)).strip()


ENTRY = {vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string}
TIMES = {
    vol.Optional(ATTR_DUE_BY): _hhmm,
    vol.Optional(ATTR_AVAILABLE_AT): _hhmm,
}

TRIGGER_CHORE_SCHEMA = vol.Schema(
    {
        **ENTRY,
        vol.Required(ATTR_TRIGGER): _id,
        vol.Optional(ATTR_ASSIGN_TO): _id,
        **TIMES,
    }
)
ASSIGN_CHORE_SCHEMA = vol.Schema(
    {
        **ENTRY,
        vol.Required(ATTR_CHORE): _id,
        vol.Optional(ATTR_ASSIGN_TO): _id,
        vol.Optional(ATTR_PEOPLE): vol.All(cv.ensure_list, [_id]),
        vol.Optional(ATTR_FCFS): cv.boolean,
        vol.Optional(ATTR_DATE): _iso_date,
        **TIMES,
    }
)
COMPLETE_CHORE_SCHEMA = vol.Schema(
    {
        **ENTRY,
        vol.Required(ATTR_SCHEDULE_ID): _id,
        vol.Optional(ATTR_PERSON): _id,
        vol.Optional(ATTR_DATE): _iso_date,
        vol.Optional(ATTR_NOTE): cv.string,
    }
)
COMPLETION_SCHEMA = vol.Schema(
    {
        **ENTRY,
        vol.Required(ATTR_COMPLETION_ID): _id,
        vol.Optional(ATTR_NOTE): cv.string,
    }
)
APPROVE_ALL_SCHEMA = vol.Schema(ENTRY)


def _loaded_entries(hass: HomeAssistant) -> list[LongbridgeConfigEntry]:
    return [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]


def _coordinator(call: ServiceCall) -> LongbridgeCoordinator:
    """The family a call is for: config_entry_id, or the only one there is."""
    hass = call.hass
    if entry_id := call.data.get(ATTR_CONFIG_ENTRY_ID):
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_entry",
                translation_placeholders={"entry_id": entry_id},
            )
        if entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_loaded",
                translation_placeholders={"family": entry.title},
            )
        return entry.runtime_data
    entries = _loaded_entries(hass)
    if not entries:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_family")
    if len(entries) > 1:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="multiple_families")
    return entries[0].runtime_data


async def _call(coordinator: LongbridgeCoordinator, request: Awaitable[Any]) -> Any:
    """Make an API call; errors become Home Assistant errors with the API's message."""
    try:
        result = await request
    except LongbridgeAuthError as err:
        coordinator.config_entry.async_start_reauth(coordinator.hass)
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="auth_failed",
            translation_placeholders={"message": err.message},
        ) from err
    except LongbridgeConnectionError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"message": err.message},
        ) from err
    except LongbridgeError as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="api_error",
            translation_placeholders={"message": err.message, "code": err.code},
        ) from err
    await coordinator.async_request_refresh()
    return result


def _match(items: list[dict[str, Any]], value: str, title_key: str) -> str | None:
    """An item's id from its id or (if just one has it) its title."""
    for item in items:
        if str(item.get("id")) == value:
            return value
    wanted = value.casefold()
    found = [item for item in items if str(item.get(title_key) or "").casefold() == wanted]
    if len(found) == 1:
        return str(found[0]["id"])
    return None


def _resolve(items: list[dict[str, Any]], value: str, title_key: str, key: str) -> str:
    if (found := _match(items, value, title_key)) is not None:
        return found
    if not items or value.isdigit():
        # Nothing to check against (or a plain id): let the API answer.
        return value
    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=f"unknown_{key}",
        translation_placeholders={
            "value": value,
            "options": ", ".join(sorted({str(i.get(title_key)) for i in items if i.get(title_key)})),
        },
    )


def _names(people: list[dict[str, Any]]) -> str:
    names = [str(p.get("name")) for p in people if p.get("name")]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _assignment_response(assignment: dict[str, Any] | None) -> dict[str, Any]:
    """The Assignment, plus flat chore_title and people_names for templates."""
    assignment = dict(assignment or {})
    assignment["chore_title"] = (assignment.get("chore") or {}).get("title")
    assignment["people_names"] = _names(assignment.get("people") or [])
    return assignment


async def _trigger_chore(call: ServiceCall) -> ServiceResponse:
    coordinator = _coordinator(call)
    trigger = _resolve(coordinator.triggers, call.data[ATTR_TRIGGER], "chore_title", "trigger")
    assignment = await _call(
        coordinator,
        coordinator.client.fire_trigger(
            trigger,
            assign_to=call.data.get(ATTR_ASSIGN_TO),
            due_by=call.data.get(ATTR_DUE_BY),
            available_at=call.data.get(ATTR_AVAILABLE_AT),
        ),
    )
    return _assignment_response(assignment)


async def _assign_chore(call: ServiceCall) -> ServiceResponse:
    coordinator = _coordinator(call)
    chore = _resolve(coordinator.chores, call.data[ATTR_CHORE], "title", "chore")
    people = list(call.data.get(ATTR_PEOPLE) or [])
    if assign_to := call.data.get(ATTR_ASSIGN_TO):
        people.insert(0, assign_to)
    if not people:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_people")
    fcfs = call.data.get(ATTR_FCFS)
    single = len(people) == 1
    assignment = await _call(
        coordinator,
        coordinator.client.assign_chore(
            chore,
            person=people[0] if single else None,
            people=None if single else people,
            date=call.data.get(ATTR_DATE),
            fcfs=fcfs,
            due_by=call.data.get(ATTR_DUE_BY),
            available_at=call.data.get(ATTR_AVAILABLE_AT),
        ),
    )
    return _assignment_response(assignment)


async def _complete_chore(call: ServiceCall) -> ServiceResponse:
    coordinator = _coordinator(call)
    return (
        await _call(
            coordinator,
            coordinator.client.complete_schedule(
                call.data[ATTR_SCHEDULE_ID],
                person=call.data.get(ATTR_PERSON),
                date=call.data.get(ATTR_DATE),
                note=call.data.get(ATTR_NOTE),
            ),
        )
        or {}
    )


async def _approve_completion(call: ServiceCall) -> ServiceResponse:
    coordinator = _coordinator(call)
    return (
        await _call(coordinator, coordinator.client.approve(call.data[ATTR_COMPLETION_ID], call.data.get(ATTR_NOTE)))
        or {}
    )


async def _reject_completion(call: ServiceCall) -> ServiceResponse:
    coordinator = _coordinator(call)
    return (
        await _call(coordinator, coordinator.client.reject(call.data[ATTR_COMPLETION_ID], call.data.get(ATTR_NOTE)))
        or {}
    )


async def _approve_all(call: ServiceCall) -> ServiceResponse:
    coordinator = _coordinator(call)
    result = await _call(coordinator, coordinator.client.approve_all()) or {}
    return {"approved": result.get("approved") or [], "skipped": result.get("skipped") or []}


SERVICES = {
    SERVICE_TRIGGER_CHORE: (_trigger_chore, TRIGGER_CHORE_SCHEMA),
    SERVICE_ASSIGN_CHORE: (_assign_chore, ASSIGN_CHORE_SCHEMA),
    SERVICE_COMPLETE_CHORE: (_complete_chore, COMPLETE_CHORE_SCHEMA),
    SERVICE_APPROVE_COMPLETION: (_approve_completion, COMPLETION_SCHEMA),
    SERVICE_REJECT_COMPLETION: (_reject_completion, COMPLETION_SCHEMA),
    SERVICE_APPROVE_ALL: (_approve_all, APPROVE_ALL_SCHEMA),
}


async def async_setup_services(hass: HomeAssistant) -> None:
    """Register the services; they return data (response_variable) when asked."""
    for name, (handler, schema) in SERVICES.items():
        hass.services.async_register(DOMAIN, name, handler, schema=schema, supports_response=SupportsResponse.OPTIONAL)
    path = Path(__file__).parent / "services.yaml"
    hass.data[DATA_SERVICES_YAML] = await hass.async_add_executor_job(load_yaml_dict, str(path))


@callback
def async_update_service_options(hass: HomeAssistant) -> None:
    """Fill the trigger, chore and people dropdowns from every loaded family."""
    described = hass.data.get(DATA_SERVICES_YAML)
    if not described:
        return
    coordinators: list[LongbridgeCoordinator] = [
        e.runtime_data
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.state in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_IN_PROGRESS) and getattr(e, "runtime_data", None)
    ]
    many = len(coordinators) > 1

    def label(coordinator: LongbridgeCoordinator, text: str) -> str:
        return f"{text} ({coordinator.family_name})" if many else text

    triggers: list[dict[str, str]] = []
    chores: list[dict[str, str]] = []
    people: dict[str, dict[str, str]] = {}
    for coordinator in coordinators:
        by_id = {p.get("id"): p.get("name") for p in coordinator.people}
        titles: dict[str, int] = {}
        for trigger in coordinator.triggers:
            titles[str(trigger.get("chore_title"))] = titles.get(str(trigger.get("chore_title")), 0) + 1
        for trigger in coordinator.triggers:
            text = str(trigger.get("chore_title") or f"Trigger {trigger.get('id')}")
            if titles.get(text, 0) > 1:
                who = by_id.get(trigger.get("person_id")) or ("whoever is first" if trigger.get("fcfs") else None)
                text = f"{text} ({who})" if who else f"{text} (#{trigger.get('id')})"
            triggers.append({"label": label(coordinator, text), "value": str(trigger.get("id"))})
        for chore in coordinator.chores:
            chores.append({"label": label(coordinator, str(chore.get("title"))), "value": str(chore.get("id"))})
        for person in coordinator.people:
            if person.get("name"):
                people.setdefault(str(person["name"]), {"label": str(person["name"]), "value": str(person["name"])})

    def select(options: list[dict[str, str]], multiple: bool = False) -> dict[str, Any]:
        return {"select": {"options": options, "custom_value": True, "mode": "dropdown", "multiple": multiple}}

    fills: dict[str, dict[str, dict[str, Any]]] = {
        SERVICE_TRIGGER_CHORE: {ATTR_TRIGGER: select(triggers), ATTR_ASSIGN_TO: select(list(people.values()))},
        SERVICE_ASSIGN_CHORE: {
            ATTR_CHORE: select(chores),
            ATTR_ASSIGN_TO: select(list(people.values())),
            ATTR_PEOPLE: select(list(people.values()), multiple=True),
        },
        SERVICE_COMPLETE_CHORE: {ATTR_PERSON: select(list(people.values()))},
    }
    # Called after every summary poll: only touch the descriptions when the lists changed.
    if hass.data.get(DATA_SERVICE_OPTIONS) == fills:
        return
    hass.data[DATA_SERVICE_OPTIONS] = fills
    for service, fields in fills.items():
        description = copy.deepcopy(described.get(service) or {})
        for field, selector in fields.items():
            if field in description.get("fields", {}):
                description["fields"][field]["selector"] = selector
        async_set_service_schema(hass, DOMAIN, service, description)
