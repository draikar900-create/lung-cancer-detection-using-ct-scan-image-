"""Model catalogue, evaluation summaries, real inference, and Grad-CAM overlay."""
from __future__ import annotations

import csv
import json
import re
import statistics
import threading
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from backend.config import Settings

CLASS_NAMES = ["normal", "benign", "malignant"]
BACKBONE_LABELS = {
    "resnet50": "ResNet50",
    "efficientnetb0": "EfficientNetB0",
    "densenet121": "DenseNet121",
}
METRIC_FIELDS = [
    "accuracy",
    "macro_f1",
    "macro_roc_auc",
    "malignant_recall",
    "benign_recall",
    "normal_recall",
]


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _backbone_from_key(key: str) -> str:
    return next((name for name in BACKBONE_LABELS if name in key), "unknown")


def _seed_from_key(key: str) -> int | None:
    match = re.search(r"seed(\d+)", key)
    return int(match.group(1)) if match else None


def _metrics_view(metrics: dict[str, Any] | None) -> dict[str, Any] | None:
    if not metrics:
        return None
    per_class = metrics.get("per_class", {})
    view: dict[str, Any] = {
        "accuracy": metrics.get("accuracy"),
        "macro_f1": metrics.get("macro_f1"),
        "macro_roc_auc": metrics.get("macro_roc_auc"),
        "confusion_matrix": metrics.get("confusion_matrix"),
        "n_test": metrics.get("n_test"),
        "split_mode": metrics.get("split_mode"),
        "per_class": per_class,
        "malignant_recall": per_class.get("malignant", {}).get("recall"),
        "benign_recall": per_class.get("benign", {}).get("recall"),
        "normal_recall": per_class.get("normal", {}).get("recall"),
    }
    return view


def build_model_catalog(settings: Settings) -> list[dict[str, Any]]:
    """List trained model files that have a matching metrics file or are loadable by name."""
    models: list[dict[str, Any]] = []
    for path in sorted(settings.models_dir.glob("*.keras")):
        key = path.stem
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", key):
            continue
        backbone = _backbone_from_key(key)
        if backbone == "unknown":
            continue
        seed = _seed_from_key(key)
        raw_metrics = _read_json(settings.results_dir / f"metrics_{key}.json")
        metrics = _metrics_view(raw_metrics)
        label = BACKBONE_LABELS[backbone]
        display_name = f"{label}" + (f" · seed {seed}" if seed is not None else "")
        models.append({
            "key": key,
            "filename": path.name,
            "backbone": backbone,
            "backbone_label": label,
            "seed": seed,
            "display_name": display_name,
            "size_mb": round(path.stat().st_size / (1024 * 1024), 1),
            "metrics": metrics,
        })

    models.sort(key=lambda item: (
        0 if item["seed"] == 42 else 1,
        item["seed"] if item["seed"] is not None else 9999,
        item["filename"],
    ))
    for index, item in enumerate(models):
        item["is_default"] = index == 0
    return models


def summarize_evaluation(settings: Settings) -> dict[str, Any]:
    """Aggregate the per-run metrics files into runs, mean, and sample standard deviation."""
    runs: list[dict[str, Any]] = []
    for path in sorted(settings.results_dir.glob("metrics_*.json")):
        raw = _read_json(path)
        if not raw:
            continue
        run = path.stem.replace("metrics_", "")
        view = _metrics_view(raw) or {}
        runs.append({
            "run": run,
            "backbone": _backbone_from_key(run),
            "seed": _seed_from_key(run),
            "split_mode": view.get("split_mode"),
            "n_test": view.get("n_test"),
            **{field: view.get(field) for field in METRIC_FIELDS},
        })
    runs.sort(key=lambda item: (item["seed"] if item["seed"] is not None else 9999, item["run"]))

    mean: dict[str, float] = {}
    std: dict[str, float] = {}
    for field in METRIC_FIELDS:
        values = [float(run[field]) for run in runs if run.get(field) is not None]
        if values:
            mean[field] = round(statistics.mean(values), 4)
            std[field] = round(statistics.stdev(values), 4) if len(values) > 1 else 0.0
    return {"runs": runs, "mean": mean, "std": std}


