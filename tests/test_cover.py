"""Checks `cover.py` against the real `homeassistant` package (not a stub): genuine
`CoverEntity`/`CoverEntityFeature`/`entity_platform`, only `hass` is mocked
(`services.async_call` records calls, `async_create_task` just schedules the coroutine).
The entity is built from a minimal fake `ConfigEntry` (see `FakeConfigEntry` below) rather
than exercising the real config/options flow — `test_config_flow.py` covers that.
Timings in these tests are compressed to a fraction of a second — real-time `asyncio.sleep`,
not a virtual clock.

Run:  pip install homeassistant  (a heavy dependency, kept out of this repo's own
      requirements — install it into a throwaway venv just to run these)
      python3 tests/test_cover.py
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.pulse_cover.cover import PulseRelayCover  # noqa: E402
from custom_components.pulse_cover.const import (  # noqa: E402
    CONF_CLOSE_SWITCH,
    CONF_FAILSAFE_MARGIN,
    CONF_OPEN_SWITCH,
    CONF_PULSE_TIME_MOVE,
    CONF_PULSE_TIME_STOP,
    CONF_STOP_METHOD,
    CONF_TRAVEL_TIME_DOWN,
    CONF_TRAVEL_TIME_UP,
    STOP_METHOD_BOTH,
    STOP_METHOD_OPPOSITE,
)

calls: list[tuple[float, str, str]] = []


class FakeServices:
    async def async_call(self, domain, service, data, blocking=True):
        calls.append((time.monotonic(), service, data["entity_id"]))


class FakeHass:
    def __init__(self):
        self.services = FakeServices()

    def async_create_task(self, coro, name=None, eager_start=True):
        return asyncio.ensure_future(coro)


class FakeConfigEntry:
    """Just enough of `ConfigEntry` for `PulseRelayCover.__init__` — it only reads
    `.entry_id`, `.title`, `.options`, so a real ConfigEntry (which needs a lot of
    unrelated setup) would be overkill here."""

    def __init__(self, options: dict, title: str = "Test Cover", entry_id: str = "test"):
        self.entry_id = entry_id
        self.title = title
        self.options = options


def make_cover(**overrides) -> PulseRelayCover:
    options = {
        CONF_OPEN_SWITCH: "switch.up",
        CONF_CLOSE_SWITCH: "switch.down",
        CONF_TRAVEL_TIME_UP: 0.6,
        CONF_TRAVEL_TIME_DOWN: 0.6,
        CONF_PULSE_TIME_MOVE: 50,
        CONF_PULSE_TIME_STOP: 50,
        CONF_FAILSAFE_MARGIN: 0.2,
        CONF_STOP_METHOD: STOP_METHOD_BOTH,
        **overrides,
    }
    cover = PulseRelayCover(FakeConfigEntry(options))
    cover.hass = FakeHass()
    cover.async_write_ha_state = lambda: None  # no real entity registry
    return cover


async def wait_move_done(cover: PulseRelayCover, timeout: float = 5) -> None:
    start = time.monotonic()
    while cover._move_task is not None and not cover._move_task.done():
        await asyncio.sleep(0.02)
        if time.monotonic() - start > timeout:
            raise AssertionError("move did not finish in time")
    if cover._move_task is not None:
        await cover._move_task


async def test_full_open_pulses_once_then_stop() -> None:
    calls.clear()
    cover = make_cover()
    await cover.async_open_cover()
    await wait_move_done(cover)
    assert cover.current_cover_position == 100
    assert cover._position_calibrated is True
    on_switches = [c[2] for c in calls if c[1] == "turn_on"]
    # start pulse (up) + stop pulse (both relays, stop_method=pulse_both)
    assert on_switches == ["switch.up", "switch.up", "switch.down"], on_switches


async def test_set_position_partial_is_not_calibrated() -> None:
    calls.clear()
    cover = make_cover()
    cover._attr_current_cover_position = 0
    await cover.async_set_cover_position(position=50)
    await wait_move_done(cover)
    assert cover.current_cover_position == 50
    assert cover._position_calibrated is False  # a partial move never calibrates


async def test_stop_mid_travel_estimates_position() -> None:
    calls.clear()
    cover = make_cover(**{CONF_TRAVEL_TIME_UP: 2.0})
    cover._attr_current_cover_position = 0
    await cover.async_open_cover()
    await asyncio.sleep(0.3)
    await cover.async_stop_cover()
    pos = cover.current_cover_position
    assert 0 < pos < 100, pos
    assert cover.is_opening is False and cover.is_closing is False


async def test_assumed_state_always_true() -> None:
    # ⚠ This is the "open/close button must always be available" requirement in code:
    # the HA frontend decides button availability via assumed_state (data/cover.ts:
    # canOpen/canClose), checked BEFORE current_position, not after.
    cover = make_cover()
    assert cover.assumed_state is True
    cover._attr_current_cover_position = 0
    assert cover.is_closed is True  # still fine to report the real estimate for voice/automations


async def test_reversal_sends_stop_before_new_direction_pulse() -> None:
    calls.clear()
    # ⚠ There is no separate "reversal pause" in this integration — the reference
    # Control4 driver only has two timings too (Pulse Time and Pulse Stop Time), a third
    # invented parameter isn't needed. Separation between the stop and start pulse comes
    # from _async_start_move awaiting the cancelled move's completion (and therefore its
    # stop pulse) before creating a new one — no extra sleep.
    # stop_method=pulse_up — the reversal's stop pulse touches ONLY switch.up, so the
    # single turn_on switch.down is unambiguously the new move's start pulse (otherwise
    # it would be indistinguishable from the same relay touched by stop_method=pulse_both).
    cover = make_cover(
        **{
            CONF_TRAVEL_TIME_UP: 2.0,
            CONF_TRAVEL_TIME_DOWN: 2.0,
            CONF_STOP_METHOD: "pulse_up",
        }
    )
    cover._attr_current_cover_position = 50
    await cover.async_open_cover()
    await asyncio.sleep(0.1)
    await cover.async_close_cover()
    await wait_move_done(cover)
    on_switches = [c[2] for c in calls if c[1] == "turn_on"]
    # open start pulse -> reversal stop pulse (pulse_up) -> close start pulse
    assert on_switches[:3] == ["switch.up", "switch.up", "switch.down"], on_switches
    # The stop-of-reversal pulse on "up" must fully release (turn_off) before "down" starts.
    down_start_idx = next(i for i, c in enumerate(calls) if c[1] == "turn_on" and c[2] == "switch.down")
    assert calls[down_start_idx - 1][1:] == ("turn_off", "switch.up"), calls[: down_start_idx + 1]


async def test_stop_method_opposite() -> None:
    calls.clear()
    cover = make_cover(**{CONF_STOP_METHOD: STOP_METHOD_OPPOSITE, CONF_TRAVEL_TIME_UP: 0.3})
    await cover.async_open_cover()
    await wait_move_done(cover)
    on_switches = [c[2] for c in calls if c[1] == "turn_on"]
    # start up, stop hits the relay OPPOSITE the direction of travel (down)
    assert on_switches == ["switch.up", "switch.down"], on_switches


TESTS = [
    test_full_open_pulses_once_then_stop,
    test_set_position_partial_is_not_calibrated,
    test_stop_mid_travel_estimates_position,
    test_assumed_state_always_true,
    test_reversal_sends_stop_before_new_direction_pulse,
    test_stop_method_opposite,
]


async def main() -> None:
    for test in TESTS:
        await test()
        print(f"ok — {test.__name__}")
    print(f"\n{len(TESTS)} tests passed")


if __name__ == "__main__":
    asyncio.run(main())
