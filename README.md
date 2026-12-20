# Lung Cancer CT Slice Classification — PulmoAI

Mini project (now): classify a chest CT slice as **normal**, **benign** or **malignant** using transfer learning, with honest evaluation, Grad-CAM explanations, and a local web application for research use.

Major project (next year): extend the same code to **nodule detection on LUNA16 / LIDC-IDRI** (3D CT volumes), add a 3D model and a deployed web app.

> **Research prototype. Not a medical device. Not for diagnosis.**
> The web app design aligns with common healthcare security and software standards, but it holds **no certification or regulatory clearance**. See `docs/PROJECT_PLAN.md` for the full plan, wireframes, technical specifications, and compliance gap list.

---

## 1. Project structure

```
lung_cancer_ct_project/
├── README.md              this file: structure, run order, limits
├── requirements.txt       Python packages
├── config.py              all paths, hyperparameters and class names (edit here)
├── backend/               FastAPI web backend (PulmoAI)
│   ├── main.py            app, routes, security headers, CSRF, lifespan cleanup
│   ├── config.py          settings from environment or .env
│   ├── security.py        PBKDF2 passwords, session tokens, login throttle
│   ├── database.py        SQLite: users, sessions, analyses, audit logs
│   ├── imaging.py         upload validation and safe PNG re-encode
│   └── inference.py       model catalogue, metrics summary, Grad-CAM overlay
├── frontend/              single-page web UI (HTML, CSS, JS; no build step)
├── docs/
│   └── PROJECT_PLAN.md    project plan, wireframes, technical specifications
├── .env.example           template for local settings
├── data/
│   ├── README.md          where the dataset goes and the exact folder names
│   ├── raw/               the three class folders from the dataset (not in git)
│   └── patient_map.csv    optional: filename,patient_id (enables patient-grouped split)
├── src/
│   ├── data.py            step 1: find images, labels, patient IDs, honest splits
│   ├── model.py           step 2: transfer-learning models, input pipeline
│   ├── train.py           step 3: train (head, then fine-tune), save best model, test it
│   ├── evaluate.py        step 4: precision, recall, F1, confusion matrix, ROC-AUC, summary
│   ├── gradcam.py         step 5: Grad-CAM heatmaps (where the model looked)
│   └── predict.py         step 6: predict one slice, with a low-confidence flag
├── app/
│   └── app.py             legacy Streamlit demo (upload, predict, heatmap, disclaimer)
├── tests/
│   ├── test_data.py       checks for the data and split code (no dataset needed)
│   └── test_api.py        backend API and security tests (fake predictor, no TensorFlow)
├── models/                saved checkpoints, one per model and seed (created by train)
├── results/               splits, predictions, metrics, confusion matrices, summary.csv
└── var/                   runtime data: pulmoai.db and private images (not in git)
```

## 2. What each step does, in order

| Step | File | Input | Output | Why it matters |
|---|---|---|---|---|
| 1. Data | `src/data.py` | class folders | manifest + split column | Avoids leakage. Grouped by patient when IDs exist |
| 2. Model | `src/model.py` | backbone name | ResNet50 / EfficientNet / DenseNet + head | Transfer learning from ImageNet |
| 3. Train | `src/train.py` | manifest, config | `models/*.keras`, `results/history_*.json` | Head first, then fine-tune. Class weights for benign |
| 4. Evaluate | `src/evaluate.py` | test split | `results/metrics_*.json`, confusion PNG | Per-class recall, not accuracy alone |
| 5. Explain | `src/gradcam.py` | model + image | heatmap overlay | Checks the model looks at the lung, not labels or borders |
| 6. Predict | `src/predict.py` | one image | label, probabilities, low-confidence flag | Used by the app and for single-image checks |
| 7. Web app | `backend/` + `frontend/` | upload | result page, records, audit | Working research application (primary) |
| 7b. Demo | `app/app.py` | upload | result page | Legacy Streamlit demo |

