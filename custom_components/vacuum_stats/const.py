"""Constants for Vacuum Stats."""

from datetime import timedelta

DOMAIN = "vacuum_stats"

CONF_VACUUM = "vacuum"
CONF_ENERGY = "energy_entity"
CONF_POWER = "power_entity"
CONF_TIMELINE_DAYS = "timeline_days"

# Days of power-and-activity timelines kept (about 13 months).
DEFAULT_TIMELINE_DAYS = 400

UPDATE_INTERVAL = timedelta(minutes=5)
# Debounce after the vacuum changes state.
REFRESH_COOLDOWN_S = 60
# Data newer than this is not finalised yet (sensors may still update).
SAFETY_S = 10 * 60
# History before the watermark that is re-read so sessions in progress are complete.
LOOKBACK_S = 12 * 3600
# How far back the first run reads (the recorder returns what it still has).
BACKFILL_DAYS = 400

STORAGE_VERSION = 1

# Roles found on the vacuum's devices; energy/power come from the config.
DEVICE_ROLES = (
    "status",
    "battery",
    "area",
    "cleaningTime",
    "mopAttached",
    "cleaningMode",
    "drying",
    "map",
    "error",
)

# Option keys for role overrides (snake_case for the UI).
ROLE_OPTION = {
    "status": "status_entity",
    "battery": "battery_entity",
    "area": "area_entity",
    "cleaningTime": "cleaning_time_entity",
    "mopAttached": "mop_attached_entity",
    "cleaningMode": "cleaning_mode_entity",
    "drying": "drying_entity",
    "map": "map_entity",
    "error": "error_entity",
}

# Activities with their own energy sensor.
ENERGY_ACTIVITIES = (
    "standby",
    "charging",
    "charging_drying",
    "drying",
    "mop_washing",
    "bin_emptying",
)

SESSION_TYPES = ["vacuum", "mop", "vacuum_and_mop", "vacuum_then_mop", "unknown"]
