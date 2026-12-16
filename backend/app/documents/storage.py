"""Provider-independent private document storage, content validation, and scanning interface."""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path
import re
import tempfile
from typing import Protocol
import uuid

from app.authn.config import is_production_env
from app.errors import Conflict, InvalidInput

_log = logging.getLogger("app.documents.storage")


def _is_junction(path: Path) -> bool:
    """Windows directory junctions are reparse points that resolve() follows like links."""
    check = getattr(os.path, "isjunction", None)
    return bool(check and check(path))


class ScanningUnavailable(Conflict):
    """Required malware scanning is unavailable in a strict environment (fail-closed)."""


DEFAULT_MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MiB development/verification default

ALLOWED_MEDIA_SIGNATURES: dict[str, tuple[bytes, ...] | None] = {
    "application/pdf": (b"%PDF-",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "text/plain": None,
}

_OPAQUE_KEY_RE = re.compile(r"^[0-9]+/[0-9a-f]{32}$")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")


class StorageBackend(Protocol):
    def put_object(self, key: str, data: bytes) -> int: ...
    def get_object(self, key: str) -> bytes: ...
    def delete_object(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...


class MalwareScanner(Protocol):
    def scan(self, data: bytes, media_type: str) -> str: ...


class UnscannedStubScanner:
    """Explicit stub scanner when no malware engine is configured; never claims CLEAN."""

    def scan(self, data: bytes, media_type: str) -> str:
        return "UNSCANNED"


class LocalTempStorageBackend:
    """Private local filesystem adapter for development and disposable verification ONLY."""

    def __init__(self, root_dir: Path) -> None:
        self._root = root_dir.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root_dir(self) -> Path:
        return self._root

    def _safe_path(self, key: str) -> Path:
        if "\x00" in key or "\\" in key or ".." in key or key.startswith("/"):
            raise InvalidInput("Invalid storage key.")
        if not _OPAQUE_KEY_RE.fullmatch(key):
            raise InvalidInput("Storage key must be an opaque generated identifier.")
        # Inspect the *unresolved* components first: Path.resolve() follows links, so a
        # symlink check made after resolution can never fire (F-36).
        raw = self._root / key
        for component in (raw.parent, raw):
            if os.path.islink(component) or _is_junction(component):
                raise InvalidInput("Symbolic links are not permitted in document storage.")
        candidate = raw.resolve()
        try:
            candidate.relative_to(self._root)
        except ValueError as err:
            raise InvalidInput("Storage key escapes storage root.") from err
        return candidate

    def put_object(self, key: str, data: bytes) -> int:
        target = self._safe_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.parent.is_symlink():
            raise InvalidInput("Symbolic links are not permitted in document storage.")
        if target.exists():
            raise Conflict("Storage object already exists for this opaque key.")
        fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".tmp_")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp_name, target)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return len(data)

    def get_object(self, key: str) -> bytes:
        target = self._safe_path(key)
        if not target.is_file():
            # A database record without its stored bytes is a storage-integrity fault,
            # not a missing resource: report it as an identifiable recovery condition.
            _log.error("document_storage_missing_object key=%s", key)
            raise Conflict("Stored document content is unavailable; storage recovery is required.")
        return target.read_bytes()

    def delete_object(self, key: str) -> None:
        target = self._safe_path(key)
        if target.exists():
            target.unlink()

    def exists(self, key: str) -> bool:
        target = self._safe_path(key)
        return target.is_file()


_STORAGE_BACKEND: StorageBackend | None = None
_MALWARE_SCANNER: MalwareScanner = UnscannedStubScanner()


def configure_storage_backend(backend: StorageBackend | None) -> None:
    global _STORAGE_BACKEND
    _STORAGE_BACKEND = backend


def get_storage_backend() -> StorageBackend:
    global _STORAGE_BACKEND
    if _STORAGE_BACKEND is not None:
        return _STORAGE_BACKEND
    if is_production_env():
        raise RuntimeError("Production document storage provider is not configured (fail-closed).")
    default_dir = Path(tempfile.gettempdir()) / "school_erp_dev_docs"
    _STORAGE_BACKEND = LocalTempStorageBackend(default_dir)
    return _STORAGE_BACKEND


def configure_malware_scanner(scanner: MalwareScanner | None) -> None:
    """Install a scanner (tests and future provider adapters). ``None`` restores the stub."""
    global _MALWARE_SCANNER
    _MALWARE_SCANNER = scanner if scanner is not None else UnscannedStubScanner()


