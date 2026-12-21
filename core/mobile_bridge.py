"""Stable legacy imports. Protocol code lives in core.integrations.starbox."""
from .integrations.starbox import server as _server
from .integrations.starbox.server import (
    MobileBridgeServer, check_starbox_update, download_starbox_apk,
    find_sc_passphrase, get_starbox_plugin_status, resolve_safe_action,
    DEFAULT_ALERT_TOGGLES,
)


def __getattr__(name):
    return getattr(_server, name)
