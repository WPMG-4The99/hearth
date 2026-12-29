"""Audible pings an outside assistant may send to a household member.

``HEARTH_PING_TOKEN`` is the only credential ``POST /v1/ping`` accepts. It is
not an account key and not the admin token. The default target is the first
address in ``HOUSEHOLD_ADMINS`` that already has an account. A named target
must be a household member or a household admin.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

PRIORITIES = ("normal", "high", "urgent")
MESSAGE_MAX = 500
TITLE_MAX = 80
TARGET_MAX = 120
HOUR_LIMIT = 60


def token_matches(given: str, expected: str) -> bool:
    """Constant-time compare that does not leak the expected length."""
    if not expected:
        return False
    left = hashlib.sha256((given or "").encode()).digest()
    right = hashlib.sha256(expected.encode()).digest()
    return hmac.compare_digest(left, right) and secrets.compare_digest(left, right)


def clip(text: str, limit: int) -> str:
    return " ".join((text or "").split())[:limit]
