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
5. Configure covers in YAML (this integration has no config flow — see below).

## Configuration

```yaml
cover:
  - platform: pulse_cover
    covers:
      living_room_blind:
        name: "Living room blind"
        open_switch_entity_id: switch.blind_lr_up
        close_switch_entity_id: switch.blind_lr_down
        travel_time_up: 24          # seconds, full travel (up can differ from down)
        travel_time_down: 22
        pulse_time_move: 500        # ms, duration of the start-of-movement pulse
        pulse_time_stop: 500        # ms, duration of the stop pulse
        stop_method: pulse_both     # see below
        failsafe_margin: 3          # seconds, added on top of a full open/close
```

| Key | Default | Meaning |
|---|---|---|
| `open_switch_entity_id` / `close_switch_entity_id` | — (required) | The two relay `switch.*` entities. |
| `travel_time_up` / `travel_time_down` | — (required) | Full-travel time in each direction, seconds. |
| `pulse_time_move` | `500` | Milliseconds the relay closes for to trigger movement. |
| `pulse_time_stop` | `500` | Milliseconds the relay(s) close for on stop. |
| `stop_method` | `pulse_both` | How the motor is told to stop — see below. |
| `failsafe_margin` | `3` | Seconds added on top of the configured travel time on a full `open_cover`/`close_cover`, so the motor reliably reaches its physical end stop even if the timing estimate has drifted. Not applied to a partial `set_cover_position` (that would overshoot the target). |

`stop_method` values, matching the reference Control4 driver's "Stop Method" property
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

`tests/test_cover.py` runs the entity logic against the real `homeassistant` package
(only `hass.services`/`async_create_task` are mocked) — not a hand-rolled stub. See the
file header for how to run it.

## License

Apache License 2.0 — see [`LICENSE`](LICENSE).
