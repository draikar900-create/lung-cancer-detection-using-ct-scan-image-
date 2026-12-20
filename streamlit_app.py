"""
Streamlit Community Cloud entry point for PulmoAI.

Run locally:
    streamlit run streamlit_app.py

The trained model is too large for GitHub. This file downloads it from the
GitHub release once, then starts the app in app/app.py.
"""
import runpy
import shutil
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODEL_NAME = "resnet50_seed2024.keras"
MODEL_URL = (
    "https://github.com/malteshuk0061-cmyk/lung-cancer-detection-using-ct-scan-image-"
    "/releases/download/model-v1/resnet50_seed2024.keras"
)
MODEL_MIN_BYTES = 100_000_000

# Do not call any Streamlit command here: app/app.py must call
# st.set_page_config() first.
target = ROOT / "models" / MODEL_NAME


def _model_ready() -> bool:
    return target.exists() and target.stat().st_size >= MODEL_MIN_BYTES


if not _model_ready():
    tmp = target.with_name(f"{MODEL_NAME}.{uuid.uuid4().hex}.download")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(MODEL_URL, timeout=300) as resp, open(tmp, "wb") as out:
            shutil.copyfileobj(resp, out)
        if not _model_ready():
            if tmp.stat().st_size < MODEL_MIN_BYTES:
                raise RuntimeError("The model download was incomplete.")
            try:
                tmp.replace(target)
            except FileNotFoundError:
                # Another session finished the same download first. Use its file.
                if not _model_ready():
                    raise
    except Exception as exc:
        raise RuntimeError(
            "The trained model could not be downloaded. "
            f"Check your internet connection and reload the page. ({exc})"
        ) from exc
    finally:
        tmp.unlink(missing_ok=True)

runpy.run_path(str(ROOT / "app" / "app.py"), run_name="__main__")
