# Longbridge Learning for Home Assistant

Brings your family's [Longbridge Learning](https://longbridgelearning.com) day into Home Assistant: chores done and left, school done, tokens, approvals waiting, and events the moment they happen. Services let automations put chores on the chart (the dryer finished, the litter box needs scooping), complete and approve them, and read out what was posted on your speakers.

Full documentation: <https://longbridgelearning.com/developers/home-assistant>

## Install

### From the Home Assistant marketplace

1. In Home Assistant, open **Settings → Marketplace** (HACS) and search for **Longbridge Learning**.
2. Download it and restart Home Assistant.

Until it is listed in the default marketplace, add it as a custom repository first: in the marketplace, open the menu (⋮) → **Custom repositories**, add `https://github.com/longbridgelearning/home-assistant-longbridge` with type **Integration**, then search for it as above.

### By hand

Copy `custom_components/longbridge` into your Home Assistant `config/custom_components/` folder and restart.

## Set up

1. In Longbridge, open **Settings → API keys** and make a key. It starts with `lbk.` and belongs to one family. A **read** key is enough for the sensors and events; the services (trigger, assign, complete, approve) need a key that can write.
2. In Home Assistant, go to **Settings → Devices & services → Add integration → Longbridge Learning** and paste the key. Leave the API address as it is (`https://api.longbridgelearning.com`) unless you use Longbridge's staging site.

One entry is one family. If the key is revoked, Home Assistant asks for a new one (**Re-authenticate**) and keeps all your entities.

The integration polls `GET /v1/summary` every 60 seconds and new events (`GET /v1/events`) every 30 seconds. When an event arrives the summary refreshes straight away.

## Entities

Each child is a device (named after them), linked to a device for the family.

| Entity | Example | What it shows |
| --- | --- | --- |
| Sensor **Chores done** | `sensor.ada_chores_done` | Chores approved (or excused) today. Attributes `due`, `pending` (ticked, waiting for a parent), `left`. |
| Sensor **Chores left** | `sensor.ada_chores_left` | `due − done − pending`. |
| Binary sensor **All chores done** | `binary_sensor.ada_all_chores_done` | On when nothing is left (chores waiting for approval count as done). |
| Binary sensor **School done today** | `binary_sensor.ada_school_done_today` | Today's Lessons goal is met. Attributes `minutes`, `goal_minutes`. Only for children with Lessons. |
| Sensor **Tokens** | `sensor.ada_tokens` | The child's token balance. Only when the Jar is shown for them. |
| Event **Events** | `event.ada_events` | Event types `school_done`, `chore_completed`, `chore_approved`, `chore_triggered`, `all_chores_done`. |
| Sensor **Pending approvals** (family) | `sensor.the_hollands_pending_approvals` | Completions waiting for a parent. |

## Services

