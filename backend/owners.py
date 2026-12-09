"""Anonymous per-browser ownership of searches and saved profiles; there are no user accounts.

Each browser gets a random HttpOnly cookie. Runs and profiles store a hash of it, and any
request for one that belongs to another browser gets the same 404 as a missing one.
"""

import hashlib
import os
import re
import secrets
from contextlib import contextmanager
from contextvars import ContextVar
from fastapi import HTTPException
from fastapi.responses import JSONResponse

# Name of the browser cookie that holds the random owner token.
COOKIE = "career_owner"
# One message for "not yours" and "doesn't exist", so other users can't tell which it is.
NOT_AVAILABLE = "This isn't available in this browser."
# The current request's owner hash. Each request (and each thread it hands work to) sees
# its own value, so concurrent requests never mix up owners.
_OWNER = ContextVar("career_owner", default=None)
# Every run- or profile-specific API path, so new endpoints are covered without extra code.
# The group captures the 32-character hex ID that follows the prefix.
_RUN_PATH = re.compile(r"^/api/(?:runs|searches)/([a-f0-9]{32})(?:/|$)")
_PROFILE_PATH = re.compile(r"^/api/profiles/([a-f0-9]{32})(?:/|$)")


# Read the switch that turns ownership checks off for a local, one-person install.
def single_user():
    """Local, one-person installs may turn the check off; never set this on a hosted server."""
    return os.environ.get("CAREER_SINGLE_USER") == "1"


# Return who is making this request, so new runs and profiles can record their owner.
def current():
    """Hash of the requesting browser's token, recorded on new runs and profiles."""
    return _OWNER.get()


# Temporarily act as a given owner, e.g. autosave after a search finishes in the background.
@contextmanager
def acting_as(owner):
    """Background work has no request cookie, so it acts as the run's owner."""
    reset = _OWNER.set(owner)
    try:
        yield
    finally:
        # Restore the previous owner even if the work inside raised an error.
        _OWNER.reset(reset)


# Decide whether the current requester may use an item with the given owner hash.
def allowed(owner):
    # Data saved before ownership existed has no owner and stays hidden unless single-user.
    return single_user() or (owner is not None and owner == _OWNER.get())


# Look up who owns the run or profile a request path points at.
# Returns (is this an owned path?, owner hash or None).
def _owner_of(path):
    # Imported here: storage imports this module, so a top-level import would loop.
    from backend import runs
    from backend.profiles import storage

    # Search paths: read the owner from the in-memory run state under its lock.
    # An unknown run ID gives no owner, so it is refused like someone else's.
    if match := _RUN_PATH.match(path):
        with runs.RUNS_LOCK:
            return True, runs.RUNS.get(match[1], {}).get("owner")
    # Profile paths: read the owner from the saved profile file.
    if match := _PROFILE_PATH.match(path):
        try:
            return True, storage.read_profile(match[1]).get("owner")
        except HTTPException:
            # A missing profile has no owner and is refused the same way.
            return True, None
    # Any other path (uploads, settings, pages) needs no ownership check.
    return False, None


# Runs before every request: identify the browser, then block access to others' data.
async def middleware(request, call_next):
    # Reuse the browser's token, or create one on its first visit.
    token = request.cookies.get(COOKIE)
    issued = not token
    if issued:
        token = secrets.token_urlsafe(32)
    # Work with a hash of the token, so a leaked data file can't be used as a cookie.
    reset = _OWNER.set(hashlib.sha256(token.encode()).hexdigest())
    try:
        # Refuse run or profile paths owned by another browser; pass everything else on.
        owned, owner = _owner_of(request.url.path)
        if owned and not allowed(owner):
            response = JSONResponse({"detail": NOT_AVAILABLE}, 404)
        else:
            response = await call_next(request)
    finally:
        # Clear the owner after the request, even if it failed.
        _OWNER.reset(reset)
    # Send a newly created token back so the browser keeps it for later requests.
    if issued:
        response.set_cookie(
            COOKIE,
            token,
            max_age=400 * 24 * 3600,  # The longest lifetime browsers accept.
            httponly=True,
            # Plain-HTTP local development would drop a Secure cookie.
            secure=request.url.scheme == "https",
            samesite="lax",
        )
    return response
