"""API and security tests for the PulmoAI backend.

These tests use a fake predictor, so TensorFlow and the trained models are not
needed. The real inference path is checked separately with src.predict.
"""
from __future__ import annotations

import hashlib
import io
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.config import Settings
from backend.imaging import UploadError, sanitize_upload
from backend.main import create_app
from backend.security import LoginThrottle, hash_password, verify_password

PASSWORD = "Test-Password-2026!"


class FakePredictor:
    def __init__(self, probabilities: dict[str, float] | None = None):
        self.probabilities = probabilities or {"normal": 0.05, "benign": 0.05, "malignant": 0.90}
        self.calls: list[tuple[str, bytes]] = []

    def predict(self, model_key: str, image_bytes: bytes) -> dict:
        self.calls.append((model_key, image_bytes))
        image = np.full((64, 64, 3), 100, dtype=np.uint8)
        heatmap = np.zeros((64, 64), dtype=np.float32)
        heatmap[16:48, 16:48] = 0.8
        return {"probabilities": dict(self.probabilities), "image": image, "heatmap": heatmap}


def make_jpeg(size: tuple[int, int] = (128, 128), fmt: str = "JPEG", mode: str = "RGB") -> bytes:
    color = 90 if mode == "L" else (90, 100, 110)
    buffer = io.BytesIO()
    Image.new(mode, size, color=color).save(buffer, format=fmt)
    return buffer.getvalue()


def make_ct_image(size: tuple[int, int] = (256, 256)) -> Image.Image:
    """Build a synthetic grayscale image with the layout of a chest CT slice."""
    width, height = size
    rng = np.random.default_rng(42)
    yy, xx = np.mgrid[0:height, 0:width]
    cx, cy = width / 2, height / 2
    luma = np.full((height, width), 40.0, dtype=np.float32)
    noise = rng.normal(0, 16, (height, width)).astype(np.float32)
    noise = (noise + noise[:, ::-1]) / 2
    body = ((xx - cx) / (width * 0.40)) ** 2 + ((yy - cy) / (height * 0.36)) ** 2 <= 1.0
    luma[body] = 150 + noise[body]
    for side in (-1, 1):
        lung = (
            ((xx - (cx + side * width * 0.17)) / (width * 0.12)) ** 2
            + ((yy - cy) / (height * 0.20)) ** 2
        ) <= 1.0
        luma[lung] = 70 + noise[lung]
    image = Image.fromarray(np.clip(luma, 0, 255).astype(np.uint8)).convert("RGB")
    return image


def make_ct_jpeg(size: tuple[int, int] = (256, 256), fmt: str = "JPEG") -> bytes:
    buffer = io.BytesIO()
    make_ct_image(size).save(buffer, format=fmt, quality=92)
    return buffer.getvalue()


def make_color_jpeg() -> bytes:
    array = np.zeros((256, 256, 3), dtype=np.uint8)
    array[:128, :128] = (220, 40, 40)
    array[:128, 128:] = (40, 180, 60)
    array[128:, :128] = (40, 70, 220)
    array[128:, 128:] = (230, 200, 30)
    buffer = io.BytesIO()
    Image.fromarray(array).save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


def make_document_jpeg() -> bytes:
    image = Image.new("RGB", (256, 256), (248, 248, 248))
    draw = ImageDraw.Draw(image)
    for y in range(24, 232, 16):
        draw.line((24, y, 232, y), fill=(40, 40, 40), width=3)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