Every service answers with data when you give it a `response_variable`. With more than one family set up, add `config_entry_id` (pick the family in the UI). People can be given by name (matched without regard to case) or by id (`p_…`). Times are `HH:MM`, dates `YYYY-MM-DD`. If Longbridge refuses a call (a chore already on today's chart, a trigger cooling down, an unknown name) the action fails with Longbridge's own message.

### `longbridge.trigger_chore`

Fires a chore trigger (made in Longbridge under Chores → Triggers): puts its chore on today's chart.

| Field | |
| --- | --- |
| `trigger` | The trigger, by id or by its chore's title (the UI offers a dropdown of triggers by chore title). |
| `assign_to` | Optional: a person's name or id. Overrides the trigger's person, and turns a whoever-is-first trigger into one for that person. |
| `due_by`, `available_at` | Optional: override the trigger's times. |

The response is the **Assignment**:

```yaml
chore: { id: 12, title: Put away clean clothes, icon: 👕, points: 4 }
chore_title: Put away clean clothes
date: "2026-12-07"
fcfs: true
people: [ { id: p_…, name: Ada }, { id: p_…, name: Theo } ]
people_names: Ada and Theo
schedule_ids: [88, 89]
due_by: null
available_at: null
announcement: Put away clean clothes is on the chore chart for Ada and Theo. First one to claim it gets it.
```

`announcement` is written to be read out by a speaker.

### `longbridge.assign_chore`

Puts any chore on someone's chart: `chore` (id or title), `assign_to` (one person) or `people` (several), `fcfs` (with two or more people: whoever claims it first), `date` (default today), `due_by`, `available_at`. Answers an Assignment like `trigger_chore`.

### `longbridge.complete_chore`

Marks a scheduled chore done: `schedule_id` (from an Assignment's `schedule_ids`), `person` (only for whoever-is-first chores: who did it), `date`, `note`. Answers `{completion_id, status: approved|pending, person_id, date}`.

### `longbridge.approve_completion`, `longbridge.reject_completion`

`completion_id`, optional `note`.

### `longbridge.approve_all`

Approves every completion waiting for a parent, except ones with a photo to look at. Answers `{approved: [ids], skipped: [ids]}`.

## Events

Every Longbridge event fires `longbridge_event` on the Home Assistant event bus:

```yaml
event_type: longbridge_event
data:
  type: lessons.goal.met
  person_id: p_…
  person_name: Ada
  data: { … }            # the event's own data
  occurred_at: "2026-12-07T15:01:00Z"
  config_entry_id: …
```

Some also fire a friendlier event with the same data:

| Bus event | Longbridge event |
| --- | --- |
| `longbridge_school_done` | `lessons.goal.met`: a child met a daily goal, once per subject (`data.subject`, `data.goal_kind` is `daily` or `reading`) |
| `longbridge_chore_completed` | `chores.completion.done` |
| `longbridge_chore_approved` | `chores.completion.approved` |
| `longbridge_chore_triggered` | `chores.trigger.fired` (`data.chore_title`, `data.person_ids`) |
| `longbridge_all_chores_done` | a child's last chore of the day is ticked off |

Events from before Home Assistant started are never replayed: polling starts from the newest event at start-up.

## Examples

### The dryer: one "Put away clean clothes" per load

Whoever is first gets it, a load can be posted more than once a day, and it's announced on the speakers. During the day (7:00–19:00) it posts straight away; at night the loads are counted and posted at 7 AM, one per load.

Make a counter helper `counter.clean_laundry_waiting` first (Settings → Devices & services → Helpers → Counter). In Longbridge, the trigger for "Put away clean clothes" is whoever-is-first with **Allow repeats** on.

```yaml
- alias: Dryer done → put away clean clothes
  mode: queued
  triggers:
    - trigger: state
      entity_id: binary_sensor.dryer_running
      from: "on"
      to: "off"
      for: "00:02:00"
  actions:
    - if:
        - condition: time
          after: "07:00:00"
          before: "19:00:00"
      then:
        - action: longbridge.trigger_chore
          data:
            trigger: Put away clean clothes
          response_variable: posted
        - action: tts.speak
          target:
            entity_id: tts.home_assistant_cloud
          data:
            media_player_entity_id:
              - media_player.kitchen_speaker
              - media_player.living_room_speaker
            message: "{{ posted.announcement }}"
      else:
        - action: counter.increment
          target:
            entity_id: counter.clean_laundry_waiting

- alias: 7 AM → post the night's laundry
  triggers:
    - trigger: time
      at: "07:00:00"
  conditions:
    - condition: numeric_state
      entity_id: counter.clean_laundry_waiting
      above: 0
  actions:
    - repeat:
        count: "{{ states('counter.clean_laundry_waiting') | int }}"
        sequence:
          - action: longbridge.trigger_chore
            data:
              trigger: Put away clean clothes
            response_variable: posted
    - action: tts.speak
      target:
        entity_id: tts.home_assistant_cloud
      data:
        media_player_entity_id:
          - media_player.kitchen_speaker
          - media_player.living_room_speaker
        message: >-
          {{ posted.announcement }}
          {% if states('counter.clean_laundry_waiting') | int > 1 %}
          That's {{ states('counter.clean_laundry_waiting') }} loads.
          {% endif %}
    - action: counter.reset
      target:
        entity_id: counter.clean_laundry_waiting
```

### The litter box, for one child

```yaml
- alias: Litter box → Ada
  triggers:
    - trigger: state
      entity_id: sensor.litter_robot_status
      to: full
  actions:
    - action: longbridge.trigger_chore
      data:
        trigger: Scoop the litter box
        assign_to: Ada
        due_by: "18:00"
      response_variable: posted
    - action: notify.mobile_app_adas_phone
      data:
        message: "{{ posted.announcement }}"
```

### School done → announce it

```yaml
- alias: School done → announce
  triggers:
    - trigger: event
      event_type: longbridge_school_done
  actions:
    - action: tts.speak
      target:
        entity_id: tts.home_assistant_cloud
      data:
        media_player_entity_id: media_player.kitchen_speaker
        message: "{{ trigger.event.data.person_name }} finished school for today!"
```

The same with the child's event entity, for one child:

```yaml
triggers:
  - trigger: state
    entity_id: event.ada_events
    attribute: event_type
    to: school_done
```

(An event entity's state is the time of the last event, so for repeats of the same type trigger on `entity_id: event.ada_events` with a condition `{{ trigger.to_state.attributes.event_type == 'school_done' }}`.)

## Troubleshooting

- **Re-authenticate**: the key was revoked or deleted. Make a new one in Longbridge and enter it.
- **"Longbridge said: …"**: Longbridge refused the call; the message says why (for example the chore is already on today's chart and the trigger doesn't allow repeats, or it is cooling down).
- Diagnostics (Settings → Devices & services → Longbridge Learning → ⋮ → Download diagnostics) leave out the API key and people's names.

## Development

```sh
python3.14 -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest
```

Issues and pull requests are welcome here.

`tests/openapi.json` is a copy of Longbridge's API v1 spec, and `tests/test_contract.py` checks the client's calls and the test fixtures against it. Longbridge's own CI runs that test against the spec it is about to ship, with `LONGBRIDGE_OPENAPI` pointing at it, so an API change that would break this integration fails there first. When the API grows, copy the new spec into `tests/openapi.json`.

## License

MIT
