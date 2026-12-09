"""Persistent, explicitly saved profiles, independent of temporary search runs."""

import shutil
import json
import threading
import time
import uuid
from pathlib import Path
from fastapi import HTTPException
from fastapi.responses import FileResponse
from backend.paths import STORAGE_DIR
from backend.schemas.resume import ResumeProfile
from backend import owners

# Each saved profile is storage/data/profiles/<id>.json, plus a storage/data/profiles/<id>/
# folder for its files (resume.pdf, resume_context.txt, cached evaluations).
PROFILES_DIR = STORAGE_DIR / "data" / "profiles"

# One lock for all profile reads and writes, so two requests never edit the same file at once.
# Reentrant because functions holding it call read_profile, which takes it again.
LOCK = threading.RLock()

# Validate editable profile fields separately from storage metadata.
from backend.schemas.saved_profiles import SavedProfileInput 

# Add persisted identity, timestamps, and attachment availability to a saved profile.
from backend.schemas.saved_profiles import SavedProfile  

# Validate the opaque profile identifier before constructing a storage path.
def profile_path(profile_id: str) -> Path:
    # Only accept a 32-character hex id, so a request can't use "../" to reach other files.
    if len(profile_id) != 32 or any(c not in "0123456789abcdef" for c in profile_id):
        raise HTTPException(404, "Profile not found.")
    return PROFILES_DIR / f"{profile_id}.json"


# Load and validate saved profile data while holding the profile storage lock.
def read_profile(profile_id: str):
    path = profile_path(profile_id)
    with LOCK:
        if not path.is_file():
            raise HTTPException(404, "Profile not found.")
        # Parse through the schema so older files get defaults for fields added later.
        raw = json.loads(path.read_text(encoding="utf-8"))
        # The owner hash is kept for access checks; response models leave it out.
        return dict(SavedProfile.model_validate(raw).model_dump(), owner=raw.get("owner"))

# Atomically replace profile metadata and refresh the saved resume context when available.
def write_profile(data):
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    path = profile_path(data["id"])
    # Write to a temporary file, then swap it in, so a crash never leaves half a file.
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary.replace(path)
    # Keep the plain-text resume summary in step with the edited profile.
    if data.get("resume_available"):
        from backend.cli import profile_to_context

        (path.with_suffix("") / "resume_context.txt").write_text(
            profile_to_context(ResumeProfile.model_validate(data["profile"])),
            encoding="utf-8",
        )
    return data


# Return saved profiles in most recently updated order for the profile picker.
def list_profiles():
    with LOCK:
        return sorted(
            [
                profile
                for profile in map(read_profile, (p.stem for p in PROFILES_DIR.glob("*.json")))
                if owners.allowed(profile["owner"])
            ],
            key=lambda item: item["updated_at"],
            reverse=True,
        )


# Persist an independent profile, copying the source PDF when a source run is supplied.
def create_profile(body: SavedProfileInput):
    with LOCK:
        # Start from the user's input and add the stored fields: id and timestamps.
        now = time.time()
        profile_id = uuid.uuid4().hex
        data = dict(
            body.model_dump(),
            id=profile_id,
            owner=owners.current(),
            created_at=now,
            updated_at=now,
            resume_available=False,
        )
        if body.source_run_id:
            from backend import runs

            # Protect the source run while copying its PDF and linking the saved profile.
            # Run deletion using this lock must wait until that work has finished.
            with runs.RUNS_LOCK:
                # Only the browser that owns the search may copy its resume.
                if not owners.allowed(runs.RUNS.get(body.source_run_id, {}).get("owner")):
                    raise HTTPException(404, owners.NOT_AVAILABLE)
                # Saving is the other point where an upload is written to disk.
                runs.commit_upload(body.source_run_id)
                # The profile needs the original PDF; refuse rather than save it without one.
                source = runs.RUNS_DIR / body.source_run_id / "resume.pdf"
                if not source.is_file():
                    raise HTTPException(
                        409,
                        "The original resume is unavailable. Upload it again to save a complete resume workspace.",
                    )
                destination = profile_path(profile_id).with_suffix("")
                destination.mkdir(parents=True)
                try:
                    # Copy the PDF and write its text summary into the profile's own folder.
                    shutil.copy2(source, destination / "resume.pdf")
                    from backend.cli import profile_to_context

                    (destination / "resume_context.txt").write_text(
                        profile_to_context(body.profile), encoding="utf-8"
                    )
                    data["resume_available"] = True
                    # Bring over cached job assessments so the same jobs aren't paid for twice.
                    cached = runs.RUNS_DIR / body.source_run_id / "evaluations"
                    if cached.is_dir():
                        shutil.copytree(
                            cached, destination / "evaluations", dirs_exist_ok=True
                        )
                    # Keep the user's saved/applied/dismissed flags from that search.
                    source_run = runs.RUNS.get(body.source_run_id, {})
                    data["job_actions"] = source_run.get("job_actions", {})
                    data["dismissal_feedback"] = source_run.get("dismissal_feedback", {})
                    saved = write_profile(data)
                    # Link the search to its new saved profile.
                    if body.source_run_id in runs.RUNS:
                        runs.RUNS[body.source_run_id].update(
                            saved_profile_id=profile_id, saved_profile_name=body.name
                        )
                        runs.persist_run(body.source_run_id)
                    return saved
                except Exception:
                    # Remove the half-made folder so a failed save leaves nothing behind.
                    shutil.rmtree(destination, ignore_errors=True)
                    raise
        # No source search: save the profile on its own, without a PDF.
        return write_profile(data)


# Keep the original resume attachment and creation date when saving profile edits.
def update_profile(profile_id: str, body: SavedProfileInput):
    with LOCK:
        previous = read_profile(profile_id)
        # The user's edits replace the editable fields; everything below is carried over.
        return write_profile(
            dict(
                body.model_dump(),
                job_actions=previous.get("job_actions", {}),
                dismissal_feedback=previous.get("dismissal_feedback", {}),
                source_run_id=previous.get("source_run_id"),
                resume_available=previous["resume_available"],
                id=profile_id,
                owner=previous["owner"],
                created_at=previous["created_at"],
                updated_at=time.time(),
            )
        )


# Remove this saved profile and its attachment without deleting search runs.
def delete_profile(profile_id: str):
    with LOCK:
        read_profile(profile_id)  # Raises 404 if it doesn't exist.
        # Delete the profile file, then its folder of attachments.
        profile_path(profile_id).unlink()
        shutil.rmtree(profile_path(profile_id).with_suffix(""), ignore_errors=True)
    return {"deleted": True}


# Serve the saved PDF only when its independent attachment still exists.
def download_resume(profile_id: str):
    read_profile(profile_id)  # Raises 404 if it doesn't exist.
    path = profile_path(profile_id).with_suffix("") / "resume.pdf"
    # Profiles saved before PDFs were kept have no file to send.
    if not path.is_file():
        raise HTTPException(404, "This older saved profile has no original resume.")
    return FileResponse(path, filename="resume.pdf", media_type="application/pdf")


# Copy an available saved PDF into a new search workspace.
def restore_resume(profile_id: str, destination: Path):
    with LOCK:
        saved = read_profile(profile_id)
        source = profile_path(profile_id).with_suffix("") / "resume.pdf"
        # Older profiles have no PDF and need nothing copied.
        if saved["resume_available"]:
            # The profile says a PDF exists but the file is gone: ask for a new upload.
            if not source.is_file():
                raise HTTPException(
                    409, "The saved resume file is missing. Upload the resume again."
                )
            shutil.copy2(source, destination / "resume.pdf")
