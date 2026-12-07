"""Direct SEEK AU collector using the search/detail approach documented by SeekSpider.

Independent implementation; no upstream code, database or AI pipeline is imported.
"""

from backend.observability import stage
from backend.search.ingestion.board_cooldown import RateLimitNotice
import json
import re
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

from bs4 import BeautifulSoup

# Shared by every SEEK request in this process, so requests go one at a time:
_LOCK = threading.Lock()
_NEXT_REQUEST = 0.0  # Earliest time the next request may be sent (1 s apart).
_COOLDOWN = 0.0  # After a 403/429, no requests until this time.
_COOLDOWN_STATUS = 429  # Which of the two started the cooldown, for the message.


class SeekError(RuntimeError):
    """A SEEK problem with a message that is safe to show the user."""

    def __init__(self, message, rate_limited=False):
        super().__init__(message)
        # True only for a confirmed HTTP 429, so callers need not parse the text.
        self.rate_limited = rate_limited


def _supported_url(url):
    """Whether `url` is a plain https link to SEEK itself (no other site, port or login)."""
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and parsed.hostname in {"www.seek.com.au", "au.seek.com"}
            and parsed.port in (None, 443)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


class _SeekRedirectHandler(HTTPRedirectHandler):
    """Follows redirects only when they stay on SEEK."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _supported_url(newurl):
            raise SeekError("SEEK redirected to an unsupported page.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def urlopen(request, timeout):
    """Open a request with the SEEK-only redirect rule (tests replace this function)."""
    return build_opener(_SeekRedirectHandler()).open(request, timeout=timeout)


def _request(url, cancelled):
    """GET `url` from SEEK and return the text; None if cancelled while waiting.

    Requests are sent one at a time, at least 1 s apart, and not at all during a
    cooldown after SEEK refused one. Every failure becomes a SeekError.
    """
    global _NEXT_REQUEST, _COOLDOWN, _COOLDOWN_STATUS
    if not _supported_url(url):
        raise SeekError("SEEK redirected to an unsupported page.")
    # Wait for our turn, checking for a cancel every 0.1 s.
    while not _LOCK.acquire(timeout=0.1):
        if cancelled():
            return None
    try:
        # Still in a cooldown: fail at once without contacting SEEK.
        if time.monotonic() < _COOLDOWN:
            if _COOLDOWN_STATUS == 429:
                raise SeekError(
                    "SEEK is temporarily rate-limited. Retry later.", rate_limited=True
                )
            raise SeekError("SEEK is temporarily blocking requests. Retry later.")
        # Keep requests at least 1 s apart.
        while time.monotonic() < _NEXT_REQUEST:
            if cancelled():
                return None
            time.sleep(0.1)
        if cancelled():
            return None
        try:
            request = Request(
                url,
                headers={
                    "User-Agent": "CareerTracker/1.0",
                    "Accept": "application/json,text/html",
                },
            )
            with urlopen(request, timeout=30) as response:
                if not _supported_url(response.url):
                    raise SeekError("SEEK redirected to an unsupported page.")
                # Read one byte past 5 MB to tell "exactly 5 MB" from "too big".
                payload = response.read(5 * 1024 * 1024 + 1)
                if len(payload) > 5 * 1024 * 1024:
                    raise SeekError("SEEK response exceeded the supported size.")
                return payload.decode("utf-8")
        except HTTPError as exc:
            # Refused (403) or rate-limited (429): pause all SEEK requests for as long
            # as SEEK asks (Retry-After), between 1 minute and 1 day; 5 minutes if unsaid.
            if exc.code in (403, 429):
                try:
                    delay = float(exc.headers.get("Retry-After", "300"))
                except (ValueError, TypeError, AttributeError):
                    delay = 300
                _COOLDOWN = time.monotonic() + min(86400, max(60, delay))
                _COOLDOWN_STATUS = exc.code
                if exc.code == 429:
                    raise SeekError(
                        "SEEK rate-limited the request (HTTP 429). Retry later.",
                        rate_limited=True,
                    ) from None
                raise SeekError(
                    "SEEK blocked the request (HTTP 403). Retry later."
                ) from None
            raise SeekError("SEEK request failed. Retry later.") from None
        except SeekError:
            raise
        except Exception:
            raise SeekError(
                "SEEK could not be reached or returned an unreadable response."
            ) from None
        finally:
            _NEXT_REQUEST = time.monotonic() + 1
    finally:
        _LOCK.release()


def formatted_description(element):
    """Preserve source block structure as safe text understood by JobDescription."""
    from bs4 import NavigableString

    def render(node):
        """Text for one HTML node and everything inside it, walking the tree."""
        # Plain text, with runs of whitespace collapsed.
        if isinstance(node, NavigableString):
            return re.sub(r"\s+", " ", str(node))
        if node.name in {"script", "style", "noscript"}:
            return ""
        if node.name == "br":
            return "\n"
        # Lists become "- item" lines, or "1. item" for numbered lists.
        if node.name in {"ul", "ol"}:
            lines = []
            try:
                start = int(node.get("start", 1))
            except (TypeError, ValueError):
                start = 1
            for index, child in enumerate(node.find_all("li", recursive=False)):
                content = "".join(render(part) for part in child.children).strip()
                prefix = f"{start + index}. " if node.name == "ol" else "- "
                lines.append(prefix + content)
            return "\n\n" + "\n".join(lines) + "\n\n"
        content = "".join(render(child) for child in node.children)
        # Headings become "## Heading"; paragraphs and blocks are separated by a blank line.
        if node.name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            return "\n\n## " + re.sub(r"\s+", " ", content).strip() + "\n\n"
        if node.name in {"p", "div", "section", "article"}:
            # SEEK often represents section headings as a bold-only paragraph.
            bold = node.find(["strong", "b"], recursive=False)
            if bold and node.get_text(strip=True) == bold.get_text(strip=True):
                return "\n\n## " + content.strip() + "\n\n"
            return "\n\n" + content.strip() + "\n\n"
        return content

    # Trim spaces around line breaks and allow at most one blank line in a row.
    text = render(element)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def description(html):
    """The job description from a SEEK job page, or "" if none is found."""
    # Usually in the visible job-details block.
    soup = BeautifulSoup(html, "html.parser")
    element = soup.select_one('[data-automation="jobAdDetails"]')
    if element:
        return formatted_description(element)
    # Otherwise in the page's structured data (JSON-LD), possibly nested in an @graph list.
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or script.get_text())
        except (ValueError, TypeError):
            continue
        queue = data if isinstance(data, list) else [data]
        for item in queue:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("@graph"), list):
                queue.extend(item["@graph"])
            if item.get("@type") == "JobPosting" and isinstance(
                item.get("description"), str
            ):
                return formatted_description(
                    BeautifulSoup(item["description"], "html.parser")
                )
    return ""


@stage("seek.collect")
def collect(
    query,
    location,
    limit=50,
    days=30,
    remote=False,
    should_cancel=None,
    on_error=None,
    *,
    start_page=1,
    page_limit=20,
    fetch_description=True,
):
    """Search SEEK page by page (20 per page, up to page 20) and return up to `limit` jobs.

    With fetch_description, each job's page is also opened for its description.
    Errors go to `on_error` (keeping the jobs found so far) or are raised.
    """
    cancelled = should_cancel or (lambda: False)
    jobs, seen = [], set()
    try:
        for page in range(start_page, min(21, start_page + page_limit)):
            if cancelled() or len(jobs) >= limit:
                break
            # Ask SEEK's search API for one page of results.
            params = {
                "siteKey": "AU-Main",
                "sourcesystem": "houston",
                "keywords": query,
                "where": location,
                "page": page,
                "pageSize": 20,
                "locale": "en-AU",
            }
            if days:
                params["daterange"] = days
            raw = _request(
                "https://au.seek.com/api/jobsearch/v5/search?" + urlencode(params),
                cancelled,
            )
            if raw is None or cancelled():
                break
            # An unexpected reply usually means SEEK changed its API or blocked us.
            try:
                data = json.loads(raw)
                rows = data["data"]
                if not isinstance(rows, list):
                    raise ValueError()
            except (ValueError, KeyError, TypeError):
                raise SeekError(
                    "SEEK search response changed or access was blocked."
                ) from None
            if not rows:
                break
            new_ids = 0
            for row in rows:
                if cancelled() or len(jobs) >= limit:
                    break
                # Skip rows without a numeric id, and jobs already seen on earlier pages.
                job_id = str(row.get("id", ""))
                if not job_id.isdigit() or job_id in seen:
                    continue
                seen.add(job_id)
                new_ids += 1
                url = "https://au.seek.com/job/" + job_id
                text = ""
                if fetch_description:
                    html = _request(url, cancelled)
                    if html is None or cancelled():
                        break
                    text = description(html)
                    if not text:
                        raise SeekError(
                            "SEEK job descriptions were unavailable. Results may be incomplete."
                        )
                # Join the location labels; for a remote search, skip jobs that never
                # mention "remote" (only checkable once the description is read).
                places = row.get("locations") or []
                place = ", ".join(
                    p.get("label", "") for p in places if isinstance(p, dict)
                )
                if (
                    fetch_description
                    and remote
                    and "remote" not in (place + " " + text).lower()
                ):
                    continue
                jobs.append(
                    {
                        "title": row.get("title") or "Unknown Title",
                        "company": (row.get("advertiser") or {}).get("description")
                        or "Unknown Company",
                        "location": place,
                        "description": text,
                        "url": url,
                        "source_platform": "seek",
                        "posted_at": row.get("listingDate") or "",
                        "company_logo": "",
                    }
                )
            # Stop when a page brings nothing new or every result has been seen.
            if not new_ids:
                break
            total = data.get("totalCount")
            if isinstance(total, int) and len(seen) >= total:
                break
    except Exception as exc:
        # Use SeekError's own safe message (marked as a rate limit when it is one);
        # any other error gets a general message so no internal detail leaks.
        message = (
            (RateLimitNotice if exc.rate_limited else str)(str(exc))
            if isinstance(exc, SeekError)
            else "SEEK returned an unsupported response. Results may be incomplete."
        )
        if on_error:
            on_error(message)
        else:
            raise SeekError(message) from None
    return jobs
