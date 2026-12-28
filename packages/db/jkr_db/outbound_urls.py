"""Public HTTP(S) destination checks for tenant-controlled callbacks."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit


def validate_public_http_url(url: str) -> str:
    """Reject unsafe schemes, credentials, fragments and non-global DNS answers.

    Check again at delivery time, not only at registration. Callers must not
    follow redirects to an unchecked destination.
    """
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("Only valid public HTTP(S) URLs are supported")
        if parsed.username is not None or parsed.password is not None or parsed.fragment:
            raise ValueError("Embedded credentials and fragments are not supported")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        infos = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
        if not infos or any(not ipaddress.ip_address(row[4][0]).is_global for row in infos):
            raise ValueError("Destination must resolve exclusively to public addresses")
    except (OSError, UnicodeError):
        raise ValueError("Destination hostname could not be resolved") from None
    return url
