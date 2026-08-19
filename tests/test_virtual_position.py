"""Verifies the virtual-position KNX sync (publish on settled moves, passive receive via
knx_event) against a real running `hass` test instance. The real KNX integration isn't set
up here (would need a live/mock tunnel connection) — instead this registers minimal fake
`knx.send`/`knx.event_register` services that just record calls, exactly the shape the real
KNX integration's services have (see custom_components/pulse_cover/cover.py's calls), and
fires `knx_event` directly to exercise the receive path. What's under test is our own
listener/publish logic, not KNX message delivery itself.

Run:  pip install pytest pytest-homeassistant-custom-component
      pytest tests/test_virtual_position.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pulse_cover.const import DOMAIN

pytest_plugins = "pytest_homeassistant_custom_component"

VIRTUAL_GA = "1/2/3"


async def _register_fake_knx_services(hass):
    calls = []

    async def fake_send(call):
        calls.append(("send", call.data["address"], call.data["payload"], call.data.get("type")))

    async def fake_event_register(call):
        calls.append(("event_register", call.data["address"], call.data.get("remove", False)))

    hass.services.async_register("knx", "send", fake_send)
    hass.services.async_register("knx", "event_register", fake_event_register)
    return calls


async def _setup_cover(hass, **option_overrides):
    hass.states.async_set("switch.up", "off")
    hass.states.async_set("switch.down", "off")

    async def fake_turn_on(call):
        hass.states.async_set(call.data["entity_id"], "on")

    async def fake_turn_off(call):
        hass.states.async_set(call.data["entity_id"], "off")

    hass.services.async_register("switch", "turn_on", fake_turn_on)
    hass.services.async_register("switch", "turn_off", fake_turn_off)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test Blind",
        options={
            "open_switch_entity_id": "switch.up",
            "close_switch_entity_id": "switch.down",
            "travel_time_up": 0.2,
            "travel_time_down": 0.2,
            "pulse_time_move": 20,
            "pulse_time_stop": 20,
            "stop_method": "pulse_both",
            "failsafe_margin": 0,
            "virtual_position_address": VIRTUAL_GA,
            **option_overrides,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_registers_event_on_setup_and_unregisters_on_removal(hass, enable_custom_integrations):
    calls = await _register_fake_knx_services(hass)
    entry = await _setup_cover(hass)

    registrations = [c for c in calls if c[0] == "event_register"]
    assert registrations, calls
    assert registrations[-1] == ("event_register", [VIRTUAL_GA], False)

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    removals = [c for c in calls if c[0] == "event_register" and c[2] is True]
    assert removals, calls


async def test_publishes_position_after_full_open(hass, enable_custom_integrations):
    calls = await _register_fake_knx_services(hass)
    await _setup_cover(hass)

    await hass.services.async_call(
        "cover", "open_cover", {"entity_id": "cover.test_blind"}, blocking=True
    )
    await hass.async_block_till_done()

    sends = [c for c in calls if c[0] == "send"]
    assert sends, calls
    assert sends[-1] == ("send", [VIRTUAL_GA], 100, "percent")

    state = hass.states.get("cover.test_blind")
    assert state.attributes["current_position"] == 100


async def test_receives_position_from_knx_event_when_idle(hass, enable_custom_integrations):
    await _register_fake_knx_services(hass)
    await _setup_cover(hass)

    hass.bus.async_fire(
        "knx_event",
        {"destination": VIRTUAL_GA, "value": 37, "data": None, "source": "1.1.1", "direction": "Incoming"},
    )
    await hass.async_block_till_done()

    state = hass.states.get("cover.test_blind")
    assert state.attributes["current_position"] == 37
    assert state.attributes["position_calibrated"] is False


async def test_ignores_knx_event_from_unrelated_address(hass, enable_custom_integrations):
    await _register_fake_knx_services(hass)
    await _setup_cover(hass)

    hass.bus.async_fire("knx_event", {"destination": "9/9/9", "value": 5, "data": None})
    await hass.async_block_till_done()

    state = hass.states.get("cover.test_blind")
    assert state.attributes.get("current_position") is None  # untouched, never calibrated


async def test_ignores_knx_event_while_moving(hass, enable_custom_integrations):
    await _register_fake_knx_services(hass)
    await _setup_cover(hass, travel_time_up=2.0)

    # Not awaited to completion on purpose — `async_block_till_done()` would drain the
    # whole (2s) move task; a short real sleep lets just the start pulse land so the
    # move is genuinely still in flight when the stray knx_event below arrives.
    hass.async_create_task(
        hass.services.async_call(
            "cover", "open_cover", {"entity_id": "cover.test_blind"}, blocking=True
        )
    )
    await asyncio.sleep(0.1)

    hass.bus.async_fire("knx_event", {"destination": VIRTUAL_GA, "value": 5, "data": None})
    await asyncio.sleep(0.1)

    state = hass.states.get("cover.test_blind")
    # still opening — the stray external report during our own move must be ignored
    assert state.state == "opening"
