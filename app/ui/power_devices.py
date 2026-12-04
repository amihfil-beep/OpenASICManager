"""Standalone, dependency-free power overview page."""

from pathlib import Path


POWER_PAGE_PATH = Path(__file__).with_name("power_devices.html")


def power_devices_html(*, module_mode=False):
    """Render the same Power UI with legacy or module-namespaced API links.

    No scripts or external code are injected: only two fixed paths change.
    """
    content = POWER_PAGE_PATH.read_text(encoding="utf-8")
    if module_mode is True:
        content = content.replace(
            'fetch("/api/power/devices"',
            'fetch("/api/modules/power/devices"',
        ).replace(
            'fetch("/api/power/control/execute"',
            'fetch("/api/modules/power/control/execute"',
        )
    return content


__all__ = ("power_devices_html", "POWER_PAGE_PATH")
