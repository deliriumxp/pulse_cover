"""Cover platform for shade motors driven by a pair of dry-contact relays with a
momentary start pulse and momentary stop pulse — no real position feedback.

This is NOT the standard KNX shutter semantics (holding the line for the whole travel).
Physically, the motor's own control unit starts moving on the leading edge of a short
relay closure and stops only on whichever closure "Stop Method" is configured to send.
Position is a time-based estimate, never a measurement. See README.md for the full
design rationale (this started as a port of a Control4 vendor driver's logic,
`blinds_generic_2_relay`, for a KNX-relay-driven blind).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components.cover import ATTR_POSITION, CoverEntity, CoverEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_LAST_DIRECTION,
    ATTR_POSITION_CALIBRATED,
    CONF_CLOSE_SWITCH,
    CONF_FAILSAFE_MARGIN,
    CONF_OPEN_SWITCH,
    CONF_PULSE_TIME_MOVE,
    CONF_PULSE_TIME_STOP,
    CONF_STOP_METHOD,
    CONF_TRAVEL_TIME_DOWN,
    CONF_TRAVEL_TIME_UP,
    CONF_VIRTUAL_POSITION_ADDRESS,
    DIRECTION_CLOSE,
    DIRECTION_OPEN,
    POSITION_UPDATE_INTERVAL,
    SERVICE_CALIBRATE_POSITION,
    STOP_METHOD_BOTH,
    STOP_METHOD_DOWN,
    STOP_METHOD_LAST,
    STOP_METHOD_NONE,
    STOP_METHOD_OPPOSITE,
    STOP_METHOD_UP,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a cover from a config entry (see config_flow.py)."""
    async_add_entities([PulseRelayCover(config_entry)])

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_CALIBRATE_POSITION,
        {vol.Required(ATTR_POSITION): vol.All(vol.Coerce(int), vol.Range(min=0, max=100))},
        "async_calibrate_position",
    )


def _opposite(direction: str) -> str:
    return DIRECTION_CLOSE if direction == DIRECTION_OPEN else DIRECTION_OPEN


