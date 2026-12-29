"""Eufy RTSP Bridge.

This folder only delivers bridge.py, which go2rtc starts as a separate process.
Home Assistant itself has nothing to set up here.
"""


async def async_setup(hass, config):
    """Nothing to set up."""
    return True
