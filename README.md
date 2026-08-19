# Pulse Relay Cover

A [HACS](https://hacs.xyz/) custom integration for Home Assistant: a `cover` platform for
shade/blind motors driven by a pair of **momentary dry-contact relays**, with no real
position feedback from the device.

## Why this exists

Some shade motors aren't controlled by a real shutter actuator (the kind that holds a line
until the end of travel). Instead, the motor's own control unit starts moving on the
leading edge of a short relay closure, and only stops on whichever closure — one relay,
both together, or the opposite one — its "stop" input is wired for. This is common wiring
for motors originally meant to be triggered from a wall switch, retrofitted behind a
KNX (or any other) relay output.

That physics doesn't fit the standard KNX shutter object (DPT 1.008/1.010, hold-until-done),
and it doesn't fit `cover_time_based`-style integrations either (those hold a switch on for
the whole calculated travel time). It needs an integration that:

- starts movement with a short pulse and lets the motor run on its own,
- tracks position as a time-based estimate (never a measurement),
- stops with a *specific* pulse pattern — the six options below are meant to cover the
  handful of ways these drives are actually wired,
- and, critically, **never disables the open/close buttons** just because its own position
  estimate says "already there" — the cover can always be moved by hand, and the UI has to
  stay usable regardless of what the estimate believes.

This grew out of porting a Control4 vendor driver's blind logic
(`blinds_generic_2_relay`) to run natively against Home Assistant, for a project where the
whole point was cutting out an unnecessarily long KNX-relay → Control4 → Home Assistant
chain for objects Home Assistant can talk to directly.

## Installation (HACS)

1. HACS → the three-dot menu → **Custom repositories**.
2. Add this repository URL, category **Integration**.
3. Install **Pulse Relay Cover**, restart Home Assistant.
4. Expose your two relay outputs as ordinary `switch.*` entities (however you already do
   that — KNX, Zigbee, whatever the relays are on).
5. Settings → Devices & services → **Helpers** tab → **+ Create Helper** → search
   **Pulse Relay Cover**, fill in the form. (This is a "helper" for Home Assistant's
   purposes — a config-flow entity with no external device/hub, the same category as
   the built-in Threshold/Min-Max helpers — so it lives under Helpers rather than the
   plain "Add Integration" list; typing its name into that dialog's search box finds it
   there too.) Each cover is its own config entry — repeat for each additional blind.

## Configuration

Configured entirely through the UI, one entry per cover (no YAML). The initial form asks
for everything below in one screen; all of it can be changed later from the entry's
**Configure** button without deleting and re-adding the cover (editing settings reloads
the entry, which is safe — position survives the reload).