@pytest.fixture
def settings(tmp_path) -> Settings:
    models_dir = tmp_path / "models"
    results_dir = tmp_path / "results"
    frontend_dir = tmp_path / "frontend"
    for folder in (models_dir, results_dir, frontend_dir):
        folder.mkdir()
    (frontend_dir / "index.html").write_text("<!doctype html><title>PulmoAI</title>", encoding="utf-8")
    (models_dir / "resnet50_seed42.keras").write_bytes(b"fake-model")
    metrics = {
        "accuracy": 0.8,
        "macro_f1": 0.7,
        "macro_roc_auc": 0.95,
        "n_test": 10,
        "split_mode": "slice_level",
        "confusion_matrix": [[2, 1, 0], [1, 3, 0], [0, 1, 2]],
        "per_class": {
            "normal": {"precision": 0.5, "recall": 0.67, "f1-score": 0.57},
            "benign": {"precision": 0.6, "recall": 0.75, "f1-score": 0.67},
            "malignant": {"precision": 0.9, "recall": 0.9, "f1-score": 0.9},
        },
    }
    (results_dir / "metrics_resnet50_seed42.json").write_text(json.dumps(metrics), encoding="utf-8")
    (results_dir / "splits_resnet50_seed42.csv").write_text(
        "filename,label,split\nn1.jpg,normal,test\nb1.jpg,benign,test\nm1.jpg,malignant,test\n",
        encoding="utf-8",
    )
    return Settings(
        env="test",
        host="127.0.0.1",
        port=8000,
        db_path=tmp_path / "test.db",
        private_dir=tmp_path / "private",
        models_dir=models_dir,
        results_dir=results_dir,
        frontend_dir=frontend_dir,
        max_upload_bytes=2 * 1024 * 1024,
        session_hours=1,
        low_confidence=0.60,
        secure_cookies=False,
        seed_username="clinician",
        seed_password=PASSWORD,
        seed_display_name="Dr. Test",
        seed_role="clinician",
        retention_days=30,
        login_max_attempts=5,
        login_window_seconds=300,
    )


@pytest.fixture
def client(settings):
    app = create_app(settings, predictor=FakePredictor())
    with TestClient(app) as test_client:
        yield test_client


def sign_in(client: TestClient, username: str = "clinician", password: str = PASSWORD) -> str:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def submit(
    client: TestClient,
    csrf: str,
    image_bytes: bytes | None = None,
    filename: str = "scan.jpg",
    content_type: str = "image/jpeg",
    **fields,
):
    data = {
        "patient_ref": "PT-0001",
        "age": "62",
        "sex": "female",
        "model_key": "resnet50_seed42",
        "attestation": "true",
        "referring_clinician": "Dr. Who",
        "clinical_indication": "Suspected pulmonary nodule",
    }
    data.update(fields)
    payload = image_bytes if image_bytes is not None else make_ct_jpeg()
    return client.post(
        "/api/analyses",
        data=data,
        files={"image": (filename, payload, content_type)},
        headers={"X-CSRF-Token": csrf},
    )


