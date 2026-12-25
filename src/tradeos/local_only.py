"""The dashboard is for this computer. Refuse requests that another website could have caused.

A web page you visit can send requests to a server on your own PC. Checking the Host name stops a
page that points its own domain at your PC, and checking the Origin of anything that changes data
stops other sites from uploading files or starting jobs. Scripts that send no Origin still work.
"""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlsplit

LOOPBACK = {"localhost", "127.0.0.1", "::1"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _name(netloc: str) -> str:
    try:
        return (urlsplit(f"//{netloc}").hostname or "").lower()
    except ValueError:
        return ""


def _is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def allowed_host(host: str, bind: str | None) -> bool:
    name, bind = _name(host), (bind or "").lower()
    if name in LOOPBACK or (bind and name == bind):
        return True
    if bind in ("0.0.0.0", "::"):   # you opened it to your network: its addresses and its own name
        return _is_ip(name) or name == socket.gethostname().lower()
    return bool(os.environ.get("PYTEST_CURRENT_TEST")) and name == "testserver"


def refusal(method: str, host: str, origin: str | None, bind: str | None) -> tuple[int, str] | None:
    if not allowed_host(host, bind):
        return 400, "This address is not allowed. Open Trade OS as http://localhost or http://127.0.0.1."
    if method.upper() in SAFE_METHODS or origin is None:
        return None
    parts = urlsplit(origin)
    if parts.scheme in ("http", "https") and (parts.netloc.lower() == host.lower() or _name(parts.netloc) in LOOPBACK):
        return None
    return 403, "Another website tried to change data in Trade OS. The request was refused."
