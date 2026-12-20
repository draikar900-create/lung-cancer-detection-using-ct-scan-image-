"""PulmoAI FastAPI application: authentication, analyses, audit trail, and static frontend."""
from __future__ import annotations

import hmac
import io
import json
import logging
import math
import os
import re
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import __version__
from backend.config import Settings, load_settings
from backend.database import Database, utc_now_iso
from backend.imaging import UploadError, clean_filename, sanitize_upload
from backend.inference import (
    CLASS_NAMES,
    RealPredictor,
    build_model_catalog,
    dataset_summary,
    render_overlay,
    summarize_evaluation,
)
from backend.security import (
    DUMMY_HASH,
    SESSION_COOKIE,
    LoginThrottle,
    hash_password,
    hash_token,
    new_token,
    verify_password,
)

logger = logging.getLogger("pulmoai")

CSP = (
    "default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; "
    "object-src 'none'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; font-src 'self'; media-src 'none'; worker-src 'none'"
)
VALID_SEX = {"female", "male", "other", "not_recorded"}
PATIENT_REF_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,31}$")
USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class LoginRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class RegisterRequest(BaseModel):
    display_name: str = Field(min_length=2, max_length=80)
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=10, max_length=256)


# --------------------------------------------------------------------------- helpers
def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _public_user(source: dict[str, Any]) -> dict[str, str]:
    return {
        "id": source.get("user_id") or source.get("id", ""),
        "username": source["username"],
        "display_name": source["display_name"],
        "role": source["role"],
    }


def _clean_text(raw: str | None, max_length: int, label: str, multiline: bool = False) -> str:
    value = (raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    value = CONTROL_CHARS.sub("", value)
    if not multiline:
        value = re.sub(r"\s+", " ", value)
    else:
        value = re.sub(r"[ \t]+", " ", value)
        value = re.sub(r"\n{3,}", "\n\n", value)
    if len(value) > max_length:
        raise HTTPException(422, f"{label} must be {max_length} characters or fewer.")
    return value


def _apply_security_headers(response: Response, settings: Settings, path: str) -> Response:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if not (path.startswith("/api/docs") or path == "/api/openapi.json"):
        response.headers["Content-Security-Policy"] = CSP
    if settings.secure_cookies:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    elif path in {"/", "/index.html"}:
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


def _private_target(private_dir: Path, relative: str) -> Path:
    base = private_dir.resolve()
    target = (base / relative).resolve()
    if target != base and base not in target.parents:
        raise ValueError("Unsafe private storage path")
    return target


def _write_private(private_dir: Path, relative: str, data: bytes) -> None:
    target = _private_target(private_dir, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, target)


def _remove_private(private_dir: Path, *relatives: str) -> None:
    for relative in relatives:
        if not relative:
            continue
        try:
            target = _private_target(private_dir, relative)
            if target.is_file():
                target.unlink()
        except (OSError, ValueError):
            logger.warning("Could not remove private file: %s", relative)


def _serve_private(private_dir: Path, relative: str | None) -> FileResponse:
    if not relative:
        raise HTTPException(404, "Image not found.")
    try:
        target = _private_target(private_dir, relative)
    except ValueError:
        raise HTTPException(404, "Image not found.")
    if not target.is_file():
        raise HTTPException(404, "Image not found.")
    return FileResponse(
        target,
        media_type="image/png",
        headers={"Cache-Control": "private, no-store"},
    )


def _new_accession(db: Database, now: datetime) -> str:
    date_part = now.strftime("%Y%m%d")
    for _ in range(10):
        accession = f"CT-{date_part}-{secrets.token_hex(3).upper()}"
        if not db.accession_exists(accession):
            return accession
    raise RuntimeError("Could not allocate a unique accession number.")


def _normalise_probabilities(prediction: dict[str, Any]) -> dict[str, float]:
    raw = prediction.get("probabilities") or {}
    values: dict[str, float] = {}
    for name in CLASS_NAMES:
        try:
            value = float(raw.get(name, 0.0))
        except (TypeError, ValueError):
            value = 0.0
        values[name] = value if math.isfinite(value) and value > 0 else 0.0
    total = sum(values.values())
    if total <= 0:
        raise ValueError("Predictor returned no usable probabilities.")
    normalised = {name: values[name] / total for name in CLASS_NAMES}
    return {name: round(value, 6) for name, value in normalised.items()}


def _serialize_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "accession": row["accession"],
        "patient_ref": row["patient_ref"],
        "age": row["age"],
        "sex": row["sex"],
        "model_key": row["model_key"],
        "model_filename": row["model_filename"],
        "label": row["label"],
        "confidence": round(float(row["confidence"]), 6),
        "low_confidence": bool(row["low_confidence"]),
        "created_at": row["created_at"],
        "created_by_name": row.get("created_by_name") or "Clinician",
        "created_by_username": row.get("created_by_username") or "",
    }


