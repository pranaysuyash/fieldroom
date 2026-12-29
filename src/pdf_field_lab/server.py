"""Local browser application for PDF target detection and editing."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import fitz
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pypdf import PdfReader
from pypdf.generic import (ArrayObject, DictionaryObject, FloatObject,
                           IndirectObject, NameObject, NullObject, NumberObject)

from datetime import datetime, timezone

from .analysis import analyze
from .config import positive_int_env
from .export_pdf import export_editable
from .extraction import (ENTITY_TYPES, EXTRACTION_SCHEMA, PRESET_NAMES, REVIEW_STATES,
                         build_export, extract_document, merge_reviews)
from . import labels_store, review_diff
from .fill_pdf import fill_editable
from .manifest import (ManifestValidationError, ReviewManifest, create_manifest,
                       validate_manifest)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BROWSER_ROOT = PROJECT_ROOT / "browser"
SESSION_ROOT = Path(tempfile.gettempdir()) / "pdf-field-lab-sessions"
SESSION_ROOT.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD_BYTES = positive_int_env("PDF_FIELD_LAB_MAX_UPLOAD_BYTES", 25 * 1024 * 1024)
MAX_PAGES = positive_int_env("PDF_FIELD_LAB_MAX_PAGES", 250)
MAX_TARGETS = positive_int_env("PDF_FIELD_LAB_MAX_TARGETS", 1000)
SESSION_TTL_SECONDS = positive_int_env("PDF_FIELD_LAB_SESSION_TTL_SECONDS", 3600)
# Sessions holding un-ingested human review work (candidates JSONL) survive
# the ordinary TTL: destroying reviewer output silently is worse than keeping
# derived bytes a while longer. The long cap still guarantees cleanup.
REVIEW_SESSION_TTL_SECONDS = positive_int_env(
    "PDF_FIELD_LAB_REVIEW_SESSION_TTL_SECONDS", 7 * 24 * 3600)


@dataclass
class Session:
    id: str
    display_filename: str
    directory: Path
    source: Path
    editable: Path
    report: Any
    manifest: ReviewManifest
    lock: threading.RLock
    created_at: float
    security: dict[str, str]
    extraction: dict[str, Any] | None = None
    extraction_reviews: dict[str, dict[str, Any]] | None = None
    extraction_preset: str | None = None
    extraction_family: str | None = None


SESSIONS: dict[str, Session] = {}
_AUDIT_PATH = SESSION_ROOT / "rejections.jsonl"
_audit_lock = threading.Lock()
app = FastAPI(title="PDF Field Lab", version="0.1.1")
app.mount("/assets", StaticFiles(directory=str(BROWSER_ROOT)), name="assets")


def _audit_event(record: dict[str, Any]) -> None:
    """Append one operator-visible governance event to the shared audit ledger.

    The ledger lives outside per-session directories so rejections survive the
    session cleanup that immediately follows them. It must never mask the
    operator-facing error, so write failures are swallowed by design.
    """
    entry = {"recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record}
    try:
        with _audit_lock, _AUDIT_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        pass


def _upload_reject(status: int, detail: str, kind: str = "upload-rejected",
                   filename: str | None = None) -> None:
    """Audit a session-creation rejection, then raise it."""
    _audit_event({
        "kind": kind,
        "status": status,
        "detail": detail[:300],
        "filename": filename,
    })
    raise HTTPException(status_code=status, detail=detail)


def _reviewer_identity() -> str:
    """Local operator attestation for review events.

    This is trace, not authentication: in a local-first single-operator tool
    the reviewer name is an explicit, recorded identity (env-configured), not
    a security boundary. Cryptographic reviewer signing is a separate decision.
    """
    return os.environ.get("PDF_FIELD_LAB_REVIEWER", "").strip() or "local-operator"


def _canonical_sha256(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _value_filled(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_value_filled(item) for item in value.values())
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def _required_condition_active(target: dict[str, Any], values: dict[str, Any],
                               by_id: dict[str, dict[str, Any]]) -> bool:
    """A required target must be filled unless its conditional_on points at an
    unfilled reference or at one whose value differs from the expected one.

    Grammar: "<target_id>=<expected value>", "<target_id>=!" for the inverse
    (active only while the reference is unfilled: the either/or language-pair
    case on Form-6), and a bare token for an opaque named condition, which
    stays enforced (conservative: a human resolves it).
    """
    condition = target.get("conditional_on")
    if not isinstance(condition, str) or "=" not in condition:
        return True
    ref_id, _, expected = condition.partition("=")
    ref_id = ref_id.strip()
    ref_value = values.get(ref_id)
    if expected.strip() == "!":
        return not _value_filled(ref_value)
    if not _value_filled(ref_value):
        return False
    expected = expected.strip()
    if not expected or expected == "*":
        return True
    if isinstance(ref_value, dict):
        return expected in ref_value
    return str(ref_value) == expected


class _StoredReport:
    """Wraps a persisted analysis payload so a restored session can serve
    reads without rerunning detection."""

    def __init__(self, payload: dict[str, Any]):
        self._payload = payload

    @property
    def input(self) -> Any:
        class _InputAdapter:
            def __init__(self, input_dict: dict[str, Any]):
                self.page_sizes = input_dict.get("page_sizes", [])
                self.pages = input_dict.get("pages", 0)
                self.native_fields = input_dict.get("native_fields", [])
        return _InputAdapter(self._payload.get("input", {}))

    @property
    def logical_fields(self) -> list[Any]:
        return self._payload.get("logical_fields", [])

    def as_dict(self) -> dict[str, Any]:
        return self._payload


def _load_session_from_dir(directory: Path) -> Session | None:
    """Rebuild a live Session from its persisted files (resume across restart)."""
    try:
        report_payload = json.loads((directory / "analysis.json").read_text(encoding="utf-8"))
        manifest_payload = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        meta = json.loads((directory / "session.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    try:
        manifest = validate_manifest(manifest_payload, report_payload["input"]["page_sizes"])
    except (ManifestValidationError, ValueError, KeyError):
        return None
    manifest.revision = int(manifest_payload.get("revision", 0))
    source = directory / "source.pdf"
    if not source.is_file():
        return None
    try:
        extraction = json.loads((directory / "extraction.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        extraction = None
    try:
        extraction_reviews = json.loads(
            (directory / "extraction-reviews.json").read_text(encoding="utf-8"))
        if not isinstance(extraction_reviews, dict):
            extraction_reviews = {}
    except (OSError, json.JSONDecodeError):
        extraction_reviews = {}
    session = Session(
        id=directory.name,
        display_filename=str(meta.get("filename") or "resumed.pdf"),
        directory=directory, source=source, editable=directory / "editable.pdf",
        report=_StoredReport(report_payload), manifest=manifest,
        lock=threading.RLock(), created_at=directory.stat().st_mtime,
        security={"qpdf": "restored-session", "malware_scanner": "restored-session",
                  "active_content": "checked-at-upload"},
        extraction=extraction, extraction_reviews=extraction_reviews,
        extraction_preset=meta.get("extraction_preset") or None,
        extraction_family=meta.get("extraction_family") or None,
    )
    return session


def _find_resumable_session(source_sha256: str) -> Session | None:
    """Find the live-or-restorable session for these exact source bytes and
    register it. Among matches, the most recently created session with the
    highest revision wins: that is the review the user was last inside."""
    best: Session | None = None
    best_key: tuple[float, int] | None = None
    if not SESSION_ROOT.is_dir():
        return None
    for directory in SESSION_ROOT.iterdir():
        if not directory.is_dir() or len(directory.name) != 32:
            continue
        meta_path = directory / "session.json"
        if not meta_path.is_file() or not (directory / "manifest.json").is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if meta.get("source_sha256") != source_sha256:
            continue
        session = SESSIONS.get(directory.name) or _load_session_from_dir(directory)
        if session is None:
            continue
        SESSIONS[session.id] = session
        try:
            created = directory.stat().st_mtime
        except OSError:
            created = 0.0
        key = (created, session.manifest.revision)
        if best_key is None or key > best_key:
            best, best_key = session, key
    return best


def _cleanup_expired_sessions() -> None:
    """Remove only app-owned, UUID-shaped session directories past their TTL.

    The TTL depends on what the session holds: a session with recorded review
    candidates carries un-ingested human work and gets the review TTL instead
    of the ordinary one.
    """
    now = time.time()
    for directory in SESSION_ROOT.iterdir():
        if not directory.is_dir() or len(directory.name) != 32:
            continue
        try:
            review_work = (directory / "review-candidates.jsonl").is_file()
            ttl = REVIEW_SESSION_TTL_SECONDS if review_work else SESSION_TTL_SECONDS
            if now - directory.stat().st_mtime > ttl:
                shutil.rmtree(directory)
                SESSIONS.pop(directory.name, None)
                _audit_event({
                    "kind": "session-expired",
                    "status": 200,
                    "detail": "session directory removed after TTL",
                    "session_id": directory.name,
                })
        except FileNotFoundError:
            continue


def _page_reference_set(reader: PdfReader) -> set[tuple[int, int]]:
    references: set[tuple[int, int]] = set()
    for page in reader.pages:
        reference = getattr(page, "indirect_reference", None)
        if isinstance(reference, IndirectObject):
            references.add((reference.idnum, reference.generation))
    return references


def _is_local_page_destination(node: Any, page_refs: set[tuple[int, int]]) -> bool:
    """True only for a direct array that points at a page in this document."""
    if not isinstance(node, ArrayObject) or not node or len(node) > 5:
        return False
    first = node[0]
    if not isinstance(first, IndirectObject) or (first.idnum, first.generation) not in page_refs:
        return False
    return all(isinstance(item, (NameObject, NumberObject, FloatObject, NullObject))
               for item in node[1:])


def _open_action_category(node: Any, page_refs: set[tuple[int, int]]) -> str | None:
    """Allow only local page-jump open actions; name the category otherwise.

    Allowed shapes: a direct destination array, or an action dictionary with
    /S /GoTo, an explicit direct local array /D, and no /Next chain. An
    indirect open action is resolved one level; indirect destinations are
    rejected without resolving them.
    """
    if isinstance(node, IndirectObject):
        try:
            node = node.get_object()
        except Exception:
            return "open-action"
        if not isinstance(node, (DictionaryObject, ArrayObject)):
            return "open-action"
    if isinstance(node, DictionaryObject):
        if str(node.get("/S")) == "/JavaScript" or node.get("/JS") is not None:
            return "javascript"
        keys = {str(key) for key in node.keys()}
        if "/Next" in keys or not keys <= {"/S", "/D", "/Type"}:
            return "open-action"
        if "/Type" in keys and str(node.get("/Type")) != "/Action":
            return "open-action"
        if not isinstance(node.get("/S"), NameObject) or str(node.get("/S")) != "/GoTo":
            return "open-action"
        return None if _is_local_page_destination(node.get("/D"), page_refs) else "open-action"
    if isinstance(node, ArrayObject):
        return None if _is_local_page_destination(node, page_refs) else "open-action"
    return "open-action"


def _active_content_report(path: Path) -> dict[str, bool]:
    """Detect executable or attached active content without executing anything.

    Categories (FFL-SEC-010 quarantine policy): document-level JavaScript,
    unsafe open actions, embedded files, and XFA. Local page-jump open actions
    are allowed. Detection only; nothing here runs or extracts the payload.
    """
    reader = PdfReader(str(path), strict=False)
    if reader.is_encrypted:
        return {}

    def _resolve(node: Any) -> Any:
        return node.get_object() if hasattr(node, "get_object") else node

    root = _resolve(reader.trailer.get("/Root")) or {}
    report: dict[str, bool] = {}
    open_action = root.get("/OpenAction")
    if open_action is not None:
        category = _open_action_category(open_action, _page_reference_set(reader))
        if category:
            report[category] = True
    names = _resolve(root.get("/Names"))
    if names is not None and names.get("/JavaScript") is not None:
        report["javascript"] = True
    if names is not None and names.get("/EmbeddedFiles") is not None:
        report["embedded-files"] = True
    acroform = _resolve(root.get("/AcroForm"))
    if acroform is not None and acroform.get("/XFA") is not None:
        report["xfa"] = True
    return report


def _structural_scan(path: Path) -> dict[str, str]:
    """Run bounded local file checks without claiming malware detection."""
    qpdf = shutil.which("qpdf")
    qpdf_status = "not-configured"
    if qpdf:
        try:
            completed = subprocess.run(
                [qpdf, "--check", str(path)], capture_output=True, text=True,
                timeout=15, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            _upload_reject(422, "PDF structural validation timed out", kind="structural-scan-failed")
        if completed.returncode != 0:
            _upload_reject(422, "PDF structural validation failed", kind="structural-scan-failed")
        qpdf_status = "passed"
    scanner = shutil.which("clamscan") or shutil.which("clamdscan")
    malware_status = "not-configured"
    if scanner:
        try:
            completed = subprocess.run(
                [scanner, "--no-summary", str(path)], capture_output=True, text=True,
                timeout=30, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            _upload_reject(422, "malware scanner timed out", kind="structural-scan-failed")
        if completed.returncode != 0:
            _upload_reject(422, "local malware scanner rejected the upload", kind="malware-rejected")
        malware_status = "passed"
    return {"qpdf": qpdf_status, "malware_scanner": malware_status}


def _session_or_404(session_id: str) -> Session:
    session = SESSIONS.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    if not session.directory.is_dir():
        # The OS temp cleaner can remove a live session behind the process's
        # back; a zombie in-memory session must fail explicitly, not 500.
        SESSIONS.pop(session_id, None)
        _audit_event({
            "kind": "session-storage-vanished",
            "status": 404,
            "detail": "session directory disappeared while session was live",
            "session_id": session_id,
        })
        raise HTTPException(status_code=404, detail="session storage expired")
    return session


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_sha256(manifest: ReviewManifest) -> str:
    payload = json.dumps(manifest.as_dict(), ensure_ascii=False,
                         sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _values_sha256(values: dict[str, Any]) -> str:
    payload = json.dumps(values, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _render_pages(source: Path, directory: Path) -> list[str]:
    page_urls: list[str] = []
    document = fitz.open(str(source))
    try:
        for page_number, page in enumerate(document, 1):
            pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            output = directory / f"page-{page_number}.png"
            pixmap.save(str(output))
            page_urls.append(f"/api/sessions/{{session_id}}/pages/{page_number}.png")
    finally:
        document.close()
    return page_urls


def _compute_extraction(session: Session) -> dict[str, Any]:
    """Run the extraction lane for the session's current preset and family."""
    try:
        rules = labels_store.family_rules(session.extraction_family) \
            if session.extraction_family else []
        return extract_document(
            session.source,
            source_sha256=_sha256(session.source),
            preset=session.extraction_preset,
            family=session.extraction_family,
            family_rules=rules,
        ).as_dict()
    except Exception as exc:
        return {
            "schema": EXTRACTION_SCHEMA,
            "source_sha256": _sha256(session.source),
            "values": [], "pages": [],
            "backend_status": {
                "extraction_lane": "failed",
                "preset": session.extraction_preset or "none",
                "family": session.extraction_family or "none",
            },
            "warnings": [f"Extraction failed: {type(exc).__name__}"],
            "preset": None,
            "family": session.extraction_family,
        }


