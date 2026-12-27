"""Talking to the phone agent in the browser, without a phone.

Sarvam's web package asks this site for a link that works for one short call. The key stays here:
in the browser anyone could copy it and spend the credits.
"""

import logging

import httpx

from . import settings

log = logging.getLogger(__name__)
SARVAM = "https://apps.sarvam.ai/api/app-runtime"


class Busy(Exception):
    """Sarvam can't take another call right now."""


def link():
    """Sarvam's answer, passed on as the package expects it: a link and an ID for the call."""
    org, workspace = settings.CALL_BACK_ROUTE.split("/")[:2]
    address = f"{SARVAM}/orgs/{org}/workspaces/{workspace}/apps/{settings.WEB_AGENT}/url"
    try:
        reply = httpx.get(
            address,
            params={"interaction_type": "call"},
            headers={"X-API-Key": settings.VOICE_AGENTS_KEY},
            timeout=15,
        )
        reply.raise_for_status()
        found = reply.json()
        url, reference = found["url"], found["reference_id"]
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", "")
        log.error("A web call couldn't start: %s %s", type(error).__name__, status)
        raise Busy from error
    if not url.startswith("wss://") or settings.VOICE_AGENTS_KEY in url:
        log.error("Sarvam sent an odd link for a web call")
        raise Busy
    return {"url": url, "reference_id": reference}
