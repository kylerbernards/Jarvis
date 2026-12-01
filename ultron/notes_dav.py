"""WebDAV for Obsidian's Remotely Save plugin, mounted by server.py at /dav/.

User "kyler", password from notes.dav_password(). Serves <data_dir>/obsidian, so the
vault is at /dav/Ultron/ (Remotely Save's remote folder "Ultron").
"""

from __future__ import annotations

import logging

from a2wsgi import WSGIMiddleware
from wsgidav.fs_dav_provider import FilesystemProvider
from wsgidav.wsgidav_app import WsgiDAVApp

from .config import Settings
from .notes import DAV_USER, Notes, dav_password

DAV_PREFIX = "/dav"

# Obsidian (app://obsidian.md, capacitor://localhost) needs CORS on older app versions.
CORS = {
    "allow_origin": "*",
    "always_headers": True,
}


def build_dav_app(settings: Settings, notes: Notes):
    notes.ensure()
    password = dav_password(settings)
    config = {
        "provider_mapping": {"/": FilesystemProvider(str(notes.dav_root), readonly=False)},
        "simple_dc": {"user_mapping": {"*": {DAV_USER: {"password": password}}}},
        "http_authenticator": {
            "domain_controller": None,  # SimpleDomainController
            "accept_basic": True,
            "accept_digest": False,
            "default_to_digest": False,
            "trusted_auth_header": None,
        },
        "mount_path": DAV_PREFIX,
        "dir_browser": {"enable": False},
        "lock_storage": True,
        "property_manager": True,
        "cors": CORS,
        "verbose": 1,
        "logging": {"enable": False, "enable_loggers": []},
        "add_header_MS_Author_Via": True,
    }
    app = WsgiDAVApp(config)
    logging.getLogger("wsgidav").setLevel(logging.WARNING)
    return WSGIMiddleware(app, workers=4)