def dataset_summary(settings: Settings) -> dict[str, Any]:
    """Count slices per class from the saved split files, with a dataset-folder fallback."""
    counts = {name: 0 for name in CLASS_NAMES}
    source = None
    split_files = sorted(settings.results_dir.glob("splits_*.csv"))
    if split_files:
        try:
            with split_files[0].open("r", encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle):
                    label = (row.get("label") or "").strip().lower()
                    if label in counts:
                        counts[label] += 1
            if sum(counts.values()) > 0:
                source = split_files[0].name
        except OSError:
            counts = {name: 0 for name in CLASS_NAMES}

    if source is None:
        try:
            import config

            for label, folder in config.CLASS_FOLDERS.items():
                folder_path = Path(config.DATA_DIR) / folder
                if folder_path.is_dir():
                    counts[label] = sum(
                        1 for item in folder_path.iterdir()
                        if item.is_file() and item.suffix.lower() in {".jpg", ".jpeg", ".png"}
                    )
            if sum(counts.values()) > 0:
                source = "dataset folder"
        except Exception:
            counts = {name: 0 for name in CLASS_NAMES}

    return {
        "counts": counts,
        "total": sum(counts.values()),
        "patients": 110 if sum(counts.values()) == 1097 else None,
        "source": source,
    }


def render_overlay(image_uint8: np.ndarray, heatmap: np.ndarray, size: int = 448, max_alpha: float = 0.66) -> Image.Image:
    """Blend a Grad-CAM heatmap onto a CT slice using a Jet colour scale.

    Transparent areas stay unchanged, so the overlay only highlights regions
    that contributed to the model output.
    """
    array = np.asarray(image_uint8, dtype=np.uint8)
    if array.ndim == 2:
        array = np.stack([array] * 3, axis=-1)
    if array.ndim != 3 or array.shape[2] < 3:
        raise ValueError("Image must have shape (H, W, 3)")
    array = array[..., :3]

    base = Image.fromarray(array).resize((size, size), Image.Resampling.LANCZOS)
    heat = np.asarray(heatmap, dtype=np.float32)
    heat = np.nan_to_num(heat, nan=0.0, posinf=1.0, neginf=0.0)
    heat = np.clip(heat, 0.0, 1.0)
    heat_img = Image.fromarray((heat * 255).astype(np.uint8)).resize((size, size), Image.Resampling.BILINEAR)
    heat_small = np.asarray(heat_img, dtype=np.float32) / 255.0

    from matplotlib import colormaps

    rgba = colormaps["jet"](heat_small, bytes=True)
    colour_arr = rgba[..., :3].astype(np.float32)

    base_arr = np.asarray(base, dtype=np.float32)
    alpha = (heat_small ** 0.7) * max_alpha
    blended = base_arr * (1.0 - alpha[..., None]) + colour_arr * alpha[..., None]
    return Image.fromarray(np.clip(blended, 0, 255).astype(np.uint8))


class RealPredictor:
    """Thread-safe wrapper around the repository's trained Keras models.

    One model is kept in memory at a time so the server stays within a modest
    memory budget. TensorFlow is imported lazily, which keeps API unit tests
    fast and independent of the model runtime.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.Lock()
        self._loaded_key: str | None = None
        self._loaded: tuple[Any, Any] | None = None

    def _load(self, model_key: str):
        catalog = {item["key"] for item in build_model_catalog(self.settings)}
        if model_key not in catalog:
            raise ValueError(f"Unknown model key: {model_key}")
        backend_dir = (self.settings.models_dir / f"{model_key}.keras").resolve()
        if backend_dir.parent != self.settings.models_dir.resolve():
            raise ValueError("Model path escapes the models directory")

        import tensorflow as tf
        from src.model import BACKBONES
        from src.train import FocalLossFn

        backbone = _backbone_from_key(model_key)
        model = tf.keras.models.load_model(str(backend_dir), custom_objects={"FocalLossFn": FocalLossFn})
        _, preprocess = BACKBONES[backbone]
        return model, preprocess

    def predict(self, model_key: str, image_bytes: bytes) -> dict[str, Any]:
        from src.predict import predict as run_predict

        with self._lock:
            if self._loaded_key != model_key or self._loaded is None:
                self._loaded = None
                self._loaded_key = None
                self._loaded = self._load(model_key)
                self._loaded_key = model_key
            model, preprocess = self._loaded
            return run_predict(model, preprocess, image_bytes, with_heatmap=True)