def _persist_extraction(session: Session) -> None:
    try:
        (session.directory / "extraction.json").write_text(
            json.dumps(session.extraction or {}, indent=2) + "\n", encoding="utf-8")
        temp_path = session.directory / "extraction-reviews.json.tmp"
        temp_path.write_text(
            json.dumps(session.extraction_reviews or {}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        temp_path.replace(session.directory / "extraction-reviews.json")
    except OSError:
        pass


def _persist_session_meta(session: Session) -> None:
    meta = {
        "filename": session.display_filename,
        "source_sha256": _sha256(session.source),
        "extraction_preset": session.extraction_preset,
        "extraction_family": session.extraction_family,
    }
    try:
        temp_path = session.directory / "session.json.tmp"
        temp_path.write_text(json.dumps(meta, sort_keys=True) + "\n", encoding="utf-8")
        temp_path.replace(session.directory / "session.json")
    except OSError:
        pass


def _ensure_extraction(session: Session) -> dict[str, Any]:
    """Return the session's extraction payload, computing it once if missing.

    Sessions created before the extraction lane existed have no extraction.json;
    they are upgraded lazily from their immutable source file.
    """
    if session.extraction is None:
        session.extraction = _compute_extraction(session)
        try:
            (session.directory / "extraction.json").write_text(
                json.dumps(session.extraction, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass
    if session.extraction_reviews is None:
        try:
            loaded = json.loads(
                (session.directory / "extraction-reviews.json").read_text(encoding="utf-8"))
            session.extraction_reviews = loaded if isinstance(loaded, dict) else {}
        except (OSError, json.JSONDecodeError):
            session.extraction_reviews = {}
    return session.extraction


def _extraction_view(session: Session) -> dict[str, Any]:
    with session.lock:
        extraction = _ensure_extraction(session)
        return merge_reviews(extraction, session.extraction_reviews or {})


def _payload(session: Session) -> dict[str, Any]:
    report = session.report.as_dict()
    page_urls = [url.replace("{session_id}", session.id)
                 for url in _render_page_url_list(session.source)]
    return {
        "session_id": session.id,
        "filename": session.display_filename,
        "pages": [{"number": index + 1, "image_url": url}
                  for index, url in enumerate(page_urls)],
        "targets": session.manifest.targets,
        "manifest": session.manifest.as_dict(),
        "vector_candidates": report["vector_candidates"],
        "input": report["input"],
        "backend_status": report["backend_status"],
        "warnings": report["warnings"],
        "signature_observations": report["signature_observations"],
        "audit_log": report["audit_log"],
        "security": session.security,
        "extraction": _extraction_view(session),
        "extraction_preset": session.extraction_preset,
        "extraction_family": session.extraction_family,
    }


def _render_page_url_list(source: Path) -> list[str]:
    document = fitz.open(str(source))
    try:
        count = len(document)
    finally:
        document.close()
    return [f"/api/sessions/{{session_id}}/pages/{number}.png" for number in range(1, count + 1)]


# Startup sweep: sessions left by a previous process still expire on their
# TTL instead of surviving as unbounded temp residue.
_cleanup_expired_sessions()


@app.get("/", response_class=FileResponse)
def index() -> FileResponse:
    return FileResponse(BROWSER_ROOT / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    _cleanup_expired_sessions()
    return {"status": "ok", "service": "pdf-field-lab"}


@app.post("/api/sessions")
async def create_session(file: UploadFile = File(...), fresh: bool = False) -> dict[str, Any]:
    _cleanup_expired_sessions()
    filename = Path(file.filename or "upload.pdf").name
    if not filename.lower().endswith(".pdf"):
        _upload_reject(415, "upload a PDF file", filename=filename)
    data = bytearray()
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > MAX_UPLOAD_BYTES:
            _upload_reject(413, f"PDF exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB upload limit", filename=filename)
    if not data.startswith(b"%PDF"):
        _upload_reject(415, "file does not look like a PDF", filename=filename)
    source_sha256 = hashlib.sha256(bytes(data)).hexdigest()
    if not fresh:
        # Same bytes uploaded again: resume the existing review session instead
        # of forking a duplicate. ?fresh=true starts over deliberately.
        resumed = _find_resumable_session(source_sha256)
        if resumed is not None:
            payload = _payload(resumed)
            payload["resumed"] = True
            return payload
    session_id = uuid.uuid4().hex
    directory = SESSION_ROOT / session_id
    directory.mkdir(parents=True, exist_ok=False)
    # Keep the user-facing filename as metadata. A reserved source path avoids
    # collisions when someone uploads a file named editable.pdf or filled.pdf.
    source = directory / "source.pdf"
    source.write_bytes(bytes(data))
    (directory / "session.json").write_text(
        json.dumps({"filename": filename, "source_sha256": source_sha256,
                    "extraction_preset": None, "extraction_family": None}, sort_keys=True) + "\n",
        encoding="utf-8")
    try:
        security = _structural_scan(source)
        encrypted = False
        with fitz.open(str(source)) as document:
            encrypted = bool(document.needs_pass)
            if len(document) == 0:
                _upload_reject(422, "PDF has no pages", filename=filename)
            if len(document) > MAX_PAGES:
                _upload_reject(413, f"PDF exceeds the {MAX_PAGES}-page limit", filename=filename)
        if encrypted:
            _upload_reject(422, "PDF is password-protected; encrypted uploads are not accepted",
                           kind="upload-encrypted", filename=filename)
        active_content = _active_content_report(source)
        if active_content:
            _upload_reject(
                422,
                f"PDF quarantined: active content present ({', '.join(sorted(active_content))})",
                kind="upload-quarantined",
                filename=filename,
            )
        security["active_content"] = "none"
        report = analyze(source, run_cv=True, run_ocr=False)
        (directory / "analysis.json").write_text(
            json.dumps(report.as_dict(), indent=2) + "\n", encoding="utf-8")
        try:
            extraction_payload = extract_document(
                source, source_sha256=report.input.sha256).as_dict()
        except Exception as exc:
            extraction_payload = {
                "schema": EXTRACTION_SCHEMA,
                "source_sha256": report.input.sha256,
                "values": [], "pages": [],
                "backend_status": {"extraction_lane": "failed"},
                "warnings": [f"Extraction failed: {type(exc).__name__}"],
            }
        (directory / "extraction.json").write_text(
            json.dumps(extraction_payload, indent=2) + "\n", encoding="utf-8")
        editable = directory / "editable.pdf"
        export_editable(source, editable, report.logical_fields)
        _render_pages(source, directory)
    except Exception as exc:
        shutil.rmtree(directory, ignore_errors=True)
        if isinstance(exc, HTTPException):
            raise
        detail = f"could not analyze PDF: {exc}"
        _audit_event({"kind": "analysis-failed", "status": 422, "detail": detail[:300], "filename": filename})
        raise HTTPException(status_code=422, detail=detail) from exc
    manifest = create_manifest(report.logical_fields)
    manifest_path = directory / "manifest.json"
    manifest_path.write_text(json.dumps(manifest.as_dict(), indent=2) + "\n", encoding="utf-8")
    session = Session(
        id=session_id,
        display_filename=filename,
        directory=directory,
        source=source,
        editable=editable,
        report=report,
        manifest=manifest,
        lock=threading.RLock(),
        created_at=time.time(),
        security=security,
        extraction=extraction_payload,
        extraction_reviews={},
    )
    SESSIONS[session_id] = session
    return _payload(session)


@app.get("/api/sessions/{session_id}/manifest")
def get_manifest(session_id: str) -> dict[str, Any]:
    session = _session_or_404(session_id)
    with session.lock:
        return session.manifest.as_dict()


@app.put("/api/sessions/{session_id}/manifest")
async def update_manifest(session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    session = _session_or_404(session_id)
    reviewer = payload.get("reviewer")
    if reviewer is None:
        reviewer = _reviewer_identity()
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise HTTPException(status_code=422, detail="reviewer must be a non-empty string")
    reviewer = reviewer.strip()
    with session.lock:
        expected_revision = session.manifest.revision
        try:
            incoming_revision = int(payload.get("revision"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="manifest revision must be an integer") from exc
        if incoming_revision != expected_revision:
            raise HTTPException(status_code=409, detail={
                "message": "manifest changed; reload the latest review state",
                "manifest": session.manifest.as_dict(),
            })
        try:
            incoming = validate_manifest(payload, session.report.input.page_sizes,
                                         max_targets=MAX_TARGETS)
        except (ManifestValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        incoming.revision = expected_revision + 1
        previous_manifest = session.manifest.as_dict()
        previous_manifest_sha256 = _manifest_sha256(session.manifest)
        manifest_sha256 = _manifest_sha256(incoming)
        recorded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        source_sha256 = _sha256(session.source)
        candidates = review_diff.review_candidates(
            previous_manifest, incoming.as_dict(),
            source_sha256=source_sha256, session_id=session_id,
            reviewer=reviewer, recorded_at=recorded_at, manifest_sha256=manifest_sha256)
        if candidates:
            candidates_block = review_diff.candidates_to_jsonl(candidates)
            candidates_path = session.directory / "review-candidates.jsonl"
            with candidates_path.open("a", encoding="utf-8") as handle:
                handle.write(candidates_block)
            signals: dict[str, int] = {}
            for item in candidates:
                signal = item.get("signal")
                if signal:
                    signals[signal] = signals.get(signal, 0) + 1
            # Hash-bound review receipt (FFL-HQ-006): binds reviewer, time,
            # both revision states, and the exact candidate block. This is an
            # integrity chain, not a cryptographic signature.
            receipt: dict[str, Any] = {
                "session_id": session_id,
                "reviewer": reviewer,
                "recorded_at": recorded_at,
                "revision": incoming.revision,
                "previous_revision": expected_revision,
                "manifest_sha256": manifest_sha256,
                "previous_manifest_sha256": previous_manifest_sha256,
                "source_sha256": source_sha256,
                "event_count": len(candidates),
                "signals": signals,
                "candidates_sha256": hashlib.sha256(candidates_block.encode("utf-8")).hexdigest(),
            }
            receipt["receipt_sha256"] = _canonical_sha256(receipt)
            with (session.directory / "review-receipts.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n")
            (session.directory / "latest-review-receipt.json").write_text(
                json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        session.manifest = incoming
        temp_path = session.directory / "manifest.json.tmp"
        temp_path.write_text(json.dumps(incoming.as_dict(), indent=2) + "\n", encoding="utf-8")
        temp_path.replace(session.directory / "manifest.json")
        return incoming.as_dict()


@app.get("/api/sessions/{session_id}/review-receipts.jsonl")
def review_receipts(session_id: str) -> FileResponse:
    """Governed review-session receipts binding reviewer, time, and revision.

    A receipt is the hash-bound provenance a promoted label record cites as
    its review_receipt; it proves who reviewed what, when, against which
    manifest state. It is not accepted-label authority by itself.
    """

    session = _session_or_404(session_id)
    receipts_path = session.directory / "review-receipts.jsonl"
    if not receipts_path.is_file():
        raise HTTPException(status_code=404, detail="no review receipts recorded for this session")
    return FileResponse(receipts_path, media_type="application/x-ndjson",
                        filename=f"review-receipts-{session_id}.jsonl")


@app.get("/api/sessions/{session_id}/review-candidates.jsonl")
def review_candidates(session_id: str) -> FileResponse:
    """Governed export of review events as label-repository candidate JSONL.

    Candidates are review evidence for the canonical label builder; they are
    never accepted labels by themselves.
    """

    session = _session_or_404(session_id)
    candidates_path = session.directory / "review-candidates.jsonl"
    if not candidates_path.is_file():
        raise HTTPException(status_code=404, detail="no review candidates recorded for this session")
    return FileResponse(candidates_path, media_type="application/x-ndjson",
                        filename=f"review-candidates-{session_id}.jsonl")


@app.get("/api/sessions/{session_id}/extraction")
def get_extraction(session_id: str) -> dict[str, Any]:
    """Return source-grounded extraction values with separate review state."""
    session = _session_or_404(session_id)
    return _extraction_view(session)


@app.put("/api/sessions/{session_id}/extraction/review")
def review_extraction(session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Record one review decision for one suggested value.

    The original prediction is never overwritten. Accepted, corrected,
    rejected, and missing states live in a separate review file bound to the
    document hash through the session source.
    """
    session = _session_or_404(session_id)
    with session.lock:
        extraction = _ensure_extraction(session)
        values = {item.get("id"): item for item in extraction.get("values", [])}
        value_id = payload.get("value_id")
        if not isinstance(value_id, str) or value_id not in values:
            raise HTTPException(status_code=404, detail="extracted value not found")
        state = payload.get("state")
        if state not in REVIEW_STATES:
            raise HTTPException(
                status_code=422,
                detail=f"state must be one of: {', '.join(REVIEW_STATES)}")
        review: dict[str, Any] = {
            "state": state,
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "reviewer": _reviewer_identity(),
        }
        if state == "corrected":
            value = payload.get("value")
            if not isinstance(value, str) or not value.strip():
                raise HTTPException(
                    status_code=422,
                    detail="corrected state requires a non-empty value string")
            if len(value) > 4000:
                raise HTTPException(status_code=422, detail="corrected value is too long")
            review["value"] = value.strip()
        elif payload.get("value") not in (None, ""):
            raise HTTPException(
                status_code=422, detail="value is only valid for the corrected state")
        entity_type = payload.get("entity_type")
        if entity_type is not None:
            if entity_type not in ENTITY_TYPES:
                raise HTTPException(
                    status_code=422,
                    detail=f"entity_type must be one of: {', '.join(ENTITY_TYPES)}")
            if entity_type != values[value_id].get("entity_type"):
                review["entity_type"] = entity_type
        reviews = dict(session.extraction_reviews or {})
        reviews[value_id] = review
        session.extraction_reviews = reviews
        temp_path = session.directory / "extraction-reviews.json.tmp"
        temp_path.write_text(json.dumps(reviews, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
        temp_path.replace(session.directory / "extraction-reviews.json")
        return merge_reviews(extraction, reviews)


@app.get("/api/sessions/{session_id}/extraction/export")
def export_extraction(session_id: str) -> Response:
    """Versioned JSON export of all suggested values with review provenance."""
    session = _session_or_404(session_id)
    with session.lock:
        extraction = _ensure_extraction(session)
        payload = build_export(
            extraction, session.extraction_reviews or {},
            session_id=session_id,
            generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
    return Response(
        content=json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="extraction-{session_id}.json"'},
    )


@app.put("/api/sessions/{session_id}/extraction/settings")
def update_extraction_settings(session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Set the scalar preset and/or document family and recompute suggestions.

    Review decisions for values that survive the recompute are kept; decisions
    for removed value IDs are dropped explicitly instead of pointing at stale
    suggestions. Family rules come only from saved, family-scoped examples.
    """
    session = _session_or_404(session_id)
    with session.lock:
        preset = payload.get("preset", session.extraction_preset)
        if preset in ("", None):
            preset = None
        if preset is not None and preset not in PRESET_NAMES:
            raise HTTPException(
                status_code=422,
                detail=f"preset must be none or one of: {', '.join(PRESET_NAMES)}")
        family = payload.get("family", session.extraction_family)
        if family is None or (isinstance(family, str) and not family.strip()):
            family = None
        elif not isinstance(family, str) or len(family.strip()) > 80:
            raise HTTPException(
                status_code=422,
                detail="family must be a string of at most 80 characters")
        else:
            family = family.strip()
        session.extraction_preset = preset
        session.extraction_family = family
        extraction = _compute_extraction(session)
        new_ids = {item.get("id") for item in extraction.get("values", [])}
        old_reviews = session.extraction_reviews or {}
        session.extraction_reviews = {
            value_id: review for value_id, review in old_reviews.items()
            if value_id in new_ids
        }
        session.extraction = extraction
        _persist_extraction(session)
        _persist_session_meta(session)
        return merge_reviews(extraction, session.extraction_reviews)


@app.get("/api/sessions/{session_id}/extraction/export.csv")
def export_extraction_csv(session_id: str) -> Response:
    """Flat CSV of accepted or corrected values only. JSON remains canonical."""
    import csv
    import io

    session = _session_or_404(session_id)
    with session.lock:
        extraction = _ensure_extraction(session)
        payload = build_export(
            extraction, session.extraction_reviews or {},
            session_id=session_id,
            generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
    columns = [
        "session_id", "source_sha256", "value_id", "entity_type", "label", "raw_text",
        "normalized_value", "final_value", "page", "bbox_x", "bbox_y", "bbox_width",
        "bbox_height", "source", "method", "review_state", "reviewer", "reviewed_at",
    ]

    def _safe_cell(value: Any) -> str:
        text = "" if value is None else str(value)
        if text.startswith(("=", "+", "-", "@")):
            return "'" + text
        return text

    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for item in payload["values"]:
        if item["review_state"] not in {"accepted", "corrected"}:
            continue
        bbox = item.get("bbox") or {}
        writer.writerow({key: _safe_cell(value) for key, value in {
            "session_id": session_id,
            "source_sha256": payload.get("source_sha256"),
            "value_id": item.get("id"),
            "entity_type": item.get("entity_type"),
            "label": item.get("label"),
            "raw_text": item.get("raw_text"),
            "normalized_value": item.get("normalized_value"),
            "final_value": item.get("final_value"),
            "page": item.get("page"),
            "bbox_x": bbox.get("x"),
            "bbox_y": bbox.get("y"),
            "bbox_width": bbox.get("width"),
            "bbox_height": bbox.get("height"),
            "source": item.get("source"),
            "method": item.get("method"),
            "review_state": item.get("review_state"),
            "reviewer": item.get("reviewer"),
            "reviewed_at": item.get("reviewed_at"),
        }.items()})
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="extraction-{session_id}.csv"'},
    )


@app.get("/api/extraction-labels")
def get_extraction_labels() -> dict[str, Any]:
    """List locally saved, approved extraction examples."""
    examples = labels_store.list_examples()
    return {
        "schema": labels_store.LABELS_SCHEMA,
        "storage": "local-app-data",
        "count": len(examples),
        "families": labels_store.families(),
        "examples": examples,
    }


@app.post("/api/extraction-labels")
def create_extraction_label(payload: dict[str, Any]) -> dict[str, Any]:
    """Save one approved example from a reviewed value or a manual region."""
    session_id = payload.get("session_id")
    if not isinstance(session_id, str):
        raise HTTPException(status_code=422, detail="session_id is required")
    session = _session_or_404(session_id)
    with session.lock:
        extraction = _ensure_extraction(session)
        value_id = payload.get("value_id")
        if value_id is not None:
            if not isinstance(value_id, str):
                raise HTTPException(status_code=422, detail="value_id must be a string")
            merged = merge_reviews(extraction, session.extraction_reviews or {})
            value = next((item for item in merged.get("values", [])
                          if item.get("id") == value_id), None)
            if value is None:
                raise HTTPException(status_code=404, detail="extracted value not found")
            state = value.get("review_state")
            if state not in {"accepted", "corrected"}:
                raise HTTPException(
                    status_code=409,
                    detail="accept or correct this value before saving it as an example")
            approved_value = (value.get("review_value") if state == "corrected"
                              else value.get("final_value"))
            if not approved_value:
                raise HTTPException(status_code=422, detail="value has no approved text to save")
            record_payload = {
                "source_sha256": extraction.get("source_sha256"),
                "document_family": payload.get("family"),
                "scope": payload.get("scope"),
                "entity_type": value.get("review_entity_type") or value.get("entity_type"),
                "label": value.get("label") or "",
                "predicted_raw": value.get("raw_text") or "",
                "predicted_normalized": value.get("normalized_value"),
                "approved_value": approved_value,
                "corrected": state == "corrected",
                "page": value.get("page", 1),
                "bbox": value.get("bbox"),
                "source": value.get("source", "native_text"),
                "method": value.get("method") or "",
            }
        else:
            record_payload = {
                "source_sha256": extraction.get("source_sha256"),
                "document_family": payload.get("family"),
                "scope": payload.get("scope"),
                "entity_type": payload.get("entity_type"),
                "label": payload.get("label") or "",
                "predicted_raw": "",
                "predicted_normalized": None,
                "approved_value": payload.get("approved_value"),
                "corrected": False,
                "page": payload.get("page", 1),
                "bbox": payload.get("bbox"),
                "source": "manual",
                "method": payload.get("method") or "manual.region.v1",
            }
        try:
            record = labels_store.save_example(record_payload, reviewer=_reviewer_identity())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "schema": labels_store.LABELS_SCHEMA,
            "example": record,
            "count": len(labels_store.list_examples()),
        }


@app.delete("/api/extraction-labels/{example_id}")
def delete_extraction_label(example_id: str) -> dict[str, Any]:
    if not labels_store.delete_example(example_id):
        raise HTTPException(status_code=404, detail="example not found")
    return {"deleted": True, "id": example_id, "count": len(labels_store.list_examples())}


@app.get("/api/extraction-labels/export")
def export_extraction_labels() -> Response:
    payload = labels_store.export_examples()
    return Response(
        content=json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="extraction-labels.json"'},
    )


@app.get("/api/sessions/{session_id}/pages/{page_number}.png")
def page_image(session_id: str, page_number: int) -> FileResponse:
    session = _session_or_404(session_id)
    if page_number < 1 or page_number > session.report.input.pages:
        raise HTTPException(status_code=404, detail="page not found")
    image = session.directory / f"page-{page_number}.png"
    if not image.is_file():
        raise HTTPException(status_code=404, detail="page not found")
    return FileResponse(image, media_type="image/png")


@app.post("/api/sessions/{session_id}/export")
async def export_session(session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    session = _session_or_404(session_id)
    with session.lock:
        manifest = session.manifest
        if manifest.pending_count:
            raise HTTPException(status_code=409, detail=f"review {manifest.pending_count} target(s) before export")
        values = payload.get("values", {})
        if not isinstance(values, dict):
            raise HTTPException(status_code=422, detail="values must be an object keyed by target ID")
        active_fields = manifest.field_specs()
        active_targets = manifest.active_targets
        if any(target.get("required") for target in active_targets):
            by_id = {target["id"]: target for target in active_targets}
            missing = [target for target in active_targets
                       if target.get("required")
                       and _required_condition_active(target, values, by_id)
                       and not _value_filled(values.get(target["id"]))]
            if missing:
                names = "; ".join(target["label"] for target in missing[:5])
                more = f" (+{len(missing) - 5} more)" if len(missing) > 5 else ""
                raise HTTPException(
                    status_code=422,
                    detail=f"{len(missing)} required field(s) have no value: {names}{more}")
        manifest_revision = manifest.revision
        manifest_sha256 = _manifest_sha256(manifest)
        values_sha256 = _values_sha256(values)
        # Rebuild from the immutable source for every accepted manifest
        # revision. The upload-time scaffold is only a derived cache and is not
        # allowed to hide moved, rejected, added, or retyped targets.
        try:
            export_editable(session.source, session.editable, active_fields)
            output = session.directory / (
                f"filled-r{manifest_revision}-{manifest_sha256[:16]}-{values_sha256[:16]}.pdf"
            )
            result = fill_editable(session.editable, output, active_fields, values)
        except (KeyError, FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        source_sha256 = _sha256(session.source)
        output_sha256 = _sha256(output)
        values_filename = f"values-r{manifest_revision}-{values_sha256[:16]}.json"
        values_payload = {
            "schema": "pdf-field-lab.values.v1",
            "session_id": session_id,
            "source_sha256": source_sha256,
            "manifest_revision": manifest_revision,
            "manifest_sha256": manifest_sha256,
            "values_sha256": values_sha256,
            "values": values,
        }
        (session.directory / values_filename).write_text(
            json.dumps(values_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        result.update({
            "source_sha256": source_sha256,
            "manifest_revision": manifest_revision,
            "manifest_sha256": manifest_sha256,
            "values_sha256": values_sha256,
            "output_sha256": output_sha256,
            "output_filename": output.name,
        })
        receipt = {
            "session_id": session_id,
            "source_sha256": source_sha256,
            "manifest_revision": manifest_revision,
            "manifest_sha256": manifest_sha256,
            "values_sha256": values_sha256,
            "output_sha256": output_sha256,
            "fill": result,
            "output_filename": output.name,
            "values_filename": values_filename,
            "values_url": (
                f"/api/sessions/{session_id}/values?revision={manifest_revision}"
                f"&manifest_sha256={manifest_sha256}&values_sha256={values_sha256}"
            ),
            "download_url": (
                f"/api/sessions/{session_id}/download?revision={manifest_revision}"
                f"&manifest_sha256={manifest_sha256}&values_sha256={values_sha256}"
            ),
        }
        receipt_path = session.directory / (
            f"export-receipt-r{manifest_revision}-{manifest_sha256[:16]}-{values_sha256[:16]}.json"
        )
        receipt_path.write_text(
            json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        (session.directory / "latest-export-receipt.json").write_text(
            json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


@app.get("/api/sessions/{session_id}/download")
def download(session_id: str, revision: int | None = None,
             manifest_sha256: str | None = None,
             values_sha256: str | None = None) -> FileResponse:
    session = _session_or_404(session_id)
    with session.lock:
        receipt_path = session.directory / "latest-export-receipt.json"
        if revision is not None or manifest_sha256 is not None or values_sha256 is not None:
            if revision is None or manifest_sha256 is None or values_sha256 is None:
                raise HTTPException(status_code=400, detail="revision, manifest_sha256, and values_sha256 are required together")
            receipt_path = session.directory / (
                f"export-receipt-r{revision}-{manifest_sha256[:16]}-{values_sha256[:16]}.json"
            )
        if not receipt_path.is_file():
            raise HTTPException(status_code=404, detail="export revision not found")
        try:
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=500, detail="export receipt is invalid") from exc
        if revision is not None and (
            receipt.get("manifest_revision") != revision
            or receipt.get("manifest_sha256") != manifest_sha256
            or receipt.get("values_sha256") != values_sha256
        ):
            raise HTTPException(status_code=409, detail="export identity does not match its receipt")
        if receipt.get("source_sha256") != _sha256(session.source):
            raise HTTPException(status_code=409, detail="source changed since export")
        output_name = receipt.get("output_filename")
        if not isinstance(output_name, str) or Path(output_name).name != output_name:
            raise HTTPException(status_code=500, detail="export receipt has an unsafe output path")
        output = session.directory / output_name
        if not output.is_file():
            raise HTTPException(status_code=404, detail="export output not found")
        if receipt.get("output_sha256") != _sha256(output):
            raise HTTPException(status_code=409, detail="export output hash does not match its receipt")
        return FileResponse(output, media_type="application/pdf", filename="editable-form.pdf")


@app.get("/api/sessions/{session_id}/values")
def session_values(session_id: str, revision: int | None = None,
                   manifest_sha256: str | None = None,
                   values_sha256: str | None = None) -> FileResponse:
    """The exact values behind one accepted export revision, bound to its
    receipt the same way the filled PDF is. Automation consumers get
    machine-readable answers instead of re-extracting them from the PDF."""
    session = _session_or_404(session_id)
    with session.lock:
        receipt_path = session.directory / "latest-export-receipt.json"
        if revision is not None or manifest_sha256 is not None or values_sha256 is not None:
            if revision is None or manifest_sha256 is None or values_sha256 is None:
                raise HTTPException(status_code=400, detail="revision, manifest_sha256, and values_sha256 are required together")
            receipt_path = session.directory / (
                f"export-receipt-r{revision}-{manifest_sha256[:16]}-{values_sha256[:16]}.json")
        if not receipt_path.is_file():
            raise HTTPException(status_code=404, detail="export revision not found")
        try:
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=500, detail="export receipt is invalid") from exc
        if revision is not None and (
            receipt.get("manifest_revision") != revision
            or receipt.get("manifest_sha256") != manifest_sha256
            or receipt.get("values_sha256") != values_sha256
        ):
            raise HTTPException(status_code=409, detail="export identity does not match its receipt")
        if receipt.get("source_sha256") != _sha256(session.source):
            raise HTTPException(status_code=409, detail="source changed since export")
        values_name = receipt.get("values_filename")
        if not isinstance(values_name, str) or Path(values_name).name != values_name:
            raise HTTPException(status_code=500, detail="export receipt has an unsafe values path")
        values_file = session.directory / values_name
        if not values_file.is_file():
            raise HTTPException(status_code=404, detail="export values not found")
        try:
            stored = json.loads(values_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=500, detail="export values file is invalid") from exc
        if stored.get("values_sha256") != _values_sha256(stored.get("values", {})):
            raise HTTPException(status_code=409, detail="export values do not match their receipt")
        return FileResponse(values_file, media_type="application/json",
                            filename=f"values-r{receipt.get('manifest_revision')}.json")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("pdf_field_lab.server:app", host="127.0.0.1", port=8787, reload=False)
