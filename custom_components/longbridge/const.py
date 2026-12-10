"""Constants for the Longbridge integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "longbridge"

CONF_BASE_URL: Final = "base_url"
DEFAULT_BASE_URL: Final = "https://api.longbridgelearning.com"
API_KEY_PREFIX: Final = "lbk."

SUMMARY_INTERVAL: Final = timedelta(seconds=60)
EVENTS_INTERVAL: Final = timedelta(seconds=30)
# The family's people, triggers and chores (for the services' dropdowns).
DIRECTORY_INTERVAL: Final = timedelta(minutes=15)

# Home Assistant bus events.
EVENT_LONGBRIDGE: Final = "longbridge_event"
EVENT_SCHOOL_DONE: Final = "longbridge_school_done"
EVENT_CHORE_COMPLETED: Final = "longbridge_chore_completed"
EVENT_CHORE_APPROVED: Final = "longbridge_chore_approved"
EVENT_CHORE_TRIGGERED: Final = "longbridge_chore_triggered"
EVENT_ALL_CHORES_DONE: Final = "longbridge_all_chores_done"

# Longbridge event type -> (bus event, event entity type).
# Lessons announces lessons.goal.met once per subject goal met (data.subject,
# data.goal_kind "daily" or "reading"). lessons.daily_goal.met is the name
# 1.0.0 listened for, which Lessons never sent; it stays mapped so an
# automation written against it keeps working.
FRIENDLY_EVENTS: Final[dict[str, tuple[str, str]]] = {
    "lessons.goal.met": (EVENT_SCHOOL_DONE, "school_done"),
    "lessons.daily_goal.met": (EVENT_SCHOOL_DONE, "school_done"),
    "chores.completion.done": (EVENT_CHORE_COMPLETED, "chore_completed"),
    "chores.completion.approved": (EVENT_CHORE_APPROVED, "chore_approved"),
    "chores.trigger.fired": (EVENT_CHORE_TRIGGERED, "chore_triggered"),
}
CHILD_EVENT_TYPES: Final = [
    "school_done",
    "chore_completed",
    "chore_approved",
    "chore_triggered",
    "all_chores_done",
]

SIGNAL_CHILD_EVENT: Final = "longbridge_child_event_{}"

# Services.
SERVICE_TRIGGER_CHORE: Final = "trigger_chore"
SERVICE_ASSIGN_CHORE: Final = "assign_chore"
SERVICE_COMPLETE_CHORE: Final = "complete_chore"
SERVICE_APPROVE_COMPLETION: Final = "approve_completion"
SERVICE_REJECT_COMPLETION: Final = "reject_completion"
SERVICE_APPROVE_ALL: Final = "approve_all"

ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_TRIGGER: Final = "trigger"
ATTR_CHORE: Final = "chore"
ATTR_ASSIGN_TO: Final = "assign_to"
ATTR_PEOPLE: Final = "people"
ATTR_PERSON: Final = "person"
ATTR_FCFS: Final = "fcfs"
ATTR_DATE: Final = "date"
ATTR_DUE_BY: Final = "due_by"
ATTR_AVAILABLE_AT: Final = "available_at"
ATTR_SCHEDULE_ID: Final = "schedule_id"
ATTR_COMPLETION_ID: Final = "completion_id"
ATTR_NOTE: Final = "note"
