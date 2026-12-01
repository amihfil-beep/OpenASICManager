"""Standalone, dependency-free power overview page."""

from pathlib import Path


POWER_PAGE_PATH = Path(__file__).with_name("power_devices.html")


def power_devices_html():
    return POWER_PAGE_PATH.read_text(encoding="utf-8")


__all__ = ("power_devices_html", "POWER_PAGE_PATH")
