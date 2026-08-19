"""Constants for the pulse_cover integration."""

DOMAIN = "pulse_cover"

CONF_OPEN_SWITCH = "open_switch_entity_id"
CONF_CLOSE_SWITCH = "close_switch_entity_id"
CONF_TRAVEL_TIME_UP = "travel_time_up"
CONF_TRAVEL_TIME_DOWN = "travel_time_down"
CONF_PULSE_TIME_MOVE = "pulse_time_move"
CONF_PULSE_TIME_STOP = "pulse_time_stop"
CONF_FAILSAFE_MARGIN = "failsafe_margin"
CONF_STOP_METHOD = "stop_method"
# Optional: a KNX group address (DPT 5.001, "percent") this cover's position is mirrored to
# on every settled move, and read from passively to pick up moves made from the other side.
# Pairs with the Control4 driver `knx_pulse_blind` (mega-manager repo, c4-drivers/knx-forks/)
# — its "Virtual Position Address" property is meant to be the same group address, so a KNX
# relay-driven blind controlled from either HA or Control4 shows the same position on both.
CONF_VIRTUAL_POSITION_ADDRESS = "virtual_position_address"

# ⚠ These stop-method names and their meaning are 1:1 with the "Stop Method" property of
# the Control4 vendor driver this integration's logic was ported from
# (`blinds_generic_2_relay`), so covers already tuned for a specific motor's electrics
# carry over without having to re-derive them.
STOP_METHOD_BOTH = "pulse_both"
STOP_METHOD_LAST = "pulse_last"
STOP_METHOD_OPPOSITE = "pulse_opposite"
STOP_METHOD_UP = "pulse_up"
STOP_METHOD_DOWN = "pulse_down"
STOP_METHOD_NONE = "none"

STOP_METHODS = [
    STOP_METHOD_BOTH,
    STOP_METHOD_LAST,
    STOP_METHOD_OPPOSITE,
    STOP_METHOD_UP,
    STOP_METHOD_DOWN,
    STOP_METHOD_NONE,
]

DIRECTION_OPEN = "open"
DIRECTION_CLOSE = "close"

DEFAULT_PULSE_TIME_MOVE = 500  # ms — duration of the start-of-movement pulse
DEFAULT_PULSE_TIME_STOP = 500  # ms — duration of the stop pulse(s)
DEFAULT_FAILSAFE_MARGIN = 3.0  # seconds — margin added on top of the calculated full-travel time
DEFAULT_STOP_METHOD = STOP_METHOD_BOTH

# How often, while moving, the position estimate is recalculated and published (UI slider).
POSITION_UPDATE_INTERVAL = 0.25  # seconds

SERVICE_CALIBRATE_POSITION = "calibrate_position"
ATTR_POSITION_CALIBRATED = "position_calibrated"
ATTR_LAST_DIRECTION = "last_direction"
