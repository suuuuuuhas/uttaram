"""Stops one visitor from using the site too much."""

import hashlib

from . import intake, settings, store


def limit(request, what, times):
    """Counts a visitor by a scrambled form of their address. The address itself isn't kept."""
    address = request.headers.get("x-real-ip") or (request.client.host if request.client else "")
    visitor = hashlib.sha256(f"{settings.APP_SECRET}{address}".encode()).hexdigest()[:16]
    if not store.allow(f"{what}:{visitor}", times):
        raise intake.Problem("That's a lot of tries. Please wait an hour and try again.")
