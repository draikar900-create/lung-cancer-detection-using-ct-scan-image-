
"""
PulmoAI - Lung CT Classification Research Prototype

Run from the project folder:
    streamlit run app/app.py
"""

import sys
from pathlib import Path

import numpy as np
import streamlit as st
import tensorflow as tf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
from src.model import BACKBONES
from src.predict import predict
from src.gradcam import overlay
from src.train import FocalLossFn  # custom loss, needed to load trained models


# --------------------------------------------------
# PAGE CONFIGURATION
# --------------------------------------------------

st.set_page_config(
    page_title="PulmoAI | Lung CT Analysis",
    page_icon="🫁",
    layout="wide"
)


# --------------------------------------------------
# CUSTOM DESIGN - CSS
# --------------------------------------------------

st.markdown("""
<style>

@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

.stApp {
    background: #07111f;
    color: #e5edf5;
    font-family: 'Inter', sans-serif;
}

header[data-testid="stHeader"] {
    background: transparent;
}

.block-container {
    max-width: 1250px;
    padding-top: 2rem;
    padding-bottom: 3rem;
}

[data-testid="stSidebar"] {
    background: #0c1929;
    border-right: 1px solid #203449;
}

[data-testid="stSidebar"] * {
    color: #dce8f2;
}

.hero {
    background: linear-gradient(120deg, #10283a, #0d1b2b);
    border: 1px solid #1d4654;
    border-radius: 20px;
    padding: 35px;
    margin-bottom: 25px;
}

.hero-label {
    color: #40d6bd;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 3px;
    margin-bottom: 12px;
}

.hero h1 {
    color: #f1f7fb;
    font-size: 38px;
    font-weight: 800;
    margin-bottom: 10px;
}

.hero p {
    color: #a8bdce;
    font-size: 15px;
    line-height: 1.8;
}

.section-title {
    color: #f0f6fb;
    font-size: 21px;
    font-weight: 700;
    margin-top: 20px;
    margin-bottom: 15px;
}

.info-card {
    background: #102135;
    border: 1px solid #223b50;
    border-radius: 15px;
    padding: 22px;
    margin-bottom: 15px;
}

.info-card h3 {
    color: #40d6bd;
    font-size: 15px;
    margin-bottom: 10px;
}

.info-card p {
    color: #b4c5d4;
    font-size: 13px;
    line-height: 1.7;
}

.result-card {
    background: linear-gradient(135deg, #103b40, #102638);
    border: 1px solid #26776f;
    border-radius: 17px;
    padding: 25px;
    margin-bottom: 20px;
}

.result-label {
    color: #70e6d1;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 2px;
}

.result-value {
    color: white;
    font-size: 30px;
    font-weight: 800;
    margin-top: 8px;
}

.small-text {
    color: #9fb4c5;
    font-size: 12px;
}

.footer {
    text-align: center;
    color: #71879a;
    font-size: 12px;
    border-top: 1px solid #203449;
    padding-top: 25px;
    margin-top: 50px;
}

.stButton > button {
    background: #20bda7;
    color: #06151e;
    border: none;
    border-radius: 9px;
    font-weight: 700;
}

.stButton > button:hover {
    background: #48d9c2;
    color: #06151e;
}

[data-testid="stFileUploader"] {
    background: #102135;
    border: 1px dashed #347b83;
    border-radius: 14px;
    padding: 15px;
}

[data-testid="stMetric"] {
    background: #102135;
    border: 1px solid #223b50;
    padding: 15px;
    border-radius: 12px;
}

[data-testid="stMetricValue"] {
    color: #40d6bd;
}

h1, h2, h3 {
    color: #f0f6fb;
}

</style>
""", unsafe_allow_html=True)


# --------------------------------------------------
# MODEL LOADING - ORIGINAL LOGIC
# --------------------------------------------------

@st.cache_resource
def load(model_path):
    backbone = next(
        k for k in BACKBONES
        if k in Path(model_path).name
    )

    _, pre = BACKBONES[backbone]

    return tf.keras.models.load_model(model_path, custom_objects={"FocalLossFn": FocalLossFn}), pre


# --------------------------------------------------
# SIDEBAR
# --------------------------------------------------

with st.sidebar:

    st.markdown("## 🫁 PulmoAI")

    st.caption("LUNG CT RESEARCH PLATFORM")

    st.markdown("---")

    st.markdown("### Navigation")

    st.markdown("🏠 Overview")
    st.markdown("🔬 CT Scan Analysis")
    st.markdown("📊 Prediction Results")
    st.markdown("🧠 Grad-CAM Visualization")

    st.markdown("---")

    st.markdown("### Model Configuration")

    models_found = sorted(
        config.MODELS_DIR.glob("*.keras")
    )

    if not models_found:
        st.error(
            "No trained model found in models/. "
            "Run src.train first."
        )
        st.stop()

    choice = st.selectbox(
        "Select trained model",
        models_found,
        format_func=lambda p: p.name
    )

    st.markdown("---")

    st.markdown("### About")

    st.caption(
        "An educational research prototype for "
        "three-class lung CT image classification."
    )