# --------------------------------------------------------------------- health & headers
def test_health_and_security_headers(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "pulmoai-api"
    headers = response.headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"
    assert "default-src 'self'" in headers["content-security-policy"]
    assert headers["cache-control"] == "no-store"


def test_root_serves_frontend_with_csp(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "PulmoAI" in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-cache"


def test_auth_required_for_protected_routes(client):
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/models").status_code == 401
    assert client.get("/api/analyses").status_code == 401
    assert client.get("/api/analyses/abc").status_code == 401
    assert client.get("/api/analyses/abc/image").status_code == 401
    assert client.get("/api/analyses/abc/heatmap").status_code == 401
    assert client.get("/api/audit").status_code == 401
    assert client.post("/api/analyses", data={}).status_code == 401
    assert client.get("/api/auth/me").status_code == 401


# --------------------------------------------------------------------- authentication
def test_login_rejects_bad_password_and_sets_safe_cookie(client):
    bad = client.post("/api/auth/login", json={"username": "clinician", "password": "Wrong-Password-1!"})
    assert bad.status_code == 401
    assert bad.json()["detail"] == "Invalid username or password."
    assert "set-cookie" not in bad.headers

    good = client.post("/api/auth/login", json={"username": "Clinician", "password": PASSWORD})
    assert good.status_code == 200
    body = good.json()
    assert body["user"]["username"] == "clinician"
    assert body["user"]["display_name"] == "Dr. Test"
    assert body["user"]["role"] == "clinician"
    assert "password_hash" not in body["user"]
    assert body["csrf_token"]
    cookie = good.headers["set-cookie"].lower()
    assert "pulmoai_session=" in cookie
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "path=/" in cookie

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "clinician"
    assert me.json()["csrf_token"] == body["csrf_token"]


def test_logout_requires_csrf_and_invalidates_session(client):
    csrf = sign_in(client)
    missing = client.post("/api/auth/logout")
    assert missing.status_code == 403
    assert missing.json()["detail"] == "Invalid or missing CSRF token."
    wrong = client.post("/api/auth/logout", headers={"X-CSRF-Token": "not-the-token"})
    assert wrong.status_code == 403

    ok = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 200
    assert ok.json()["ok"] is True
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/dashboard").status_code == 401


def test_login_throttle_blocks_after_repeated_failures(client):
    for _ in range(5):
        response = client.post("/api/auth/login", json={"username": "clinician", "password": "Wrong-Password-1!"})
        assert response.status_code == 401
    blocked = client.post("/api/auth/login", json={"username": "clinician", "password": PASSWORD})
    assert blocked.status_code == 429
    assert "Too many failed sign-in attempts" in blocked.json()["detail"]


def test_password_hash_and_throttle_unit():
    encoded = hash_password("Correct-Horse-2026!", iterations=1000)
    assert encoded.startswith("pbkdf2_sha256$1000$")
    assert verify_password("Correct-Horse-2026!", encoded)
    assert not verify_password("wrong", encoded)
    assert not verify_password("anything", "garbage")
    assert hash_password("same", iterations=1000) != hash_password("same", iterations=1000)

    throttle = LoginThrottle(max_attempts=2, window_seconds=60)
    assert not throttle.is_limited("k")
    throttle.record_failure("k")
    assert not throttle.is_limited("k")
    throttle.record_failure("k")
    assert throttle.is_limited("k")
    throttle.reset("k")
    assert not throttle.is_limited("k")


# --------------------------------------------------------------------- analyses
def test_create_analysis_stores_private_files_and_serves_them(client, settings):
    csrf = sign_in(client)
    jpeg = make_ct_jpeg()
    response = submit(client, csrf, image_bytes=jpeg)
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["accession"].startswith("CT-")
    assert body["patient_ref"] == "PT-0001"
    assert body["age"] == 62
    assert body["sex"] == "female"
    assert body["label"] == "malignant"
    assert body["confidence"] == pytest.approx(0.90)
    assert body["low_confidence"] is False
    assert body["threshold"] == pytest.approx(0.60)
    assert body["retention_days"] == 30
    assert body["model"]["key"] == "resnet50_seed42"
    assert body["model"]["display_name"] == "ResNet50 · seed 42"
    assert body["model"]["is_default"] is True
    assert set(body["probabilities"]) == {"normal", "benign", "malignant"}
    assert sum(body["probabilities"].values()) == pytest.approx(1.0, abs=1e-4)
    assert body["image"]["width"] == 256 and body["image"]["height"] == 256
    assert body["image"]["sha256"] == hashlib.sha256(jpeg).hexdigest()
    assert body["image"]["bytes"] > 0
    assert body["image_url"] == f"/api/analyses/{body['id']}/image"
    assert body["heatmap_url"] == f"/api/analyses/{body['id']}/heatmap"
    assert body["created_by_name"] == "Dr. Test"
    assert body["created_by_username"] == "clinician"
    assert body["processing_ms"] >= 1

    image_path = settings.private_dir / "images" / f"{body['id']}.png"
    heatmap_path = settings.private_dir / "heatmaps" / f"{body['id']}.png"
    assert image_path.is_file() and heatmap_path.is_file()
    # The stored file is a re-encoded PNG, not the uploaded JPEG.
    assert image_path.read_bytes().startswith(b"\x89PNG")
    assert image_path.read_bytes() != jpeg

    image_response = client.get(body["image_url"])
    assert image_response.status_code == 200
    assert image_response.headers["content-type"] == "image/png"
    assert image_response.headers["cache-control"] == "private, no-store"
    assert image_response.content == image_path.read_bytes()

    heatmap_response = client.get(body["heatmap_url"])
    assert heatmap_response.status_code == 200
    assert heatmap_response.headers["content-type"] == "image/png"
    assert heatmap_response.content.startswith(b"\x89PNG")

    listing = client.get("/api/analyses")
    assert listing.status_code == 200
    payload = listing.json()
    assert payload["total"] == 1
    assert payload["items"][0]["id"] == body["id"]
    assert payload["items"][0]["label"] == "malignant"
    assert "probabilities" not in payload["items"][0]

    search = client.get("/api/analyses", params={"q": "PT-0001", "label": "malignant"})
    assert search.json()["total"] == 1
    assert client.get("/api/analyses", params={"label": "benign"}).json()["total"] == 0
    assert client.get("/api/analyses", params={"label": "bogus"}).status_code == 422

    detail = client.get(f"/api/analyses/{body['id']}")
    assert detail.status_code == 200
    assert detail.json()["accession"] == body["accession"]

    audit = client.get("/api/audit").json()
    assert audit["scope"] == "account"
    actions = [item["action"] for item in audit["items"]]
    assert "login_success" in actions
    assert "analysis_created" in actions


def test_image_endpoints_require_authentication(client):
    csrf = sign_in(client)
    body = submit(client, csrf).json()
    anonymous = TestClient(client.app)
    try:
        assert anonymous.get(body["image_url"]).status_code == 401
        assert anonymous.get(body["heatmap_url"]).status_code == 401
        assert anonymous.get(f"/api/analyses/{body['id']}").status_code == 401
        assert anonymous.delete(f"/api/analyses/{body['id']}").status_code == 401
    finally:
        anonymous.close()


def test_low_confidence_flag(settings):
    app = create_app(settings, predictor=FakePredictor({"normal": 0.5, "benign": 0.3, "malignant": 0.2}))
    with TestClient(app) as low_client:
        csrf = sign_in(low_client)
        response = submit(low_client, csrf)
        assert response.status_code == 201
        body = response.json()
        assert body["label"] == "normal"
        assert body["confidence"] == pytest.approx(0.5)
        assert body["low_confidence"] is True
        assert body["probabilities"]["normal"] == pytest.approx(0.5)


def test_create_requires_csrf(client):
    sign_in(client)
    response = client.post(
        "/api/analyses",
        data={"patient_ref": "PT-0001", "age": "50", "sex": "male", "model_key": "resnet50_seed42", "attestation": "true"},
        files={"image": ("scan.jpg", make_jpeg(), "image/jpeg")},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "Invalid or missing CSRF token."


@pytest.mark.parametrize(
    "fields,status,needle",
    [
        ({"attestation": "false"}, 400, "attestation"),
        ({"patient_ref": "A"}, 422, "Patient reference"),
        ({"patient_ref": "Full Name 123"}, 422, "Patient reference"),
        ({"age": "130"}, 422, "Age must be between 0 and 120"),
        ({"sex": "unknown"}, 422, "valid sex"),
        ({"model_key": "no_such_model"}, 422, "available model"),
        ({"clinical_indication": "x" * 301}, 422, "Clinical indication"),
        ({"referring_clinician": "y" * 81}, 422, "Referring clinician"),
    ],
)
def test_create_validation_errors(client, fields, status, needle):
    csrf = sign_in(client)
    response = submit(client, csrf, **fields)
    assert response.status_code == status, response.text
    assert needle in response.json()["detail"]


def test_create_rejects_bad_images(client):
    csrf = sign_in(client)
    text = submit(client, csrf, image_bytes=b"this is not an image", filename="scan.jpg")
    assert text.status_code == 400
    assert "not a valid JPG or PNG" in text.json()["detail"]

    tiny = submit(client, csrf, image_bytes=make_jpeg(size=(32, 32), fmt="PNG"), filename="tiny.png", content_type="image/png")
    assert tiny.status_code == 400
    assert "too small" in tiny.json()["detail"]

    gif = submit(client, csrf, image_bytes=make_jpeg(fmt="GIF"), filename="scan.gif", content_type="image/gif")
    assert gif.status_code == 400
    assert "Only JPG and PNG" in gif.json()["detail"]

    assert client.get("/api/analyses").json()["total"] == 0


@pytest.mark.parametrize(
    "making",
    [
        make_color_jpeg,
        make_document_jpeg,
        lambda: make_jpeg(size=(256, 256), mode="L"),
        lambda: make_ct_jpeg(size=(200, 400)),
    ],
    ids=["colour-photo", "document", "blank-grey", "portrait"],
)
def test_create_rejects_non_ct_images(client, making):
    csrf = sign_in(client)
    response = submit(client, csrf, image_bytes=making())
    assert response.status_code == 400, response.text
    assert "does not look like a chest CT slice" in response.json()["detail"]
    assert client.get("/api/analyses").json()["total"] == 0


def test_oversized_upload_is_rejected(client):
    csrf = sign_in(client)
    big = b"\xff" * (3 * 1024 * 1024)
    response = submit(client, csrf, image_bytes=big, filename="big.jpg")
    assert response.status_code == 413
    assert "too large" in response.json()["detail"].lower()


def test_delete_removes_record_files_and_writes_audit(client, settings):
    csrf = sign_in(client)
    body = submit(client, csrf).json()
    analysis_id = body["id"]
    image_path = settings.private_dir / "images" / f"{analysis_id}.png"
    heatmap_path = settings.private_dir / "heatmaps" / f"{analysis_id}.png"

    missing = client.delete(f"/api/analyses/{analysis_id}")
    assert missing.status_code == 403

    deleted = client.delete(f"/api/analyses/{analysis_id}", headers={"X-CSRF-Token": csrf})
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True, "id": analysis_id}

    assert client.get(f"/api/analyses/{analysis_id}").status_code == 404
    assert client.get(body["image_url"]).status_code == 404
    assert client.get(body["heatmap_url"]).status_code == 404
    assert not image_path.exists()
    assert not heatmap_path.exists()

    audit = client.get("/api/audit").json()["items"]
    assert any(item["action"] == "analysis_deleted" and item["entity_id"] == analysis_id for item in audit)
    assert client.delete("/api/analyses/missing-id", headers={"X-CSRF-Token": csrf}).status_code == 404


def test_only_creator_or_admin_can_delete(client):
    csrf = sign_in(client)
    body = submit(client, csrf).json()
    app = client.app
    with app.state.db.connect() as conn:
        conn.execute(
            "INSERT INTO users (id, username, display_name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("u2", "other", "Dr. Other", "clinician", hash_password("Other-Password-2026!"), "2026-01-01T00:00:00+00:00"),
        )
    other = TestClient(app)
    try:
        other_csrf = sign_in(other, "other", "Other-Password-2026!")
        denied = other.delete(f"/api/analyses/{body['id']}", headers={"X-CSRF-Token": other_csrf})
        assert denied.status_code == 403
        assert "Only the clinician" in denied.json()["detail"]
    finally:
        other.close()


# --------------------------------------------------------------------- catalogue & dashboard
def test_models_and_dashboard(client):
    csrf = sign_in(client)
    models = client.get("/api/models")
    assert models.status_code == 200
    payload = models.json()
    assert payload["threshold"] == pytest.approx(0.60)
    assert payload["classes"] == ["normal", "benign", "malignant"]
    assert payload["max_upload_mb"] == 2
    assert len(payload["models"]) == 1
    entry = payload["models"][0]
    assert entry["key"] == "resnet50_seed42"
    assert entry["is_default"] is True
    assert entry["backbone_label"] == "ResNet50"
    assert entry["seed"] == 42
    assert entry["metrics"]["confusion_matrix"][0][0] == 2

    submit(client, csrf)
    dashboard = client.get("/api/dashboard")
    assert dashboard.status_code == 200
    data = dashboard.json()
    stats = data["stats"]
    assert stats["total"] == 1
    assert stats["malignant"] == 1
    assert stats["low_confidence"] == 0
    assert stats["last_7_days"] == 1
    assert len(data["recent"]) == 1
    assert data["recent"][0]["accession"].startswith("CT-")
    assert data["evaluation"]["runs"][0]["run"] == "resnet50_seed42"
    assert data["evaluation"]["mean"]["accuracy"] == pytest.approx(0.8)
    assert data["evaluation"]["std"]["accuracy"] == pytest.approx(0.0)
    assert data["dataset"]["counts"] == {"normal": 1, "benign": 1, "malignant": 1}
    assert data["dataset"]["total"] == 3
    assert data["dataset"]["source"] == "splits_resnet50_seed42.csv"


# --------------------------------------------------------------------- imaging unit tests
def test_sanitize_upload_accepts_and_reencodes():
    original = make_ct_jpeg()
    clean = sanitize_upload(original, max_bytes=2 * 1024 * 1024)
    assert clean.png_bytes.startswith(b"\x89PNG")
    assert clean.width == 256 and clean.height == 256
    assert clean.format == "JPEG"
    assert clean.sha256 == hashlib.sha256(original).hexdigest()


@pytest.mark.parametrize(
    "payload,needle",
    [
        (b"", "empty"),
        (b"plain text, not an image", "not a valid JPG or PNG"),
        (make_jpeg(size=(32, 32), fmt="PNG"), "too small"),
        (make_jpeg(fmt="GIF"), "Only JPG and PNG"),
        (make_color_jpeg(), "does not look like a chest CT slice"),
        (make_document_jpeg(), "does not look like a chest CT slice"),
        (make_jpeg(size=(256, 256), mode="L"), "does not look like a chest CT slice"),
    ],
    ids=["empty", "text", "tiny", "gif", "colour-photo", "document", "blank-grey"],
)
def test_sanitize_upload_rejects_bad_input(payload, needle):
    with pytest.raises(UploadError) as excinfo:
        sanitize_upload(payload, max_bytes=2 * 1024 * 1024)
    assert needle in str(excinfo.value)
