"""Walks the actual config + options flow against a real running `hass` test instance
(not just the voluptuous schemas in isolation — see `test_cover.py` for that). Confirms:
the user step creates an entry with the right title/options, the entry actually sets up
and creates a cover entity with the right state (including `assumed_state`), and the
options flow + `options_flow_reloads` round-trips correctly (a Configure edit takes
effect and the entry comes back up).

Run:  pip install pytest pytest-homeassistant-custom-component  (heavier than what
      test_cover.py needs — pulls in the HA test harness, kept out of this repo's own
      requirements, install into a throwaway venv)
      pytest tests/test_config_flow.py
      (needs `asyncio_mode = auto` — see pytest.ini in this repo)
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from homeassistant import loader
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pulse_cover.const import DOMAIN

pytest_plugins = "pytest_homeassistant_custom_component"


async def _setup_switches(hass):
    hass.states.async_set("switch.up", "off")
    hass.states.async_set("switch.down", "off")


async def test_appears_in_add_integration_picker(hass, enable_custom_integrations):
    # ⚠ Regression guard: `manifest.json`'s `integration_type` was briefly "entity",
    # reasoned as "no hub, just an entity platform" — but that value (and "system") is
    # SKIPPED ENTIRELY by `loader.async_get_integration_descriptions` (see its source:
    # `if integration.integration_type in ("entity", "system"): continue`), so the
    # integration never appeared in either the "Add Integration" list or the Helpers
    # list, despite installing cleanly via HACS and the config flow itself working fine
    # (config_flow.async_init worked in isolation, which is what made this confusing to
    # diagnose from a bug report alone). "helper" is the correct value here — same
    # category as `threshold`/`min_max` in HA core, which this integration's config flow
    # is itself modeled on: a config-flow-only entity with no external hub/device.
    descriptions = await loader.async_get_integration_descriptions(hass)
    custom = descriptions["custom"]
    assert DOMAIN in custom["integration"] or DOMAIN in custom["helper"], (
        f"{DOMAIN} is invisible to the Add Integration / Helpers picker — "
        f"got integration={list(custom['integration'])}, helper={list(custom['helper'])}"
    )


async def test_user_flow_creates_entry_and_entity(hass, enable_custom_integrations):
    await _setup_switches(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "name": "Test Blind",
            "open_switch_entity_id": "switch.up",
            "close_switch_entity_id": "switch.down",
            "travel_time_up": 10,
            "travel_time_down": 10,
        },
    )
    assert result["type"] == "create_entry", result
    assert result["title"] == "Test Blind"
    assert result["options"]["pulse_time_move"] == 500  # default applied
    assert result["options"]["stop_method"] == "pulse_both"

    await hass.async_block_till_done()

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.state.value == "loaded"

    state = hass.states.get("cover.test_blind")
    assert state is not None, hass.states.async_entity_ids("cover")
    assert state.attributes["assumed_state"] is True


async def test_options_flow_edits_and_reloads(hass, enable_custom_integrations):
    await _setup_switches(hass)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test Blind",
        options={
            "open_switch_entity_id": "switch.up",
            "close_switch_entity_id": "switch.down",
            "travel_time_up": 10,
            "travel_time_down": 10,
            "pulse_time_move": 500,
            "pulse_time_stop": 500,
            "stop_method": "pulse_both",
            "failsafe_margin": 3,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == "form"
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "open_switch_entity_id": "switch.up",
            "close_switch_entity_id": "switch.down",
            "travel_time_up": 20,  # changed
            "travel_time_down": 10,
            "pulse_time_move": 500,
            "pulse_time_stop": 500,
            "stop_method": "pulse_up",  # changed
            "failsafe_margin": 3,
        },
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

    reloaded_entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert reloaded_entry.options["travel_time_up"] == 20
    assert reloaded_entry.options["stop_method"] == "pulse_up"
    assert reloaded_entry.state.value == "loaded"  # options_flow_reloads worked