def _serialize_detail(
    row: dict[str, Any],
    model_item: dict[str, Any] | None,
    settings: Settings,
) -> dict[str, Any]:
    data = _serialize_summary(row)
    data.update({
        "referring_clinician": row.get("referring_clinician") or "",
        "clinical_indication": row.get("clinical_indication") or "",
        "probabilities": json.loads(row["probabilities"]),
        "threshold": float(row["threshold"]),
        "processing_ms": int(row["processing_ms"]),
        "image": {
            "filename": row["image_filename"],
            "width": row["image_width"],
            "height": row["image_height"],
            "bytes": row["image_bytes"],
            "sha256": row["image_sha256"],
        },
        "image_url": f"/api/analyses/{row['id']}/image",
        "heatmap_url": f"/api/analyses/{row['id']}/heatmap",
        "model": model_item or {
            "key": row["model_key"],
            "filename": row["model_filename"],
            "display_name": Path(row["model_filename"]).stem,
            "backbone": "unknown",
            "backbone_label": "Model",
            "seed": None,
            "metrics": None,
        },
        "retention_days": settings.retention_days,
    })
    return data


# --------------------------------------------------------------------------- app factory
def create_app(settings: Settings | None = None, predictor: Any | None = None) -> FastAPI:
    settings = settings or load_settings()
    db = Database(settings.db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.initialize()
        if db.count_users() == 0:
            if not settings.seed_username or not settings.seed_password:
                raise RuntimeError(
                    "No local account exists. Set PULMOAI_CLINICIAN_USER and "
                    "PULMOAI_CLINICIAN_PASSWORD before the first start."
                )
            if len(settings.seed_password) < 10:
                raise RuntimeError("PULMOAI_CLINICIAN_PASSWORD must be at least 10 characters.")
            db.seed_user(
                settings.seed_username,
                settings.seed_password,
                settings.seed_display_name,
                settings.seed_role,
            )
            logger.info("Created the first local account: %s", settings.seed_username)

        db.delete_expired_sessions(utc_now_iso())

        if settings.retention_days > 0:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=settings.retention_days)).isoformat(timespec="seconds")
            removed = db.purge_older_than(cutoff)
            for item in removed:
                _remove_private(settings.private_dir, item["stored_image"], item["stored_heatmap"])
            if removed:
                db.add_audit(
                    None, "system", "retention_cleanup", entity_type="analysis",
                    detail=f"removed={len(removed)}; retention_days={settings.retention_days}",
                )
                logger.info("Retention cleanup removed %d analyses", len(removed))
        yield

    app = FastAPI(
        title="PulmoAI API",
        version=__version__,
        description=(
            "Local research API for three-class lung CT slice classification. "
            "Not a medical device. Not for diagnosis."
        ),
        docs_url="/api/docs" if not settings.is_production else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.predictor = predictor or RealPredictor(settings)
    app.state.throttle = LoginThrottle(settings.login_max_attempts, settings.login_window_seconds)
    app.state.signup_throttle = LoginThrottle(settings.signup_max_attempts, settings.signup_window_seconds)

    # ------------------------------------------------------------------ middleware
    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        path = request.url.path
        if request.method in MUTATING_METHODS and path == "/api/analyses":
            raw_length = request.headers.get("content-length")
            if raw_length and raw_length.isdigit():
                # Allow room for the text fields and multipart boundaries.
                if int(raw_length) > settings.max_upload_bytes + 512 * 1024:
                    response = JSONResponse(
                        {"detail": f"The upload is too large. The limit is {settings.max_upload_mb} MB."},
                        status_code=413,
                    )
                    return _apply_security_headers(response, settings, path)
        response = await call_next(request)
        return _apply_security_headers(response, settings, path)

    # ------------------------------------------------------------------ dependencies
    def current_session(request: Request) -> dict[str, Any] | None:
        token = request.cookies.get(SESSION_COOKIE)
        if not token or len(token) > 256:
            return None
        return db.get_session(hash_token(token), utc_now_iso())

    def require_session(request: Request) -> dict[str, Any]:
        session = current_session(request)
        if not session:
            raise HTTPException(
                status_code=401,
                detail="Authentication required.",
                headers={"WWW-Authenticate": "Session"},
            )
        return session

    def require_csrf(request: Request, session: dict[str, Any] = Depends(require_session)) -> dict[str, Any]:
        supplied = request.headers.get("x-csrf-token") or ""
        expected = session.get("csrf_token") or ""
        if not supplied or not expected or not hmac.compare_digest(supplied, expected):
            raise HTTPException(status_code=403, detail="Invalid or missing CSRF token.")
        return session

    # ------------------------------------------------------------------ static frontend
    if settings.frontend_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(settings.frontend_dir)), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        index_path = settings.frontend_dir / "index.html"
        if not index_path.is_file():
            raise HTTPException(500, "Frontend build is missing.")
        return FileResponse(index_path, media_type="text/html", headers={"Cache-Control": "no-cache"})

    # ------------------------------------------------------------------ health
    @app.get("/api/health")
    def health():
        return {"status": "ok", "service": "pulmoai-api", "version": __version__}

    # ------------------------------------------------------------------ authentication
    def _issue_session(user: dict[str, Any], response: Response) -> str:
        now = datetime.now(timezone.utc)
        session_token = new_token()
        csrf_token = new_token()
        db.create_session(
            hash_token(session_token),
            user["id"],
            csrf_token,
            now.isoformat(timespec="seconds"),
            (now + timedelta(hours=settings.session_hours)).isoformat(timespec="seconds"),
        )
        db.delete_expired_sessions(now.isoformat(timespec="seconds"))
        response.set_cookie(
            key=SESSION_COOKIE,
            value=session_token,
            max_age=settings.session_hours * 3600,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="strict",
            path="/",
        )
        return csrf_token

    @app.post("/api/auth/register", status_code=201)
    def register(payload: RegisterRequest, request: Request, response: Response):
        ip = _client_ip(request)
        username = payload.username.strip().lower()
        throttle: LoginThrottle = request.app.state.signup_throttle
        if throttle.is_limited(ip):
            db.add_audit(None, username[:64], "signup_failed", outcome="failure", detail="rate_limited", ip_address=ip)
            raise HTTPException(429, "Too many sign-up attempts. Wait a few minutes and try again.")
        throttle.record_failure(ip)

        if not USERNAME_PATTERN.fullmatch(username):
            raise HTTPException(
                422,
                "Username must be 3–32 characters using letters, numbers, dots, hyphens, or underscores. "
                "It must start with a letter or number.",
            )
        display_name = _clean_text(payload.display_name, 80, "Display name")
        if len(display_name) < 2:
            raise HTTPException(422, "Display name must be at least 2 characters.")
        if db.get_user_by_username(username):
            raise HTTPException(409, "That username is already taken. Choose another one.")
        user_id = db.create_user(username, hash_password(payload.password), display_name, "clinician")
        if not user_id:
            raise HTTPException(409, "That username is already taken. Choose another one.")
        user = db.get_user_by_username(username)
        if not user:
            raise HTTPException(500, "The account could not be created. Try again.")

        csrf_token = _issue_session(user, response)
        db.add_audit(
            user["id"], user["username"], "signup", entity_type="user", entity_id=user["id"],
            detail="role=clinician", ip_address=ip,
        )
        return {"user": _public_user(user), "csrf_token": csrf_token}

    @app.post("/api/auth/login")
    def login(payload: LoginRequest, request: Request, response: Response):
        username = payload.username.strip().lower()
        ip = _client_ip(request)
        throttle: LoginThrottle = request.app.state.throttle
        throttle_key = f"{ip}|{username}"

        if throttle.is_limited(throttle_key):
            db.add_audit(None, username[:64], "login_failed", outcome="failure", detail="rate_limited", ip_address=ip)
            raise HTTPException(429, "Too many failed sign-in attempts. Wait a few minutes and try again.")

        user = db.get_user_by_username(username)
        password_ok = verify_password(payload.password, user["password_hash"] if user else DUMMY_HASH)
        if not user or not password_ok:
            throttle.record_failure(throttle_key)
            db.add_audit(
                user["id"] if user else None, username[:64], "login_failed", outcome="failure",
                detail="invalid_credentials", ip_address=ip,
            )
            raise HTTPException(401, "Invalid username or password.")

        throttle.reset(throttle_key)
        csrf_token = _issue_session(user, response)
        db.add_audit(user["id"], user["username"], "login_success", entity_type="session", ip_address=ip)
        return {"user": _public_user(user), "csrf_token": csrf_token}

    @app.post("/api/auth/logout")
    def logout(response: Response, request: Request, session: dict[str, Any] = Depends(require_csrf)):
        db.delete_session(session["token_hash"])
        db.add_audit(
            session["user_id"], session["username"], "logout", entity_type="session", ip_address=_client_ip(request),
        )
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/auth/me")
    def me(session: dict[str, Any] = Depends(require_session)):
        return {"user": _public_user(session), "csrf_token": session["csrf_token"]}

    # ------------------------------------------------------------------ catalogue & overview
    @app.get("/api/models")
    def models(session: dict[str, Any] = Depends(require_session)):
        return {
            "models": build_model_catalog(settings),
            "threshold": settings.low_confidence,
            "classes": CLASS_NAMES,
            "max_upload_mb": settings.max_upload_mb,
        }

    @app.get("/api/dashboard")
    def dashboard(session: dict[str, Any] = Depends(require_session)):
        since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
        recent_rows, _ = db.list_analyses(limit=5, offset=0)
        return {
            "stats": db.analysis_stats(since),
            "recent": [_serialize_summary(row) for row in recent_rows],
            "evaluation": summarize_evaluation(settings),
            "dataset": dataset_summary(settings),
            "models": build_model_catalog(settings),
            "threshold": settings.low_confidence,
            "classes": CLASS_NAMES,
        }

    # ------------------------------------------------------------------ analyses
    @app.post("/api/analyses", status_code=201)
    def create_analysis(
        request: Request,
        patient_ref: str = Form(...),
        age: int = Form(...),
        sex: str = Form(...),
        model_key: str = Form(...),
        attestation: bool = Form(False),
        referring_clinician: str = Form(""),
        clinical_indication: str = Form(""),
        image: UploadFile = File(...),
        session: dict[str, Any] = Depends(require_csrf),
    ):
        ip = _client_ip(request)
        patient_ref = _clean_text(patient_ref, 32, "Patient reference")
        if not PATIENT_REF_PATTERN.fullmatch(patient_ref):
            raise HTTPException(
                422,
                "Patient reference must be 2–32 characters using letters, numbers, dots, hyphens, or underscores. "
                "Use a pseudonymous code, not a name or medical record number.",
            )
        if age < 0 or age > 120:
            raise HTTPException(422, "Age must be between 0 and 120 years.")
        sex = sex.strip().lower()
        if sex not in VALID_SEX:
            raise HTTPException(422, "Select a valid sex value.")
        referring_clinician = _clean_text(referring_clinician, 80, "Referring clinician")
        clinical_indication = _clean_text(clinical_indication, 300, "Clinical indication", multiline=True)
        if not attestation:
            raise HTTPException(400, "Confirm the research-use attestation before running the analysis.")

        catalog = build_model_catalog(settings)
        model_item = next((item for item in catalog if item["key"] == model_key), None)
        if not model_item:
            raise HTTPException(422, "Choose an available model.")

        try:
            raw_bytes = image.file.read(settings.max_upload_bytes + 1)
        finally:
            try:
                image.file.close()
            except Exception:
                pass
        if len(raw_bytes) > settings.max_upload_bytes:
            raise HTTPException(413, f"The image is larger than the {settings.max_upload_mb} MB limit.")
        try:
            clean = sanitize_upload(raw_bytes, settings.max_upload_bytes)
        except UploadError as exc:
            raise HTTPException(400, str(exc))
        original_filename = clean_filename(image.filename)

        started = time.perf_counter()
        try:
            prediction = request.app.state.predictor.predict(model_key, clean.png_bytes)
            probabilities = _normalise_probabilities(prediction)
            overlay = render_overlay(prediction["image"], prediction["heatmap"])
            heat_buffer = io.BytesIO()
            overlay.save(heat_buffer, format="PNG")
            heat_bytes = heat_buffer.getvalue()
        except Exception:
            logger.exception("Inference failed for model %s", model_key)
            db.add_audit(
                session["user_id"], session["username"], "analysis_failed", outcome="failure",
                entity_type="analysis", detail=f"model={model_key}; reason=inference_error", ip_address=ip,
            )
            raise HTTPException(503, "The analysis could not be completed. The model is unavailable. Try again.")
        processing_ms = max(1, int((time.perf_counter() - started) * 1000))

        label = max(CLASS_NAMES, key=lambda name: probabilities[name])
        confidence = probabilities[label]
        low_confidence = confidence < settings.low_confidence

        now = datetime.now(timezone.utc)
        analysis_id = uuid.uuid4().hex
        accession = _new_accession(db, now)
        relative_image = f"images/{analysis_id}.png"
        relative_heatmap = f"heatmaps/{analysis_id}.png"
        record = {
            "id": analysis_id,
            "accession": accession,
            "patient_ref": patient_ref,
            "age": age,
            "sex": sex,
            "referring_clinician": referring_clinician or None,
            "clinical_indication": clinical_indication or None,
            "image_filename": original_filename,
            "image_sha256": clean.sha256,
            "image_width": clean.width,
            "image_height": clean.height,
            "image_bytes": len(clean.png_bytes),
            "stored_image": relative_image,
            "stored_heatmap": relative_heatmap,
            "model_key": model_key,
            "model_filename": model_item["filename"],
            "label": label,
            "confidence": confidence,
            "low_confidence": int(low_confidence),
            "probabilities": json.dumps(probabilities),
            "threshold": settings.low_confidence,
            "processing_ms": processing_ms,
            "created_by": session["user_id"],
            "created_at": now.isoformat(timespec="seconds"),
        }

        saved: list[str] = []
        try:
            _write_private(settings.private_dir, relative_image, clean.png_bytes)
            saved.append(relative_image)
            _write_private(settings.private_dir, relative_heatmap, heat_bytes)
            saved.append(relative_heatmap)
            db.create_analysis(record)
        except Exception:
            _remove_private(settings.private_dir, *saved)
            logger.exception("Could not store analysis %s", analysis_id)
            raise HTTPException(500, "The analysis could not be saved. Try again.")

        db.add_audit(
            session["user_id"], session["username"], "analysis_created",
            entity_type="analysis", entity_id=analysis_id,
            detail=f"model={model_key}; label={label}; low_confidence={str(low_confidence).lower()}",
            ip_address=ip,
        )
        stored = db.get_analysis(analysis_id)
        if not stored:
            raise HTTPException(500, "The analysis was saved but could not be reloaded.")
        return _serialize_detail(stored, model_item, settings)

    @app.get("/api/analyses")
    def list_analyses(
        q: str = Query("", max_length=80),
        label: str | None = Query(None),
        limit: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0),
        session: dict[str, Any] = Depends(require_session),
    ):
        if label is not None and label not in CLASS_NAMES:
            raise HTTPException(422, "Unknown result filter.")
        rows, total = db.list_analyses(limit=limit, offset=offset, query=q.strip(), label=label)
        return {
            "items": [_serialize_summary(row) for row in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @app.get("/api/analyses/{analysis_id}")
    def get_analysis(analysis_id: str, session: dict[str, Any] = Depends(require_session)):
        row = db.get_analysis(analysis_id)
        if not row:
            raise HTTPException(404, "Analysis not found.")
        catalog = build_model_catalog(settings)
        model_item = next((item for item in catalog if item["key"] == row["model_key"]), None)
        return _serialize_detail(row, model_item, settings)

    @app.get("/api/analyses/{analysis_id}/image")
    def get_analysis_image(analysis_id: str, session: dict[str, Any] = Depends(require_session)):
        row = db.get_analysis(analysis_id)
        if not row:
            raise HTTPException(404, "Analysis not found.")
        return _serve_private(settings.private_dir, row.get("stored_image"))

    @app.get("/api/analyses/{analysis_id}/heatmap")
    def get_analysis_heatmap(analysis_id: str, session: dict[str, Any] = Depends(require_session)):
        row = db.get_analysis(analysis_id)
        if not row:
            raise HTTPException(404, "Analysis not found.")
        return _serve_private(settings.private_dir, row.get("stored_heatmap"))

    @app.delete("/api/analyses/{analysis_id}")
    def delete_analysis(
        analysis_id: str,
        request: Request,
        session: dict[str, Any] = Depends(require_csrf),
    ):
        row = db.get_analysis(analysis_id)
        if not row:
            raise HTTPException(404, "Analysis not found.")
        if session["role"] != "admin" and row["created_by"] != session["user_id"]:
            raise HTTPException(403, "Only the clinician who created this record or an administrator can delete it.")
        removed = db.delete_analysis(analysis_id)
        if not removed:
            raise HTTPException(404, "Analysis not found.")
        _remove_private(settings.private_dir, removed["stored_image"], removed["stored_heatmap"])
        db.add_audit(
            session["user_id"], session["username"], "analysis_deleted", outcome="success",
            entity_type="analysis", entity_id=analysis_id,
            detail=f"model={removed['model_key']}; label={removed['label']}", ip_address=_client_ip(request),
        )
        return {"ok": True, "id": analysis_id}

    # ------------------------------------------------------------------ audit trail
    @app.get("/api/audit")
    def audit(limit: int = Query(50, ge=1, le=200), session: dict[str, Any] = Depends(require_session)):
        is_admin = session["role"] == "admin"
        if is_admin:
            rows = db.list_audit(limit=limit)
        else:
            rows = db.list_audit(limit=limit, user_id=session["user_id"], username=session["username"])
        return {
            "items": rows,
            "scope": "workspace" if is_admin else "account",
        }

    return app


app = create_app()


if __name__ == "__main__":
    run_settings = load_settings()
    uvicorn.run("backend.main:app", host=run_settings.host, port=run_settings.port, log_level="info")