class PulseRelayCover(CoverEntity, RestoreEntity):
    """A cover driven by two pulse relays, with no position feedback.

    `assumed_state = True` is the load-bearing design decision here, not an
    incidental detail. Real cover position is never confirmed by the device — it
    can be moved by hand — so the open/close buttons in the HA UI must never be
    disabled just because the computed position says "already closed". That's
    exactly what `assumed_state` controls: the frontend's `canOpen`/`canClose`
    (`home-assistant/frontend`, `src/data/cover.ts`) check `assumed_state` FIRST,
    before `current_position` — overriding `is_closed`/`state` alone is not
    enough, since the frontend reads the `current_position` attribute ahead of
    `state` whenever position is supported at all. Without this flag, a computed
    position of 100% would grey out the "close" button in Lovelace even though
    the cover could well have been opened by hand — exactly the failure mode
    this integration exists to avoid.
    """

    _attr_assumed_state = True
    _attr_should_poll = False

    def __init__(self, config_entry: ConfigEntry) -> None:
        options = config_entry.options
        self._attr_unique_id = config_entry.entry_id
        # No device is registered for this entity (it's driven by two independent
        # switch entities with no single natural "owning device"), so the name is
        # set directly from the entry title rather than via has_entity_name/device.
        self._attr_name = config_entry.title
        self._open_switch: str = options[CONF_OPEN_SWITCH]
        self._close_switch: str = options[CONF_CLOSE_SWITCH]
        self._travel_time = {
            DIRECTION_OPEN: float(options[CONF_TRAVEL_TIME_UP]),
            DIRECTION_CLOSE: float(options[CONF_TRAVEL_TIME_DOWN]),
        }
        self._pulse_time_move_ms = int(options[CONF_PULSE_TIME_MOVE])
        self._pulse_time_stop_ms = int(options[CONF_PULSE_TIME_STOP])
        self._failsafe_margin_s = float(options[CONF_FAILSAFE_MARGIN])
        self._stop_method: str = options[CONF_STOP_METHOD]
        self._virtual_position_ga: str = (options.get(CONF_VIRTUAL_POSITION_ADDRESS) or "").strip()

        self._attr_current_cover_position: int | None = None
        self._attr_is_opening = False
        self._attr_is_closing = False
        self._position_calibrated = False
        self._last_direction: str | None = None

        self._move_task: asyncio.Task | None = None
        # Set when something (stop_cover / a new command) needs to interrupt the
        # currently running move.
        self._cancel_move = asyncio.Event()
        self._unsub_knx_event: CALLBACK_TYPE | None = None

    @property
    def supported_features(self) -> CoverEntityFeature:
        return (
            CoverEntityFeature.OPEN
            | CoverEntityFeature.CLOSE
            | CoverEntityFeature.STOP
            | CoverEntityFeature.SET_POSITION
        )

    @property
    def is_closed(self) -> bool | None:
        if self._attr_current_cover_position is None:
            return None
        return self._attr_current_cover_position == 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            ATTR_POSITION_CALIBRATED: self._position_calibrated,
            ATTR_LAST_DIRECTION: self._last_direction,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.attributes.get("current_position") is not None:
            self._attr_current_cover_position = last_state.attributes["current_position"]
            # ⚠ "Calibrated" can't be trusted across a restart/reload — the move could
            # have been cut off exactly at that moment. It clears on the next
            # completed full-travel move. A Configure-triggered reload (editing options)
            # goes through this same path, which is intentional — RestoreEntity is what
            # keeps the position estimate across that reload instead of resetting to None.
            self._position_calibrated = False

        if self._virtual_position_ga:
            try:
                await self.hass.services.async_call(
                    "knx",
                    "event_register",
                    {"address": [self._virtual_position_ga], "type": "percent"},
                    blocking=True,
                )
            except Exception:  # noqa: BLE001 — best-effort: KNX integration may not be set up
                _LOGGER.warning(
                    "%s: could not register knx_event for virtual_position_address %s "
                    "(is the KNX integration set up?)",
                    self.entity_id,
                    self._virtual_position_ga,
                )
            else:
                self._unsub_knx_event = self.hass.bus.async_listen(
                    "knx_event", self._handle_knx_event
                )

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub_knx_event is not None:
            self._unsub_knx_event()
            self._unsub_knx_event = None
        if self._virtual_position_ga:
            try:
                await self.hass.services.async_call(
                    "knx",
                    "event_register",
                    {"address": [self._virtual_position_ga], "remove": True},
                    blocking=True,
                )
            except Exception:  # noqa: BLE001 — best-effort cleanup, entity is going away either way
                pass
        await super().async_will_remove_from_hass()

    @callback
    def _handle_knx_event(self, event: Event) -> None:
        """Pick up a position reported by the other side (e.g. the Control4 driver
        `knx_pulse_blind` on the same bus) on the shared virtual-position group address.
        Passive only — never triggers a relay pulse, only updates what we display.
        """
        if event.data.get("destination") != self._virtual_position_ga:
            return
        value = event.data.get("value")
        if value is None:
            return
        if self._move_task is not None and not self._move_task.done():
            # Ignore external reports while we're mid-move ourselves — applying one
            # would corrupt the interpolation reference (start level / start time) our
            # own move is using, and our move's own result will publish right after.
            return
        self._attr_current_cover_position = round(float(value))
        self._attr_is_opening = False
        self._attr_is_closing = False
        self._position_calibrated = False  # externally reported, not our own full-travel run
        self.async_write_ha_state()

    async def _async_publish_virtual_position(self) -> None:
        if not self._virtual_position_ga or self._attr_current_cover_position is None:
            return
        try:
            await self.hass.services.async_call(
                "knx",
                "send",
                {
                    "address": [self._virtual_position_ga],
                    "payload": self._attr_current_cover_position,
                    "type": "percent",
                },
                blocking=True,
            )
        except Exception:  # noqa: BLE001 — best-effort: don't let a KNX hiccup break the move
            _LOGGER.warning(
                "%s: could not publish position to virtual_position_address %s",
                self.entity_id,
                self._virtual_position_ga,
            )

    # --- commands ------------------------------------------------------------

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self._async_start_move(DIRECTION_OPEN, target_position=None)

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self._async_start_move(DIRECTION_CLOSE, target_position=None)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        target = int(kwargs[ATTR_POSITION])
        current = self._attr_current_cover_position
        if current is None:
            current = 50  # never calibrated — use the midpoint as a best-effort guess
            _LOGGER.warning(
                "%s: position not calibrated, SET_POSITION assumes 50%%. "
                "Run a full open or close to calibrate.",
                self.entity_id,
            )
        if target == current:
            return
        direction = DIRECTION_OPEN if target > current else DIRECTION_CLOSE
        await self._async_start_move(direction, target_position=target)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        if self._move_task is not None and not self._move_task.done():
            self._cancel_move.set()
            await self._move_task
        else:
            # Stop with no move in flight — e.g. the cover was moved by hand and
            # the user still wants to guarantee the motor is stopped. Don't block that.
            await self._async_send_stop_pulse()

    async def async_calibrate_position(self, position: int) -> None:
        """Manual calibration: tell the entity where the cover actually is, no movement."""
        if self._move_task is not None and not self._move_task.done():
            _LOGGER.warning("%s: calibration during a move is ignored", self.entity_id)
            return
        self._attr_current_cover_position = position
        self._position_calibrated = True
        self.async_write_ha_state()
        await self._async_publish_virtual_position()

    # --- movement core ---------------------------------------------------------

    async def _async_start_move(self, direction: str, target_position: int | None) -> None:
        # ⚠ Deliberately NO short-circuit for "already moving that way — ignore":
        # if the cover is en route to an intermediate position (SET_POSITION) and
        # a "Close" command (full travel + failsafe) arrives next, those are
        # DIFFERENT targets with different durations — skipping the new command
        # would leave the cover short of fully closed. Always cancel the current
        # move and restart with an exact recalculation for the new target.
        if self._move_task is not None and not self._move_task.done():
            # Cancellation already waits for _async_move to finish entirely, and its
            # finally block awaits the stop pulse before this line continues — that
            # is all the separation the hardware needs between the stop pulse and
            # the next start pulse. There is no third "reversal pause" parameter:
            # the reference Control4 driver only has two timings (Pulse Time and
            # Pulse Stop Time), so this integration doesn't invent a third one either.
            self._cancel_move.set()
            await self._move_task

        self._cancel_move = asyncio.Event()
        self._move_task = self.hass.async_create_task(
            self._async_move(direction, target_position)
        )

    async def _async_move(self, direction: str, target_position: int | None) -> None:
        full_travel = target_position is None
        travel_time_s = self._travel_time[direction]

        if full_travel:
            duration_s = travel_time_s + self._failsafe_margin_s
            final_position = 100 if direction == DIRECTION_OPEN else 0
        else:
            current = self._attr_current_cover_position
            if current is None:
                current = 50
            distance = abs(target_position - current)
            duration_s = travel_time_s * (distance / 100.0)
            final_position = target_position

        if duration_s <= 0:
            return

        relay = self._open_switch if direction == DIRECTION_OPEN else self._close_switch
        await self._async_pulse([relay], self._pulse_time_move_ms)

        self._attr_is_opening = direction == DIRECTION_OPEN
        self._attr_is_closing = direction == DIRECTION_CLOSE
        self.async_write_ha_state()

        # Visible progress tracks travel_time_s (the real travel time), not
        # duration_s (which for a full-travel move still includes the failsafe
        # margin) — otherwise the HA slider stalls near "almost there" for the
        # whole margin instead of reaching the edge when the move actually finishes.
        visual_duration_s = travel_time_s if full_travel else duration_s
        start = dt_util.utcnow()
        start_position = self._attr_current_cover_position
        interrupted = False
        try:
            while True:
                elapsed = (dt_util.utcnow() - start).total_seconds()
                if elapsed >= duration_s:
                    break
                try:
                    await asyncio.wait_for(
                        self._cancel_move.wait(), timeout=POSITION_UPDATE_INTERVAL
                    )
                    interrupted = True
                    break
                except TimeoutError:
                    pass
                if start_position is not None:
                    frac = min(elapsed / visual_duration_s, 1.0)
                    delta = (final_position - start_position) * frac
                    self._attr_current_cover_position = round(start_position + delta)
                    self.async_write_ha_state()
        finally:
            if interrupted and start_position is not None:
                elapsed = (dt_util.utcnow() - start).total_seconds()
                frac = min(elapsed / visual_duration_s, 1.0)
                self._attr_current_cover_position = round(
                    start_position + (final_position - start_position) * frac
                )
            elif not interrupted:
                self._attr_current_cover_position = final_position
                # Only a completed, uninterrupted full-travel move counts as calibrated.
                self._position_calibrated = full_travel

            self._last_direction = direction
            self._attr_is_opening = False
            self._attr_is_closing = False
            await self._async_send_stop_pulse()
            self.async_write_ha_state()
            await self._async_publish_virtual_position()

    # --- relays ----------------------------------------------------------------

    async def _async_send_stop_pulse(self) -> None:
        method = self._stop_method
        if method == STOP_METHOD_NONE:
            return
        if method == STOP_METHOD_BOTH:
            relays = [self._open_switch, self._close_switch]
        elif method == STOP_METHOD_UP:
            relays = [self._open_switch]
        elif method == STOP_METHOD_DOWN:
            relays = [self._close_switch]
        elif method in (STOP_METHOD_LAST, STOP_METHOD_OPPOSITE):
            direction = self._last_direction
            if direction is None:
                relays = [self._open_switch, self._close_switch]
                _LOGGER.debug(
                    "%s: stop_method=%s with no known direction yet — stopping both relays",
                    self.entity_id,
                    method,
                )
            else:
                if method == STOP_METHOD_OPPOSITE:
                    direction = _opposite(direction)
                relays = [
                    self._open_switch if direction == DIRECTION_OPEN else self._close_switch
                ]
        else:
            relays = [self._open_switch, self._close_switch]
        await self._async_pulse(relays, self._pulse_time_stop_ms)

    async def _async_pulse(self, entity_ids: list[str], duration_ms: int) -> None:
        await asyncio.gather(
            *[
                self.hass.services.async_call(
                    "switch", "turn_on", {"entity_id": eid}, blocking=True
                )
                for eid in entity_ids
            ]
        )
        await asyncio.sleep(duration_ms / 1000)
        await asyncio.gather(
            *[
                self.hass.services.async_call(
                    "switch", "turn_off", {"entity_id": eid}, blocking=True
                )
                for eid in entity_ids
            ]
        )