# --------------------------------------------------
# MAIN HERO SECTION
# --------------------------------------------------

st.html("""
<div class="hero">
    <div class="hero-label">
        AI-POWERED MEDICAL IMAGE RESEARCH
    </div>

    <h1>Lung CT Analysis Platform</h1>

    <p>
        Upload a lung CT image to explore the classification
        result, model probabilities and Grad-CAM visualization.
        This platform uses your existing trained ResNet50 model.
    </p>
</div>
""")


# --------------------------------------------------
# MEDICAL DISCLAIMER
# --------------------------------------------------

st.warning(
    "Research prototype only. Not a medical device and "
    "not intended for diagnosis. A qualified radiologist "
    "or oncologist must review every result."
)


# --------------------------------------------------
# UPLOAD SECTION
# --------------------------------------------------

st.markdown(
    '<div class="section-title">01 — CT Scan Upload</div>',
    unsafe_allow_html=True
)

left, right = st.columns([1.5, 1])

with left:

    st.markdown("""
    <div class="info-card">
        <h3>Upload CT Image</h3>
        <p>
            Select a lung CT slice in JPG, JPEG or PNG format.
            The existing trained model will process your image.
        </p>
    </div>
    """, unsafe_allow_html=True)

    file = st.file_uploader(
        "Choose your CT scan image",
        type=["jpg", "jpeg", "png"]
    )

with right:

    st.markdown("""
    <div class="info-card">
        <h3>Supported Image Formats</h3>
        <p>
            JPG<br>
            JPEG<br>
            PNG
        </p>
        <h3>Classification Categories</h3>
        <p>
            Normal · Benign · Malignant
        </p>
    </div>
    """, unsafe_allow_html=True)


# --------------------------------------------------
# PREDICTION SECTION - ORIGINAL LOGIC
# --------------------------------------------------

if file is not None:

    st.markdown("---")

    st.markdown(
        '<div class="section-title">02 — CT Scan Analysis</div>',
        unsafe_allow_html=True
    )

    with st.spinner("Analyzing CT scan using your trained model..."):

        model, pre = load(str(choice))

        result = predict(
            model,
            pre,
            file.getvalue(),
            with_heatmap=True
        )

    # ----------------------------------------------
    # INPUT IMAGE AND PREDICTION
    # ----------------------------------------------

    image_col, result_col = st.columns([1, 1.2])

    with image_col:

        st.markdown("### Uploaded CT Image")

        st.image(
            result["image"],
            caption="Input CT image (resized)",
            width=350
        )

    with result_col:

        st.markdown("### Classification Result")

        st.html(f"""
        <div class="result-card">

            <div class="result-label">
                MODEL PREDICTION
            </div>

            <div class="result-value">
                {result["label"]}
            </div>

            <p style="color:#b8d5d2;">
                Confidence: {result["confidence"]:.2%}
            </p>

        </div>
        """)

        if result["low_confidence"]:

            st.warning(
                f"Low confidence (below "
                f"{config.LOW_CONFIDENCE:.0%}). "
                "The model is unsure. Do not rely on this result."
            )

    # ----------------------------------------------
    # PROBABILITY SECTION
    # ----------------------------------------------

    st.markdown("---")

    st.markdown(
        '<div class="section-title">03 — Class Probabilities</div>',
        unsafe_allow_html=True
    )

    st.markdown(
        "Probability scores produced by the existing model."
    )

    st.bar_chart(result["probabilities"])

    # ----------------------------------------------
    # GRAD-CAM SECTION
    # ----------------------------------------------

    st.markdown("---")

    st.markdown(
        '<div class="section-title">04 — Grad-CAM Visualization</div>',
        unsafe_allow_html=True
    )

    st.markdown("""
    <div class="info-card">
        <h3>Model Attention Visualization</h3>
        <p>
            Grad-CAM highlights image regions that contributed
            to the model's prediction. It is an explanatory
            visualization, not a confirmed tumour segmentation.
        </p>
    </div>
    """, unsafe_allow_html=True)

    heatmap_image = overlay(
        result["image"].astype(np.uint8),
        result["heatmap"]
    )

    st.image(
        heatmap_image,
        caption="Grad-CAM: Model attention visualization",
        width=450
    )

else:

    st.markdown("---")

    st.info(
        "Upload a CT scan image above to see its prediction, "
        "probability scores and Grad-CAM visualization."
    )


# --------------------------------------------------
# FOOTER
# --------------------------------------------------

st.html("""
<div class="footer">

    <p><b>PulmoAI — Lung CT Research Prototype</b></p>

    <p>
        Educational and research purposes only.
        Not intended to replace professional medical evaluation.
    </p>

</div>
""")