def scanning_is_enforced() -> bool:
    """Strict environments (production/staging) must never accept content that only the
    stub scanner saw: the stub provides no malware protection (F-24, P-7)."""
    return is_production_env()


def get_malware_scanner() -> MalwareScanner:
    if scanning_is_enforced() and isinstance(_MALWARE_SCANNER, UnscannedStubScanner):
        raise ScanningUnavailable(
            "Document malware scanning is not configured; uploads are refused (fail-closed)."
        )
    return _MALWARE_SCANNER


def require_consumable_version(scan_status: str, *, purpose: str) -> None:
    """The single scan gate for every consumption path (download, evidence link, logo,
    verification). REJECTED content is never consumable. In strict environments only
    CLEAN content is consumable, so UNSCANNED content is never treated as safe."""
    if scan_status == "REJECTED":
        raise Conflict(f"Rejected document versions cannot be used for {purpose}.")
    if scanning_is_enforced() and scan_status != "CLEAN":
        raise ScanningUnavailable(
            f"Unscanned document versions cannot be used for {purpose} (fail-closed)."
        )


def track_new_object(session, storage: StorageBackend, key: str) -> None:
    """Remove a newly written object if the surrounding database transaction rolls back,
    including a commit failure after the service returned (F-36). Only objects created in
    this transaction are registered, so compensation never touches historical files."""
    from sqlalchemy import event

    pending: list[str] = session.info.setdefault("_new_storage_keys", [])
    pending.append(key)
    if session.info.get("_storage_hooks"):
        return
    session.info["_storage_hooks"] = True

    def _committed(sess) -> None:
        sess.info.get("_new_storage_keys", []).clear()

    def _rolled_back(sess) -> None:
        keys = list(sess.info.get("_new_storage_keys", []))
        sess.info.get("_new_storage_keys", []).clear()
        for orphan in keys:
            compensate_object(storage, orphan)

    event.listen(session, "after_commit", _committed)
    event.listen(session, "after_rollback", _rolled_back)


def compensate_object(storage: StorageBackend, key: str) -> bool:
    """Delete one orphaned object. A failure is logged as an identifiable recovery
    condition rather than silently swallowed."""
    try:
        storage.delete_object(key)
        return True
    except Exception:  # noqa: BLE001 - logged for operator recovery
        _log.exception("document_storage_orphan key=%s requires manual cleanup", key)
        return False


def generate_opaque_storage_key(organization_id: int) -> str:
    return f"{organization_id}/{uuid.uuid4().hex}"


def sanitize_display_filename(filename: str) -> str:
    if "\x00" in filename:
        raise InvalidInput("Filename contains invalid null bytes.")
    # Reject traversal segments if caller attempts path-like names; extract safe basename.
    base = filename.replace("\\", "/").split("/")[-1].strip()
    if not base or base in (".", ".."):
        raise InvalidInput("A valid filename is required.")
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip(" .")
    if not cleaned:
        cleaned = "document"
    return cleaned[:160]


def validate_upload_content(
    filename: str,
    declared_media_type: str,
    data: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
) -> tuple[str, str, str]:
    """Validate file bytes against allowlist, magic signatures, and size limit.

    Returns ``(safe_display_filename, validated_media_type, sha256_hex)``.
    """
    if not data:
        raise InvalidInput("Uploaded file must not be empty.")
    if len(data) > max_bytes:
        raise InvalidInput(f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes.")
    media = declared_media_type.split(";", 1)[0].strip().lower()
    if media not in ALLOWED_MEDIA_SIGNATURES:
        raise InvalidInput(f"Unsupported media_type: {media}.")
    sigs = ALLOWED_MEDIA_SIGNATURES[media]
    if sigs is not None:
        if not any(data.startswith(sig) for sig in sigs):
            raise InvalidInput("File content does not match declared media_type.")
    else:
        # text/plain: valid UTF-8, no null bytes, and reject active HTML/SVG payloads.
        if b"\x00" in data:
            raise InvalidInput("Invalid binary content for text/plain.")
        try:
            decoded = data.decode("utf-8")
        except UnicodeDecodeError as err:
            raise InvalidInput("text/plain must be valid UTF-8.") from err
        lowered = decoded.lstrip().lower()
        if lowered.startswith(("<svg", "<html", "<!doctype html", "<script")):
            raise InvalidInput("Active markup content is not permitted.")

    safe_name = sanitize_display_filename(filename)
    sha256_hex = hashlib.sha256(data).hexdigest()
    return safe_name, media, sha256_hex
