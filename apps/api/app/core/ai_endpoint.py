"""AI provider base URL guard — rejects credentials and non-public targets.

The stored base URL is owner-managed and write-only credentials are attached
to it. Validation therefore refuses embedded credentials, plain HTTP in
production-mode environments, loopback/private/reserved IP literals, and (when
DNS resolution is enabled in production) hostnames that resolve to non-public
addresses.
"""

from __future__ import annotations

import socket
from ipaddress import ip_address
from urllib.parse import urlsplit

from app.core.config import get_settings
from app.core.deployment import is_production_deployment

INVALID_URL = "آدرس پایه باید یک URL معتبر با http یا https باشد"
HTTPS_REQUIRED = "آدرس پایه باید از HTTPS استفاده کند"
CREDENTIALS_NOT_ALLOWED = "آدرس پایه نباید نام کاربری یا گذرواژه داشته باشد"
NON_PUBLIC_HOST = "آدرس پایه باید به یک میزبان عمومی اشاره کند"


def _is_public_ip(raw: str) -> bool:
    try:
        address = ip_address(raw)
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return address.is_global


def _production_mode() -> bool:
    return get_settings().is_production or is_production_deployment()


def validate_ai_base_url(value: str) -> str:
    """Normalize and validate one provider base URL; raise ``ValueError``."""
    text = value.strip().rstrip("/")
    if not text:
        return ""
    parsed = urlsplit(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        raise ValueError(INVALID_URL)
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(CREDENTIALS_NOT_ALLOWED)
    production = _production_mode()
    if production and parsed.scheme != "https":
        raise ValueError(HTTPS_REQUIRED)

    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost"):
        raise ValueError(NON_PUBLIC_HOST)
    is_literal = True
    try:
        ip_address(host)
    except ValueError:
        is_literal = False
    else:
        if not _is_public_ip(host):
            raise ValueError(NON_PUBLIC_HOST)

    if production and not is_literal:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except OSError:
            raise ValueError(NON_PUBLIC_HOST) from None
        for info in infos:
            raw = info[4][0]
            if not isinstance(raw, str) or not _is_public_ip(raw):
                raise ValueError(NON_PUBLIC_HOST)
        if not infos:
            raise ValueError(NON_PUBLIC_HOST)
    return text