| Field | Default | Meaning |
|---|---|---|
| Name | — (required) | The cover's name in Home Assistant. |
| Open (up) relay / Close (down) relay | — (required) | The two relay `switch.*` entities. |
| Full travel time, opening / closing | — (required) | Full-travel time in each direction, seconds — these are often different. |
| Start pulse duration | 500 ms | How long the relay closes for to trigger movement. |
| Stop pulse duration | 500 ms | How long the stop relay(s) close for. |
| Stop method | Pulse both relays together | How the motor is told to stop — see below. |
| Failsafe margin | 3 s | Added on top of the configured travel time on a full open/close, so the motor reliably reaches its physical end stop even if the timing estimate has drifted. Not applied to a partial move to a specific position (that would overshoot the target). |
| Virtual position address | — (optional) | See [Syncing position with another controller](#syncing-position-with-another-controller). |

Stop method options, matching the reference Control4 driver's "Stop Method" property
one-to-one, so covers already tuned for a given motor's wiring carry over without
re-deriving them:

- `pulse_both` — pulse both relays together (the common case).
- `pulse_last` — pulse the relay for whichever direction the cover was just moving.
- `pulse_opposite` — pulse the relay for the *opposite* direction.
- `pulse_up` / `pulse_down` — always pulse a specific relay.
- `none` — send nothing; for motors that stop on their own end-limit switch.

A full `open_cover`/`close_cover` always runs the complete configured travel time (plus
`failsafe_margin`), regardless of what the tracked position currently says — this is a
deliberate self-correction: every full run re-anchors the estimate at 0 or 100 and clears
any drift, rather than trusting a possibly-stale number. Only `set_cover_position` computes
a partial, proportional pulse from the last known/assumed position.

There is no separate "pause between stop and the next start" parameter on direction
reversal — the reference driver only exposes two timings (`Pulse Time`, `Pulse Stop Time`),
and this integration doesn't invent a third. Reversing direction still sequences correctly
because the stop pulse for the interrupted move is fully awaited before the new move's
start pulse is sent.

## Manual position calibration

`pulse_cover.calibrate_position` (service, target: a cover entity, field: `position`
0–100) sets the tracked estimate without moving anything — useful when the real position
is known by eye (e.g. the cover was moved by hand) and the running estimate has drifted.

## Syncing position with another controller

If the same relays are *also* driven independently by another controller on the same KNX
bus — the motivating case is [`knx_pulse_blind`](https://github.com/deliriumxp/mega-manager/tree/master/c4-drivers/knx-forks/knx_pulse_blind),
a Control4 driver with the identical pulse/stop-method/failsafe design, so a household can
run this class of blind from either Control4 or Home Assistant — set **Virtual position
address** to a spare KNX group address (DPT 5.001 "percent") on both sides. This requires
the core `knx` integration to already be set up (its `knx.send`/`knx.event_register`
services are used; if it isn't, sync is skipped and a warning is logged, the cover still
works normally otherwise):

- On every settled move (natural completion, an interruption, or manual calibration) this
  cover publishes its position to that address.
- It also listens passively for position reports arriving on that same address from
  whoever else is on the bus, and adopts them — **without pulsing any relay** — as long as
  it isn't mid-move itself (a report arriving while we're already moving is ignored: the
  move's own result publishes right after anyway, and applying a stray report mid-flight
  would corrupt the position it's currently interpolating from).

This does not add any coordination for *who is allowed to move the blind* — if both sides
issue a move at close to the same time they'll both pulse the same relays independently, as
they would with no sync configured at all. It only keeps the two displayed positions from
drifting apart once whichever side actually moved the blind is done.

## Why `assumed_state`

Real position is never confirmed by the device. Home Assistant's frontend decides whether
the open/close buttons are enabled via `assumed_state` *before* it even looks at
`current_position` (`home-assistant/frontend`, `src/data/cover.ts`: `canOpen`/`canClose`
check `assumed_state` first) — overriding `is_closed` alone isn't enough, since the
frontend reads the `current_position` attribute ahead of `state` whenever position is
supported at all. This integration sets `assumed_state = True` so the buttons never grey
out just because the estimate claims the cover is already at an endpoint. Position is still
reported normally (slider, automations) — `assumed_state` only affects button availability,
not what's displayed.

## Testing

Three test files, all against the real thing rather than hand-rolled stubs:

- `tests/test_cover.py` — entity logic (pulses, timing, stop methods, `assumed_state`)
  against the real `homeassistant` package; only `hass.services`/`async_create_task` are
  mocked. Lightweight (`pip install homeassistant` into a throwaway venv).
- `tests/test_config_flow.py` — the actual config + options flow against a real running
  `hass` test instance (`pytest-homeassistant-custom-component`), confirming the entry is
  created with the right options, the cover entity comes up with `assumed_state` set,
  editing settings via Configure reloads the entry with the new values in effect, and —
  the hard-won one — that `manifest.json`'s `integration_type` actually makes the
  integration show up in the Add Integration/Helpers picker at all (`loader.
  async_get_integration_descriptions`), not just that its config flow works in isolation.
- `tests/test_virtual_position.py` — the position-sync feature against a real running
  `hass`, with fake `knx.send`/`knx.event_register` services standing in for the real KNX
  integration: registers/unregisters the event on setup/removal, publishes after a settled
  move, adopts an externally-reported position while idle, and ignores both an unrelated
  address and a report arriving mid-move.
- `tests/test_translations.py` — every `translations/*.json` file has exactly the same key
  structure as `strings.json` (the English source); a drift here doesn't fail loudly in HA,
  a missing key just silently shows the raw key name instead of falling back cleanly. Pure
  stdlib, no `homeassistant` package needed — `python3 tests/test_translations.py`.

Run all four together: `pip install pytest pytest-homeassistant-custom-component && pytest
tests/` (needs `asyncio_mode = auto`, already set in this repo's `pytest.ini`). See each
file's header for details.

## Localization

English and Russian (`translations/en.json`, `translations/ru.json`) — Home Assistant picks
whichever matches the user's own language setting automatically, per user, no configuration
needed here.

## License

Apache License 2.0 — see [`LICENSE`](LICENSE).
