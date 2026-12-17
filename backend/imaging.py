"""Safe handling of uploaded CT slice images."""
from __future__ import annotations

import hashlib
import io
import re
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png"}
MIN_DIMENSION = 64
MAX_DIMENSION = 4096
Image.MAX_IMAGE_PIXELS = 20_000_000

# Appearance limits for a chest CT slice. They are calibrated on the project's
# IQ-OTHNCCD dataset: grayscale, roughly square, mid-dark tone, dark border,
# brighter centre, and roughly symmetric.
MIN_ASPECT = 0.85
MAX_ASPECT = 1.75
MAX_COLOR_FRACTION = 0.01
MAX_MEAN_SATURATION = 0.03
MIN_MEAN_LUMA = 0.18
MAX_MEAN_LUMA = 0.75
MIN_LUMA_STD = 0.10
MAX_LUMA_STD = 0.45
MAX_BRIGHT_FRACTION = 0.55
MIN_SYMMETRY = 0.10
NOT_CT_MESSAGE = (
    "This image does not look like a chest CT slice. "
    "Upload one grayscale axial chest CT slice (JPG or PNG)."
)


class UploadError(ValueError):
    """A user-facing problem with an uploaded image."""


@dataclass(frozen=True)
class SanitizedImage:
    png_bytes: bytes
    width: int
    height: int
    format: str
    sha256: str


def clean_filename(raw: str | None) -> str:
    name = Path((raw or "upload.png").replace("\\", "/")).name
    name = re.sub(r"[^A-Za-z0-9._() -]", "_", name).strip(" .")
    return (name or "upload.png")[:120]


def _looks_like_ct(rgb: Image.Image) -> bool:
    """Screen an image for the appearance of a chest CT slice.

    This is a heuristic check, not a diagnosis. It rejects colour images,
    documents, blank images, and badly shaped images. It cannot prove that an
    image shows lungs.
    """
    width, height = rgb.size
    if not (MIN_ASPECT <= width / height <= MAX_ASPECT):
        return False

    sample = rgb.resize((256, 256), Image.Resampling.BILINEAR)
    pixels = np.asarray(sample, dtype=np.float32) / 255.0
    channels = pixels[..., :3]
    high = channels.max(axis=-1)
    low = channels.min(axis=-1)
    saturation = np.where(high > 0, (high - low) / np.maximum(high, 1e-6), 0.0)
    if float((saturation > 0.15).mean()) > MAX_COLOR_FRACTION:
        return False
    if float(saturation.mean()) > MAX_MEAN_SATURATION:
        return False

    luma = channels.mean(axis=-1)
    mean = float(luma.mean())
    if not (MIN_MEAN_LUMA <= mean <= MAX_MEAN_LUMA):
        return False
    std = float(luma.std())
    if not (MIN_LUMA_STD <= std <= MAX_LUMA_STD):
        return False
    if float((luma > 0.80).mean()) > MAX_BRIGHT_FRACTION:
        return False

    border = np.concatenate([
        luma[:12, :].ravel(), luma[-12:, :].ravel(),
        luma[:, :12].ravel(), luma[:, -12:].ravel(),
    ])
    if float(border.mean()) >= mean:
        return False

    left = luma[:, :128]
    right = luma[:, ::-1][:, :128]
    if left.std() < 1e-4 or right.std() < 1e-4:
        return False
    if float(np.corrcoef(left.ravel(), right.ravel())[0, 1]) < MIN_SYMMETRY:
        return False
    return True


def sanitize_upload(data: bytes, max_bytes: int) -> SanitizedImage:
    """Validate an upload and re-encode it as a clean RGB PNG.

    Validation happens on the decoded pixels, not just on the file extension.
    The original bytes are never written to disk or passed to the model.
    """
    if not data:
        raise UploadError("The uploaded file is empty.")
    if len(data) > max_bytes:
        raise UploadError(f"The image is larger than the {max_bytes // (1024 * 1024)} MB limit.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                fmt = probe.format
                if fmt not in ALLOWED_FORMATS:
                    raise UploadError("Only JPG and PNG images are accepted.")
                probe.seek(0)
                probe.load()
                rgb = ImageOps.exif_transpose(probe).convert("RGB")
    except UploadError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning,
            OSError, SyntaxError, ValueError) as exc:
        raise UploadError("The file is not a valid JPG or PNG image.") from exc

    width, height = rgb.size
    if width < MIN_DIMENSION or height < MIN_DIMENSION:
        raise UploadError(f"The image is too small. Use at least {MIN_DIMENSION} x {MIN_DIMENSION} pixels.")
    if width > MAX_DIMENSION or height > MAX_DIMENSION:
        raise UploadError(f"The image is too large. Use at most {MAX_DIMENSION} x {MAX_DIMENSION} pixels.")
    if not _looks_like_ct(rgb):
        raise UploadError(NOT_CT_MESSAGE)

    out = io.BytesIO()
    rgb.save(out, format="PNG", optimize=False)
    return SanitizedImage(
        png_bytes=out.getvalue(),
        width=width,
        height=height,
        format=fmt,
        sha256=hashlib.sha256(data).hexdigest(),
    )
