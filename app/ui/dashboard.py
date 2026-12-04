"""Dashboard template loading."""

from pathlib import Path

import config as app_config
from app_version import APP_VERSION
from power_devices.module_compat import POWER_READ, power_access, power_mode


DASHBOARD_PATH = Path(__file__).with_name("dashboard.html")
TABLE_LAYOUT_STYLE_PATH = Path(__file__).with_name("table_layout.css")
TABLE_LAYOUT_SCRIPT_PATH = Path(__file__).with_name("table_layout.js")
OPERATIONS_CALENDAR_STYLE_PATH = Path(__file__).with_name(
    "operations_calendar.css"
)
OPERATIONS_CALENDAR_SCRIPT_PATH = Path(__file__).with_name(
    "operations_calendar.js"
)


def _dashboard_enhancements():
    table_style = TABLE_LAYOUT_STYLE_PATH.read_text(
        encoding="utf-8"
    )
    table_script = TABLE_LAYOUT_SCRIPT_PATH.read_text(
        encoding="utf-8"
    )
    calendar_style = OPERATIONS_CALENDAR_STYLE_PATH.read_text(
        encoding="utf-8"
    )
    calendar_script = OPERATIONS_CALENDAR_SCRIPT_PATH.read_text(
        encoding="utf-8"
    )

    return (
        (
            "\n<style data-openasic-table-layout>\n"
            f"{table_style}\n"
            "</style>\n"
            "<style data-openasic-operations-calendar>\n"
            f"{calendar_style}\n"
            "</style>\n"
        ),
        (
            "\n<script data-openasic-table-layout>\n"
            f"{table_script}\n"
            "</script>\n"
            "<script data-openasic-operations-calendar>\n"
            f"{calendar_script}\n"
            "</script>\n"
        ),
    )


def dashboard_html():
    content = DASHBOARD_PATH.read_text(encoding="utf-8")
    # Render the installed release version, not obsolete template defaults.
    content = content.replace(
        '<span id="appVersion">v0.1.2</span>',
        '<span id="appVersion">v' + APP_VERSION + '</span>',
        1,
    )
    content = content.replace('data.version\n                    ||\n                    "1.4.3"',
                              'data.version\n                    ||\n                    "' + APP_VERSION + '"', 1)
    style, script = _dashboard_enhancements()
    # Module Manager is Core-owned and remains available without extensions.
    module_nav = (
        '<nav aria-label="Module management" style="margin:15px 0 0">'
        '<a href="/modules" id="modulesNav" '
        'style="display:inline-block;padding:9px 14px;'
        'border:1px solid #3b5068;border-radius:9px;'
        'background:#202b39;color:#b8d9ff">Модули</a></nav>'
    )
    content = content.replace(
        '<div class="cards">',
        module_nav + '\n<div class="cards">',
        1,
    )
    if power_access(POWER_READ):
        # Keep the existing 400-kB dashboard template untouched.
        nav = (
            '<nav aria-label="Additional sections" '
            'style="margin:15px 0 0">'
            '<a href="' + ("/modules/power" if power_mode() == "module" else "/power") + '" id="powerDevicesNav" '
            'style="display:inline-block;padding:9px 14px;'
            'border:1px solid #3b5068;border-radius:9px;'
            'background:#202b39;color:#b8d9ff">'
            'Электропитание</a></nav>'
        )
        content = content.replace(
            '<div class="cards">',
            nav + '\n<div class="cards">',
            1,
        )
    content = content.replace("</head>", f"{style}</head>", 1)
    content = content.replace("</body>", f"{script}</body>", 1)
    return content


__all__ = (
    "DASHBOARD_PATH",
    "TABLE_LAYOUT_STYLE_PATH",
    "TABLE_LAYOUT_SCRIPT_PATH",
    "OPERATIONS_CALENDAR_STYLE_PATH",
    "OPERATIONS_CALENDAR_SCRIPT_PATH",
    "dashboard_html",
)