## 3. How to run

### Option A: Google Colab (training, free GPU)

```python
# Cell 1: get the code and install packages
!git clone <your-repo-url> lung_cancer_ct_project    # or upload the folder
%cd lung_cancer_ct_project
!pip install -q -r requirements.txt

# Cell 2: put the dataset in data/raw/ (see data/README.md), then run
!python -m src.train --backbone resnet50 --seed 42
!python -m src.train --backbone resnet50 --seed 7
!python -m src.train --backbone resnet50 --seed 2024
!python -m src.evaluate                       # prints mean and spread across seeds
```

Repeat with `--backbone efficientnetb0` and `--backbone densenet121` to compare models with the same seeds.

### Option B: local machine (training and tests)

```bash
pip install -r requirements.txt
python -m pytest -q                            # data + API tests, no dataset or model needed
python -m src.train --backbone resnet50 --seed 42
streamlit run streamlit_app.py                 # demo at http://localhost:8501
```

### Option B2: public Streamlit demo (Streamlit Community Cloud)

`streamlit_app.py` downloads the trained model (`models/resnet50_seed2024.keras`) from the GitHub release `model-v1` one time, then starts `app/app.py`. The model is not stored in Git because it is 213 MB.

1. Sign in at <https://share.streamlit.io/> with GitHub. You need admin rights on the repository you deploy from (use your fork if needed).
2. Click **Create app** > **Yup, I have an app**.
3. Repository: your repository · Branch: `main` · Main file path: `streamlit_app.py`.
4. In **Advanced settings**, choose Python 3.12 and click **Deploy**.

The app gets a public address like `https://<name>.streamlit.app`. Anyone with the link can open it. Apps sleep after 12 hours without visitors; a visitor can wake the app with one click. Requirements in `requirements.txt` use `tensorflow-cpu==2.18.1` for this host.

### Option C: local web application (PulmoAI)

Requirements: Python with the packages in `requirements.txt` (FastAPI, Uvicorn, TensorFlow, Pillow, matplotlib) and at least one model file in `models/`.

```bash
# one-time setup (use the project virtual environment if you have one)
.venv/Scripts/python.exe -m pip install -r requirements.txt      # Windows
cp .env.example .env                                             # change the password in .env
.venv/Scripts/python.exe -m backend.main                         # Windows
# Linux/macOS: .venv/bin/python -m backend.main
```

Then open **http://127.0.0.1:8000**.

**Default local account (development only):** username `clinician`, password `ChangeMe-Local-Only-2026!`.
The account is created on first start from `.env` (`PULMOAI_CLINICIAN_USER`, `PULMOAI_CLINICIAN_PASSWORD`, `PULMOAI_CLINICIAN_NAME`, `PULMOAI_SEED_ROLE`). Change the password in `.env` **before** first start, and never reuse this default on a shared or networked machine. In `PULMOAI_ENV=production` there is no default password and the server refuses to start without one.

Pages: **Overview**, **New analysis** (patient form, image upload, model choice, research-use attestation), **Result** (class, probability bars, original slice + Grad-CAM overlay, metadata, delete), **Records** (search, filter, paging), **Model performance** (mean ± SD, runs, confusion matrix, per-class metrics), **Audit trail**.

Runtime files: `var/pulmoai.db` (SQLite) and `var/private/images|heatmaps/*.png`. Both are git-ignored. Analyses older than `PULMOAI_RETENTION_DAYS` (default 30) are removed at start-up with their image files.

API docs (development only): `http://127.0.0.1:8000/api/docs`.

### Web application security and safety notes

