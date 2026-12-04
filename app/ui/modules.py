"""Read-only installed module manager page."""
from pathlib import Path

PAGE=Path(__file__).with_name("modules.html")


def module_manager_html():
    return PAGE.read_text(encoding="utf-8")
