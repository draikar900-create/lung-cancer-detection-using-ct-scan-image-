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
if not (target.exists() and target.stat().st_size >= MODEL_MIN_BYTES):
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".download")
        with urllib.request.urlopen(MODEL_URL, timeout=300) as resp, open(tmp, "wb") as out:
            shutil.copyfileobj(resp, out)
        if tmp.stat().st_size < MODEL_MIN_BYTES:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("The model download was incomplete.")
        tmp.replace(target)
    except Exception as exc:
        raise RuntimeError(
            "The trained model could not be downloaded. "
            f"Check your internet connection and reload the page. ({exc})"
        ) from exc

runpy.run_path(str(ROOT / "app" / "app.py"), run_name="__main__")