- Passwords use PBKDF2-SHA256 (600,000 iterations). Sessions use an HttpOnly, SameSite=Strict cookie; the database stores only the token hash.
- Every create and delete needs the session CSRF token. All data and image routes need a signed-in session.
- Uploads are checked by decoding the pixels (JPG/PNG only, 64–4096 px, max 10 MB, decompression-bomb guard), must look like a grayscale axial chest CT slice (colour images, documents, and blank images are rejected), and are re-encoded to a new PNG. The original bytes are never stored or sent to the model.
- Frontend has no inline scripts or styles and loads nothing from external hosts. The server sends a strict Content-Security-Policy and other security headers.
- Every sign-in, failure, create, delete and cleanup is written to the audit trail. Clinicians see their own events; the `admin` role sees the whole workspace.
- The app is a research prototype. It is **not** a medical device, **not** validated for clinical use, and **not** certified against HIPAA, GDPR, the EU AI Act or any medical device standard. For any real deployment, read sections 10.3 and 11 of `docs/PROJECT_PLAN.md`.

### Useful switches

| Want | Do |
|---|---|
| Faster training run, no fine-tuning | `python -m src.train --backbone resnet50 --seed 42 --no-finetune` |
| Data somewhere else | `LC_DATA_DIR=/path/to/folder python -m src.train ...` |
| Patient-grouped split | create `data/patient_map.csv` with columns `filename,patient_id` |
| Predict one image | `python -m src.predict path/to/slice.jpg --model models/resnet50_seed42.keras` |
| Change web app port or limits | edit `.env`: `PULMOAI_PORT`, `PULMOAI_MAX_UPLOAD_MB`, `PULMOAI_RETENTION_DAYS`, `PULMOAI_SESSION_HOURS` |

## 4. Evaluation rules (keep these in the report)

1. Report **per-class precision, recall and F1**, the **confusion matrix**, and **macro ROC-AUC**. Do not report accuracy alone.
2. Run each model with **3 seeds** and report mean and standard deviation (`results/summary.csv`).
3. Say which split was used. `split_mode` in every result file is either `patient_grouped` or `slice_level`.
4. A `slice_level` result can be inflated if one patient's slices fall in both train and test. Say so in the limitations.
5. Test the model on a **second dataset** before claiming it generalises (planned for the major).

Current ResNet50 results (3 seeds, slice-level split, `n_test = 165`): accuracy 0.8586 ± 0.0630, macro F1 0.7874 ± 0.0706, macro ROC-AUC 0.9705 ± 0.0156, malignant recall 0.9683 ± 0.0182, benign recall 0.7963 ± 0.0320. These numbers are probably optimistic because of the slice-level split.

## 5. Known limits

- The IQ-OTH/NCCD dataset has 110 patients and roughly 11 slices per patient in the copy checked. Slice-level results overstate performance.
- The class folder is named `Bengin cases` in the download. `config.py` uses that exact spelling.
- The data is one hospital and one scanner. Results may not transfer to other scanners or populations.
- Images are stored as RGB, but CT is greyscale. The three channels are probably copies.
- Pretrained weights need internet on first run. Colab has it.
- No clinical validation has been done.
- The web app runs as a single process with one local account seeded from `.env`. It has no sign-up page, no MFA, no HTTPS and no encryption at rest; use it only on a trusted local machine. Production hardening items are listed in `docs/PROJECT_PLAN.md`.

## 6. Mapping to a college report

| Report section | Where the content comes from |
|---|---|
| Problem and motivation | Lung cancer resource guide PDF (sections 1 and 2) |
| Dataset | `data/README.md`, the counts from `results/splits_*.csv` |
| Method | `src/model.py`, `src/train.py`, `config.py` |
| Results | `results/summary.csv`, `results/confusion_*.png`, `results/metrics_*.json` |
| Explainability | Grad-CAM examples from `src/gradcam.py` and the result page |
| Limitations | section 5 above |
| Demo | Web app (`backend/` + `frontend/`), or `app/app.py` screenshot |
| Design and specs | `docs/PROJECT_PLAN.md` (wireframes, API, data model, security, compliance alignment) |
| Future work | major roadmap: LUNA16 nodule detection, 3D model, second-dataset test |
