"""Compatibility entry point for the Menu cog."""

import importlib
import sys

_menu_module = sys.modules.get("menu")
if _menu_module is None:
    _menu_module = importlib.import_module("menu")
else:
    _menu_module = importlib.reload(_menu_module)

from menu import (
    DEVELOPER_ID,
    MENU_WEBSITE_URL,
    Menu,
    WARN_PUNISHMENT_CHOICES,
    format_duration,
    parse_duration,
    setup,
)

# Preserve the remaining public names that cogs.menu exposed before extraction.
globals().update(
    {name: value for name, value in vars(_menu_module).items() if not name.startswith("_")}
)
