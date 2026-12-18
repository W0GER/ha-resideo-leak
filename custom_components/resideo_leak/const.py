"""Constants for the Resideo Leak Detectors integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "resideo_leak"

# Verified against HA core `lyric` and homebridge-resideo; the older
# api.honeywell.com host is deprecated.
OAUTH2_AUTHORIZE: Final = "https://api.honeywellhome.com/oauth2/authorize"
OAUTH2_TOKEN: Final = "https://api.honeywellhome.com/oauth2/token"  # noqa: S105
API_BASE: Final = "https://api.honeywellhome.com"

DEVICE_CLASS_LEAK_DETECTOR: Final = "LeakDetector"

MANUFACTURER: Final = "Resideo"
MODEL: Final = "L1 WiFi Water Leak and Freeze Detector"

CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_FREEZE_THRESHOLD: Final = "freeze_threshold"

DEFAULT_SCAN_INTERVAL_MIN: Final = 5
MIN_SCAN_INTERVAL_MIN: Final = 2
MAX_SCAN_INTERVAL_MIN: Final = 60
DEFAULT_FREEZE_THRESHOLD_F: Final = 40.0

# Backoff used on HTTP 429 when the API sends no usable Retry-After header.
DEFAULT_RATE_LIMIT_BACKOFF_S: Final = 15 * 60

LOW_BATTERY_PERCENT: Final = 15
