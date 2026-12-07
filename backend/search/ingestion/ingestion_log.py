"""Bounded record of postings dropped during ingestion; reasons, never fit judgments."""

from contextlib import contextmanager
import contextvars
import hashlib
import json
import os
import time
import uuid

# Per-stage caps keep run files small; counts stay exact beyond the caps.
CAPS = {"filter": 120, "description": 60, "budget": 60, "deduplicate": 50}
DESCRIPTION_LIMIT = 6000
# Stages that can remove a posting that would otherwise reach ranking.
LOSS_STAGES = {"filter", "description", "budget"}
# The log being recorded right now, if any. The module-level helpers below write to it,
# so code deep in collection can record drops without being passed the log.
_current = contextvars.ContextVar("ingestion_log", default=None)


def _identity(job):
    """A stable key for a posting (imported late to avoid a circular import)."""
    from backend.search.ingestion.collection import _job_key

    return _job_key(job)


class IngestionLog:
    """What one search collected per board, and which postings it dropped and why."""

    def __init__(self):
        self.collected = {}  # Board -> number of postings collected.
        self.counts = {}  # "stage|reason|board" -> number dropped.
        self.dropped = []  # Details of dropped postings, up to the CAPS per stage.
        self.omitted = 0  # Drops counted but not detailed because a cap was reached.
        self.cached = False  # True when the postings came from the collection cache.
        self._seen = set()  # Postings already detailed, so each appears once.
        # Distinct postings skipped because they are already in the results.
        self.workspace = set()

    def add_collected(self, board, count):
        self.collected[board] = self.collected.get(board, 0) + count

    def drop(self, job, stage, reason, duplicate_of=None):
        """Record that `job` was removed at `stage` for `reason`."""
        # Always count the drop, even when its details are not kept.
        board = job.get("source_platform") or job.get("source") or "unknown"
        key = f"{stage}|{reason}|{board}"
        self.counts[key] = self.counts.get(key, 0) + 1
        identity = _identity(job)
        if reason == "already in this workspace":
            self.workspace.add(identity)
        # Jobs already in the workspace are not losses; count them only.
        if reason == "already in this workspace" or identity in self._seen:
            return
        self._seen.add(identity)
        # This stage already has its maximum of detailed rows: just count it as omitted.
        if sum(row["stage"] == stage for row in self.dropped) >= CAPS.get(stage, 0):
            self.omitted += 1
            return
        # Keep the posting's details (description shortened) for the drop report.
        self.dropped.append(
            dict(
                id="dropped-" + hashlib.sha256(identity.encode()).hexdigest()[:24],
                title=str(job.get("title", "")),
                company=str(job.get("company", "")),
                location=str(job.get("location", "")),
                url=str(job.get("url", "")),
                board=board,
                posted_at=str(job.get("posted_at") or ""),
                stage=stage,
                reason=reason,
                description=str(job.get("description", ""))[:DESCRIPTION_LIMIT],
                duplicate_of=duplicate_of,
            )
        )

    def to_dict(self, kept):
        """The log as JSON-ready data; `kept` is how many postings survived."""
        return dict(
            recorded_at=time.time(),
            cached=self.cached,
            collected=self.collected,
            kept=kept,
            counts=[
                dict(stage=stage, reason=reason, board=board, count=count)
                for key, count in sorted(self.counts.items())
                for stage, reason, board in [key.split("|", 2)]
            ],
            omitted=self.omitted,
            dropped=self.dropped,
        )


@contextmanager
def recording(log):
    """`with recording(log):` makes `log` the current log until the block ends."""
    token = _current.set(log)
    try:
        yield log
    finally:
        _current.reset(token)


def active():
    """Whether a log is being recorded right now."""
    return _current.get() is not None


# The helpers below do nothing when no log is being recorded (e.g. CLI searches).


def drop(job, stage, reason, duplicate_of=None):
    """Record a dropped posting in the current log."""
    log = _current.get()
    if log is not None:
        log.drop(job, stage, reason, duplicate_of)


def collected(board, count):
    """Add to the current log's collected count for `board`."""
    log = _current.get()
    if log is not None:
        log.add_collected(board, count)


def mark_cached():
    """Note in the current log that the postings came from the cache."""
    log = _current.get()
    if log is not None:
        log.cached = True


def record_duplicates(jobs, kept, known=(), workspace=()):
    """Record jobs removed by deduplication, naming the posting each one matched."""
    log = _current.get()
    if log is None:
        return
    from backend.search.ingestion.collection import _job_key, deduplicate_jobs, same_job_on_two_boards

    # Compare objects by identity (id), since two duplicate postings can be equal dicts.
    kept_ids = {id(job) for job in kept}
    workspace_ids = {id(job) for job in workspace}
    # Postings a removed one may have matched: those kept now, plus those seen before.
    others = list(kept) + list(known)
    # Company, title and location, lower-cased with single spaces.
    normalize = lambda job: tuple(
        " ".join(str(job.get(field, "")).casefold().split())
        for field in ("company", "title", "location")
    )
    for job in jobs:
        if id(job) in kept_ids:
            continue
        # Find which posting this one duplicated, checking the strongest evidence first.
        key, identity = _job_key(job), normalize(job)
        match, method = None, ""
        for other in others:
            if other is job:
                continue
            if _job_key(other) == key:
                match, method = other, "same link"
                break
            if same_job_on_two_boards(job, other):
                match, method = other, "same company, title and city on another board"
                break
            # Other merges require the same employer, title and location.
            if (
                normalize(other) == identity
                and len(deduplicate_jobs([other, job])) == 1
            ):
                match, method = other, "same title, company and location; near-identical description"
                break
        # A match already in the results isn't a loss, so it gets its own reason.
        if match is not None and id(match) in workspace_ids:
            log.drop(job, "deduplicate", "already in this workspace")
            continue
        log.drop(job, "deduplicate", "duplicate posting", duplicate_of=match and matched(match, method))


def matched(match, method):
    """Describe the kept posting a removed duplicate matched."""
    return dict(
        title=str(match.get("title", "")),
        company=str(match.get("company", "")),
        url=str(match.get("url", "")),
        board=match.get("source_platform") or "unknown",
        description=str(match.get("description", ""))[:DESCRIPTION_LIMIT],
        method=method,
    )


def save(run_dir, log, kept, search):
    """Append this search's ingestion record to the run's ingestion file."""
    path = run_dir / "ingestion.json"
    # Start from the existing file; a missing or damaged one starts a new list.
    try:
        data = json.loads(path.read_text()) if path.is_file() else {"searches": []}
    except (OSError, ValueError):
        data = {"searches": []}
    data["searches"].append({**log.to_dict(kept), "search": search})
    # Write a private (owner-only) temporary file, then swap it in, so readers
    # never see a half-written file.
    temporary = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        with os.fdopen(
            os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
        ) as stream:
            json.dump(data, stream, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load(run_dir):
    """The run's ingestion record, or None when there is none or it can't be read."""
    path = run_dir / "ingestion.json"
    try:
        return json.loads(path.read_text()) if path.is_file() else None
    except (OSError, ValueError):
        return None
