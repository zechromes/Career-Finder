"""Compatibility helpers: local timed JobSpy cooldowns have been removed."""

import re

# Retained for older integrations; no cross-search timer is stored or enforced.
_UNTIL = {}


def remaining(board):
    """Seconds left before `board` may be searched again: always 0, as cooldowns were removed."""
    return 0


def mark_limited(board):
    """Kept so older callers still work; a rate limit no longer blocks later searches."""
    pass


class RateLimitNotice(str):
    """A board message created where an HTTP 429 was confirmed; checked by type, not wording."""


def message(board):
    """The user-facing note that `board` rate-limited this search."""
    return RateLimitNotice(
        f"{board.title()} rate-limited this search. Results may be incomplete; you can retry manually."
    )


def busy_note(message):
    """A calm page note for a rate-limited board; the user has nothing to fix."""
    # Name the board the message starts with, or fall back to "A job board".
    name = next(
        (
            board
            for board in ("LinkedIn", "Indeed", "Glassdoor", "SEEK")
            if str(message).lower().startswith(board.lower())
        ),
        "A job board",
    )
    return f"{name} limited how many jobs could be loaded this time, so you may see fewer jobs from it. Nothing needs to change on your side."


def is_rate_limit(message):
    """Job-board rate limits are expected and retried; they are not shown as failures."""
    return isinstance(message, RateLimitNotice)


# Older saved runs hold plain text, so match only the wording this app wrote for a 429.
_SAVED_RATE_LIMIT = re.compile(
    r"\(HTTP 429\)|rate-limited this search|SEEK is temporarily rate-limited"
)


def saved_rate_limit(text):
    """Whether a message stored in a saved run is a rate-limit note (hidden from the page)."""
    return bool(_SAVED_RATE_LIMIT.search(str(text)))
