"""Config flow for Pulse Relay Cover.

Uses `SchemaConfigFlowHandler` (the same helper Home Assistant core's own
`threshold`/`min_max`/similar "helper" integrations are built on) so the config step
and the options step share one schema instead of maintaining two copies of the same
field list by hand. `options_flow_reloads = True` means editing settings via
Configure fully reloads the entry (tears down and recreates the entity with the new
values) — `RestoreEntity` on the cover entity is what makes that reload not lose the
tracked position.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import CONF_NAME
from homeassistant.helpers import selector
from homeassistant.helpers.schema_config_entry_flow import (
    SchemaConfigFlowHandler,
    SchemaFlowFormStep,
)

from .const import (
    CONF_CLOSE_SWITCH,
    CONF_FAILSAFE_MARGIN,
    CONF_OPEN_SWITCH,
    CONF_PULSE_TIME_MOVE,
    CONF_PULSE_TIME_STOP,
    CONF_STOP_METHOD,
    CONF_TRAVEL_TIME_DOWN,
    CONF_TRAVEL_TIME_UP,
    CONF_VIRTUAL_POSITION_ADDRESS,
    DEFAULT_FAILSAFE_MARGIN,
    DEFAULT_PULSE_TIME_MOVE,
    DEFAULT_PULSE_TIME_STOP,
    DEFAULT_STOP_METHOD,
    DOMAIN,
    STOP_METHODS,
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_OPEN_SWITCH): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=SWITCH_DOMAIN)
        ),
        vol.Required(CONF_CLOSE_SWITCH): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=SWITCH_DOMAIN)
        ),
        vol.Required(CONF_TRAVEL_TIME_UP): selector.NumberSelector(
            selector.NumberSelectorConfig(
                mode=selector.NumberSelectorMode.BOX,
                min=0.1,
                step=0.1,
                unit_of_measurement="s",
            )
        ),
        vol.Required(CONF_TRAVEL_TIME_DOWN): selector.NumberSelector(
            selector.NumberSelectorConfig(
                mode=selector.NumberSelectorMode.BOX,
                min=0.1,
                step=0.1,
                unit_of_measurement="s",
            )
        ),
        vol.Required(
            CONF_PULSE_TIME_MOVE, default=DEFAULT_PULSE_TIME_MOVE
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                mode=selector.NumberSelectorMode.BOX,
                min=50,
                max=10000,
                step=50,
                unit_of_measurement="ms",
            )
        ),
        vol.Required(
            CONF_PULSE_TIME_STOP, default=DEFAULT_PULSE_TIME_STOP
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                mode=selector.NumberSelectorMode.BOX,
                min=50,
                max=10000,
                step=50,
                unit_of_measurement="ms",
            )
        ),
        vol.Required(
            CONF_STOP_METHOD, default=DEFAULT_STOP_METHOD
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=STOP_METHODS,
                translation_key=CONF_STOP_METHOD,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(
            CONF_FAILSAFE_MARGIN, default=DEFAULT_FAILSAFE_MARGIN
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                mode=selector.NumberSelectorMode.BOX,
                min=0,
                max=120,
                step=0.5,
                unit_of_measurement="s",
            )
        ),
        vol.Optional(CONF_VIRTUAL_POSITION_ADDRESS): selector.TextSelector(),
    }
)

CONFIG_SCHEMA = vol.Schema({vol.Required(CONF_NAME): selector.TextSelector()}).extend(
    OPTIONS_SCHEMA.schema
)

CONFIG_FLOW = {"user": SchemaFlowFormStep(CONFIG_SCHEMA)}
OPTIONS_FLOW = {"init": SchemaFlowFormStep(OPTIONS_SCHEMA)}


class PulseCoverConfigFlowHandler(SchemaConfigFlowHandler, domain=DOMAIN):
    """Handle a config or options flow for Pulse Relay Cover."""

    VERSION = 1

    config_flow = CONFIG_FLOW
    options_flow = OPTIONS_FLOW
    options_flow_reloads = True

    def async_config_entry_title(self, options: Mapping[str, Any]) -> str:
        """Use the user-chosen name as both the entry title and entity name."""
        name: str = options[CONF_NAME]
        return name
