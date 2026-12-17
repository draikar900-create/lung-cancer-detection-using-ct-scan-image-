# PulmoAI — Project Plan, Wireframes and Technical Specifications

**Project:** Lung CT slice classification web application (research prototype)
**Version:** 1.0
**Date:** 17 December 2026
**Status:** Implementation complete for local research use. Not a medical device. Not for diagnosis.

> This document describes what was built and why. Statements about standards and
> regulations describe **design alignment only**. No certification, clearance or
> compliance audit has been performed.

---

## 1. Executive summary

PulmoAI turns the existing lung CT research code into a complete local web application.
A clinician or researcher signs in, enters limited patient context, uploads one chest CT
slice (JPG or PNG), and receives:

- a predicted class: **normal**, **benign** or **malignant**;
- a calibrated probability for each class;
- a **Grad-CAM heatmap** that shows which regions influenced the prediction;
- a low-confidence flag when the top class is below 60%.

The system stores results in a local SQLite database, keeps images in private storage
that needs a signed-in session, records every important action in an audit trail, and
shows the model's real evaluation metrics (mean and spread across three seeds).

The backend is **FastAPI** (Python). The frontend is a plain **HTML/CSS/JavaScript**
single-page app with no build step and no external network requests. Inference uses the
repository's trained Keras models. The old Streamlit demo (`app/app.py`) stays as a legacy
tool.

**Honest position on safety and evidence.** The model reaches good test-split numbers
(macro ROC-AUC about 0.97), but those runs use slice-level splits on one small dataset
from one hospital. The numbers are probably optimistic. The app is built for research
and education. It must not be used to diagnose or treat patients.

---

## 2. Purpose, scope and intended use

### 2.1 Intended use

- **What it is:** a local decision-support *research* tool that classifies a single chest
  CT slice and explains the prediction with Grad-CAM.
- **Who uses it:** researchers, students and clinicians who review research outputs.
- **Where it runs:** one workstation or one local server inside a controlled network.
- **What the output means:** a signal for study and review. It is not a finding.

### 2.2 Out of scope (this release)

- Diagnosis, screening programmes or treatment decisions.
- 3D volume or nodule detection (planned for the major project on LUNA16 / LIDC-IDRI).
- Multi-user administration UI, self-service password reset, SSO, MFA.
- Cloud hosting, mobile native apps, DICOM/PACS integration.
- Real patient identifiers, FHIR/HL7 interfaces, external sharing of results.

### 2.3 Users and roles

| Role | Can sign in | Sees analyses | Sees audit trail | Can delete |
|---|---|---|---|---|
| `clinician` | yes | all workspace records | own account events | own records only |
| `admin` | yes | all workspace records | all workspace events | any record |

A first local account is created on first start from environment settings. There is no
sign-up page: new accounts are added by an administrator through the database.

### 2.4 Clinical workflow supported

1. Sign in with a local account.
2. Select **New analysis**.
3. Enter a **pseudonymous** patient reference, age, sex, and optional referring clinician
   and clinical indication.
4. Choose one of the trained models and upload one CT slice.
5. Confirm the research-use attestation.
6. Run the analysis. The result page opens with the class, probabilities, Grad-CAM image,
   image metadata and a low-confidence warning when relevant.
7. Review or delete the record later from **Records**. Records expire after 30 days by
   default.

---

## 3. Goals and success criteria

| Goal | Success measure | Status |
|---|---|---|
| End-to-end flow works with the real model | Upload a dataset image, get a saved result with overlay | Met (real inference checked with `resnet50_seed42`: `malignant 0.971`) |
| Medical-staff friendly UI | Clean layout, plain labels, clear disclaimers, responsive | Met (static review; usability test still open) |
| Safe by default | Hashed passwords, HttpOnly session cookie, CSRF checks, strict CSP, private images, audit trail | Met (covered by automated tests) |
| Honest reporting | Real metrics, mean ± SD across 3 seeds, slice-level split caveat shown in the UI | Met |
| Local and self-contained | No external CDN, fonts or analytics; one Python process | Met |
| Maintainable | Small modules, environment-based config, tests with a fake predictor | Met |

---

## 4. Requirements

### 4.1 Functional requirements

| ID | Requirement | Where |
|---|---|---|
| FR-01 | Sign in with username and password; sign out. | `POST /api/auth/login`, `POST /api/auth/logout` |
| FR-02 | Require a valid session for every data route and for image files. | `require_session` dependency |
| FR-03 | Show overview statistics and the five most recent analyses. | `GET /api/dashboard`, Overview page |
| FR-04 | List available trained models with real metrics. | `GET /api/models`, Model performance page |
| FR-05 | Create an analysis from patient fields and one image. | `POST /api/analyses` |
| FR-06 | Return predicted class, per-class probabilities, confidence, low-confidence flag. | `create_analysis` |
| FR-07 | Generate and store a Grad-CAM overlay for each analysis. | `render_overlay`, `/heatmap` route |
| FR-08 | Sanitize uploads: JPG/PNG only, 64–4096 px, max 10 MB, reject images that do not look like a grayscale axial chest CT slice, re-encode to PNG. | `backend/imaging.py` |
| FR-09 | Search, filter and page through saved analyses. | `GET /api/analyses?q=&label=&limit=&offset=` |
| FR-10 | Delete an analysis and its files (creator or admin only). | `DELETE /api/analyses/{id}` |
| FR-11 | Record audit events for sign-in, failures, create, delete, cleanup. | `audit_logs` table |
| FR-12 | Remove analyses older than the retention period on start-up. | lifespan cleanup |
| FR-13 | Show evaluation summary, per-run metrics, confusion matrix, per-class metrics. | Model performance page |
| FR-14 | Show a research-use notice on the login screen, result page and sidebar. | Frontend |
| FR-15 | Work at desktop width and on a phone-width screen. | Responsive CSS, bottom navigation |

### 4.2 Non-functional requirements

| ID | Requirement | Design choice |
|---|---|---|
| NFR-01 Security | Strong password storage, session protection, XSS/CSRF hardening | PBKDF2-SHA256 (600,000 iterations), HttpOnly SameSite=Strict cookie, CSRF header token, strict CSP without inline code, security headers |
| NFR-02 Privacy | Minimum data, private image storage, automatic deletion | Pseudonymous reference only, no name/MRN field, images outside the static folder, 30-day retention |
| NFR-03 Performance | Result in seconds on CPU | One model kept in memory, lazy TensorFlow import, Grad-CAM on one 224×224 slice |
| NFR-04 Reliability | No partial records | Files are written atomically (`.tmp` + replace) and removed if the DB write fails; both are removed on delete |
| NFR-05 Usability | Clear for clinical staff | Plain labels, badges for classes, visible confidence and threshold, confirmation before delete |
| NFR-06 Accessibility | Keyboard and screen-reader friendly | Native controls, labels, `aria-current`, `aria-live` count text, visible focus, WCAG 2.2 AA target |
| NFR-07 Portability | Windows, Linux, macOS | Pure Python, no compiled frontend, paths resolved from the project root |
| NFR-08 Auditability | Who did what, when | `audit_logs` table with user, action, outcome, entity, detail, IP, time |

---

## 5. Architecture

### 5.1 System context

```
+-----------------------------+         HTTPS or localhost        +------------------------------+
|  Browser (medical staff)    | <-------------------------------> |  PulmoAI server (FastAPI)    |
|  HTML/CSS/JS single page    |         same-origin requests      |  backend/main.py             |
|  no external resources      |                                   |                              |
+-----------------------------+                                   |  + auth + CSRF + headers     |
                                                                  |  + analyses + audit API      |
                                                                  |  + private image serving     |
                                                                  |  + Grad-CAM overlay          |
                                                                  +-------+-------------+--------+
                                                                          |             |
                                        +---------------------------------+             |
                                        v                                               v
                                +-------------------+                     +--------------------------+
                                | SQLite database   |                     | Private file storage     |
                                | var/pulmoai.db    |                     | var/private/images/      |
                                | users, sessions,  |                     | var/private/heatmaps/    |
                                | analyses, audit   |                     +--------------------------+
                                +-------------------+
                                                                          +--------------------------+
                                                                          | Trained Keras models     |
                                                                          | models/*.keras (TF 2.18) |
                                                                          | results/metrics_*.json   |
                                                                          +--------------------------+
```

### 5.2 Backend modules

| Module | Responsibility |
|---|---|
| `backend/config.py` | Load `.env` (without overriding real env), build a `Settings` dataclass, read `LOW_CONFIDENCE` from the ML `config.py` |
| `backend/security.py` | PBKDF2 password hash/verify, random tokens, token hashing, `LoginThrottle` |
| `backend/database.py` | SQLite schema and all queries (users, sessions, analyses, audit) |
| `backend/imaging.py` | Upload validation and safe PNG re-encode, filename clean-up |
| `backend/inference.py` | Model catalogue from `models/`, metrics summary from `results/`, dataset counts, Jet Grad-CAM overlay, `RealPredictor` |
| `backend/main.py` | App factory, middleware, routes, dependencies, lifespan cleanup, static frontend mount |

### 5.3 Frontend modules

| File | Responsibility |
|---|---|
| `frontend/index.html` | Shell: login screen, top bar, sidebar, main view, mobile bottom nav |
| `frontend/styles.css` | Responsive clinical theme (navy, teal, light grey), components, mobile rules |
| `frontend/app.js` | Hash router, API client, views (overview, new, result, records, performance, audit), DOM built with `textContent` to prevent XSS |
| `frontend/favicon.svg` | Local icon (no external requests) |

### 5.4 Request flow: run an analysis

```
Browser                         FastAPI middleware            Dependencies             Service
   |  POST /api/analyses (multipart)   |                            |                     |
   |---------------------------------->| size guard (413 if huge)   |                     |
   |                                   |---------------------------->| session cookie      |
   |                                   |                            | CSRF header match   |
   |                                   |                            | field validation    |
   |                                   |                            |-------------------->| sanitize image
   |                                   |                            |                     | predictor.predict()
   |                                   |                            |                     | render_overlay()
   |                                   |                            |                     | write PNG files (atomic)
   |                                   |                            |                     | insert DB row + audit
   |<----------------------------------| 201 JSON detail            |                     |
```

### 5.5 Configuration (environment variables)

| Variable | Default (development) | Purpose |
|---|---|---|
| `PULMOAI_ENV` | `development` | `production` disables API docs and forces secure cookies |
| `PULMOAI_HOST` / `PULMOAI_PORT` | `127.0.0.1` / `8000` | Bind address |
| `PULMOAI_CLINICIAN_USER` | `clinician` | First local account username |
| `PULMOAI_CLINICIAN_PASSWORD` | `ChangeMe-Local-Only-2026!` | First local account password (min 10 chars). **Change before any shared use.** |
| `PULMOAI_CLINICIAN_NAME` | `Dr. Alex Morgan` | Display name |
| `PULMOAI_SEED_ROLE` | `clinician` | `clinician` or `admin` |
| `PULMOAI_DB_PATH` | `var/pulmoai.db` | SQLite file |
| `PULMOAI_PRIVATE_DIR` | `var/private` | Private image storage |
| `PULMOAI_MAX_UPLOAD_MB` | `10` | Upload limit |
| `PULMOAI_RETENTION_DAYS` | `30` | Automatic deletion age (`0` disables deletion) |
| `PULMOAI_SESSION_HOURS` | `8` | Session lifetime |
| `PULMOAI_SECURE_COOKIES` | `0` (dev), `1` (production) | Send cookies only over HTTPS |
| `PULMOAI_LOGIN_MAX_ATTEMPTS` / `PULMOAI_LOGIN_WINDOW_SECONDS` | `5` / `300` | Sign-in throttle |

`.env` is git-ignored. `.env.example` holds the template. The first account is created
only when the `users` table is empty; later changes to these variables do not reset it.

---

## 6. Data model

### 6.1 Entity relationship (text)

```
users (1) ----< sessions (many)
users (1) ----< analyses (many, created_by)
users (1) ----< audit_logs (many, user_id nullable for failed logins / system)
```

### 6.2 Tables

**users**

| Column | Type | Notes |
|---|---|---|
| id | TEXT PK | UUID hex |
| username | TEXT UNIQUE | Lower-case |
| display_name | TEXT | Shown in UI |
| role | TEXT | `clinician` or `admin` |
| password_hash | TEXT | `pbkdf2_sha256$iterations$salt$digest` |
| created_at | TEXT | UTC ISO-8601 |

**sessions** (tokens are stored only as SHA-256 hashes)

| Column | Type | Notes |
|---|---|---|
| token_hash | TEXT PK | SHA-256 of cookie value |
| user_id | TEXT FK | |
| csrf_token | TEXT | Random per session, returned by `/api/auth/me` |
| created_at / expires_at | TEXT | UTC ISO-8601 |

**analyses**

| Column | Type | Notes |
|---|---|---|
| id | TEXT PK | UUID hex |
| accession | TEXT UNIQUE | `CT-YYYYMMDD-XXXXXX` |
| patient_ref | TEXT | Pseudonymous code, 2–32 chars `[A-Za-z0-9._-]` |
| age | INTEGER | 0–120 |
| sex | TEXT | `female`, `male`, `other`, `not_recorded` |
| referring_clinician | TEXT NULL | Max 80 |
| clinical_indication | TEXT NULL | Max 300 |
| image_filename | TEXT | Cleaned original name for display |
| image_sha256 | TEXT | SHA-256 of the original uploaded bytes |
| image_width / image_height / image_bytes | INTEGER | Sanitized PNG |
| stored_image / stored_heatmap | TEXT | Relative path in `var/private` |
| model_key / model_filename | TEXT | e.g. `resnet50_seed42` |
| label | TEXT | `normal`, `benign`, `malignant` |
| confidence | REAL | Probability of top class |
| low_confidence | INTEGER 0/1 | `confidence < threshold` |
| probabilities | TEXT | JSON map of class to probability (sums to 1) |
| threshold | REAL | 0.60 at analysis time |
| processing_ms | INTEGER | Sanitized image in to stored result out |
| created_by | TEXT FK | User id |
| created_at | TEXT | UTC ISO-8601 |

**audit_logs**

| Column | Type | Notes |
|---|---|---|
| id | INTEGER PK AUTOINCREMENT | |
| user_id | TEXT NULL | Null for failed login of unknown user or system cleanup |
| username | TEXT | Snapshot of the name used |
| action | TEXT | `login_success`, `login_failed`, `logout`, `analysis_created`, `analysis_failed`, `analysis_deleted`, `retention_cleanup` |
| outcome | TEXT | `success` or `failure` |
| entity_type / entity_id | TEXT NULL | e.g. `analysis` + id |
| detail | TEXT NULL | Short, no patient identifiers or image content |
| ip_address | TEXT NULL | Client IP |
| created_at | TEXT | UTC ISO-8601 |

### 6.3 File storage layout

```
var/
├── pulmoai.db                 SQLite database (WAL mode)
└── private/
    ├── images/<analysis_id>.png      sanitized original (RGB PNG)
    └── heatmaps/<analysis_id>.png    Grad-CAM overlay (448 px Jet blend)
```

`var/` is git-ignored. The static frontend folder (`frontend/`) never holds patient
images. Private files are served only through authenticated `/api/analyses/{id}/image`
and `/heatmap` routes, with path traversal checks.

---

## 7. API specification

All responses are JSON. Errors use `{"detail": "<message>"}`. API responses carry
`Cache-Control: no-store`. Mutating methods need the `X-CSRF-Token` header that matches
the signed-in session.

### 7.1 Auth

| Method | Path | Auth | Body | Response |
|---|---|---|---|---|
| GET | `/api/health` | none | — | `{status, service, version}` |
| POST | `/api/auth/login` | none | `{username, password}` | `200 {user, csrf_token}` + `Set-Cookie: pulmoai_session=...; HttpOnly; SameSite=Strict; Path=/` |
| POST | `/api/auth/logout` | session + CSRF | — | `200 {ok: true}` (session deleted, cookie cleared) |
| GET | `/api/auth/me` | session | — | `{user, csrf_token}` |
| GET | `/api/models` | session | — | `{models[], threshold, classes, max_upload_mb}` |
| GET | `/api/dashboard` | session | — | `{stats, recent[], evaluation{runs, mean, std}, dataset, models, threshold, classes}` |
| GET | `/api/docs` | none (non-production) | — | Swagger UI |

Login errors: `401 Invalid username or password.` and `429 Too many failed sign-in
attempts. Wait a few minutes and try again.` Responses take similar time for unknown
users because a dummy hash is verified.

### 7.2 Analyses

**Create — `POST /api/analyses` (multipart/form-data)**

| Field | Type | Rules |
|---|---|---|
| patient_ref | text | 2–32 chars, `^[A-Za-z0-9][A-Za-z0-9._-]{1,31}$` (pseudonymous code) |
| age | integer | 0–120 |
| sex | text | `female`, `male`, `other`, `not_recorded` |
| referring_clinician | text, optional | Max 80 |
| clinical_indication | text, optional | Max 300 |
| model_key | text | One of the keys from `/api/models` |
| attestation | boolean | Must be `true` (research-use confirmation) |
| image | file | JPG or PNG, 64–4096 px per side, max upload limit, grayscale axial chest CT slice |

Response `201`:

```json
{
  "id": "3f6c...",
  "accession": "CT-20261217-A1B2C3",
  "patient_ref": "PT-0001",
  "age": 62,
  "sex": "female",
  "referring_clinician": "Dr. Who",
  "clinical_indication": "Suspected pulmonary nodule",
  "model_key": "resnet50_seed42",
  "model_filename": "resnet50_seed42.keras",
  "label": "malignant",
  "confidence": 0.97094,
  "probabilities": {"normal": 0.00098, "benign": 0.02808, "malignant": 0.97094},
  "low_confidence": false,
  "threshold": 0.6,
  "processing_ms": 1840,
  "image": {"filename": "scan.jpg", "width": 512, "height": 512, "bytes": 123456, "sha256": "..."},
  "image_url": "/api/analyses/3f6c.../image",
  "heatmap_url": "/api/analyses/3f6c.../heatmap",
  "model": {"key": "resnet50_seed42", "display_name": "ResNet50 · seed 42", "backbone": "resnet50", "seed": 42, "metrics": {}},
  "created_at": "2026-12-17T09:00:00+00:00",
  "created_by_name": "Dr. Alex Morgan",
  "created_by_username": "clinician",
  "retention_days": 30
}
```

Errors: `400` bad attestation or invalid image, `401` no session, `403` missing/wrong CSRF,
`413` upload too large, `422` field validation, `503` model unavailable.

**Other routes**

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/api/analyses?q=&label=&limit=&offset=` | session | `limit` 1–100 (default 50), `label` in `normal/benign/malignant`, `q` matches accession, patient ref or model filename. Returns `{items[], total, limit, offset}` with summary items (no probabilities, no file paths) |
| GET | `/api/analyses/{id}` | session | Full detail as above; `404` if missing |
| GET | `/api/analyses/{id}/image` | session | PNG, `Cache-Control: private, no-store` |
| GET | `/api/analyses/{id}/heatmap` | session | PNG Grad-CAM overlay |
| DELETE | `/api/analyses/{id}` | session + CSRF | `200 {ok: true, id}`; `403` unless creator or admin; removes DB row, image file, heatmap file, writes audit |
| GET | `/api/audit?limit=` | session | Latest events (max 200). `scope: "account"` for clinicians (own events), `"workspace"` for admins |

---

## 8. ML model card (as shown in the app)

### 8.1 Model

- **Task:** three-class classification of one chest CT slice: `normal`, `benign`,
  `malignant`.
- **Backbones:** ResNet50 transfer learning. `src/model.py` also supports EfficientNetB0
  and DenseNet121; only ResNet50 weights are present in `models/`.
- **Training:** head warm-up, then fine-tune (`src/train.py`), focal loss, class weights
  for the benign class, ImageNet weights, input 224×224.
- **Seeds available:** 42 (default), 7, 2024 — `models/resnet50_seed{42,7,2024}.keras`.
- **Explainability:** Grad-CAM (`src/gradcam.py`) blended on the slice with a Jet colour
  map (max alpha 0.66) and saved as a 448×448 PNG.

### 8.2 Dataset

- IQ-OTH/NCCD chest CT dataset, three class folders: 416 normal, 120 benign, 561
  malignant slices (1,097 total; about 110 patients).
- Single hospital, single scanner, RGB JPEG slices converted from greyscale.
- Split files in `results/` use **`slice_level`** splitting.

### 8.3 Test-split results (as stored in `results/`)

| Run | Accuracy | Macro F1 | Macro ROC-AUC | Malignant recall |
|---|---|---|---|---|
| `resnet50_seed42` | 0.7879 | 0.7079 | 0.9553 | 0.9643 |
| `resnet50_seed7` | 0.9091 | 0.8428 | 0.9864 | 0.9881 |
| `resnet50_seed2024` | 0.8788 | 0.8114 | 0.9697 | 0.9524 |
| **Mean ± SD** | **0.8586 ± 0.0630** | **0.7874 ± 0.0706** | **0.9705 ± 0.0156** | **0.9683 ± 0.0182** |

Benign recall is the weakest class (0.7963 ± 0.0320). The seed-42 model confuses 29 of 63
normal test slices as benign. `n_test = 165` per run.

### 8.4 Limitations (must stay visible)

1. Slice-level splits can put slices of one patient in both train and test. Metrics are
   probably optimistic.
2. One dataset, one scanner, one population. No external validation yet.
3. Benign vs normal is the weak boundary; false benign calls on normal slices are common.
4. Grad-CAM shows correlation (where the model looked), not proof of correctness.
5. No clinical validation, no reader study, no prospective evaluation.

### 8.5 Low-confidence rule

If the top-class probability is below **0.60** (`config.LOW_CONFIDENCE`), the record is
flagged `low_confidence` in the API, in the records list and with a warning banner on the
result page.

---

## 9. UX design

### 9.1 Design principles

- **Calm clinical look.** Navy top bar, teal actions, white cards on light grey. Colour is
  used for meaning (green normal, amber benign, red malignant), never alone: every badge
  also has text.
- **Results first.** The predicted class, confidence and image pair are the largest items
  on the result page. Warnings sit above them.
- **No surprises.** The attestation checkbox is required. Delete asks for confirmation.
  Every destructive or long action gives feedback.
- **Safe text.** All user data is written with `textContent`, never `innerHTML`.
- **Accessible.** Semantic landmarks, real `<label>` elements, `<progress>` bars, focus
  moved to the main view on route change, `aria-live` for record counts.
- **Responsive.** Sidebar on desktop (≥ 961 px); bottom tab bar on smaller screens.

### 9.2 Information architecture

```
Sign in
└── App shell
    ├── Overview          #/overview      stats, recent analyses, validation snapshot, dataset
    ├── New analysis      #/new           patient form, upload, model, attestation
    ├── Records           #/records       search, filter, paging, open record
    │   └── Result        #/result/<id>   class, probabilities, Grad-CAM, details, delete
    ├── Model performance #/performance   mean ± SD, runs, confusion matrix, per-class metrics
    └── Audit trail       #/audit         latest 100 events
```

### 9.3 Wireframes

#### W1 — Sign in (desktop)

```
+------------------------------------+--------------------------------------+
| [P] PulmoAI                        |  +--------------------------------+  |
|                                    |  | Sign in                        |  |
| Lung CT research workspace         |  | Use your local workspace       |  |
|                                    |  | account.                       |  |
| Review a chest CT slice with a     |  |                                |  |
| trained three-class classifier...  |  | Username                       |  |
|                                    |  | [____________________________] |  |
| - Local first. Images stay here.   |  |                                |  |
| - Pseudonymous patient refs only.  |  | Password                       |  |
| - Audit trail for every action.    |  | [____________________________] |  |
|                                    |  |                                |  |
| Research and education use only.   |  | [         Sign in            ] |  |
| Not a medical device.              |  +--------------------------------+  |
+------------------------------------+--------------------------------------+
```

Mobile: hero block on top (shorter), sign-in card below.

#### W2 — App shell and overview (desktop)

```
+---------------------------------------------------------------------------+
| [P] PulmoAI            [RESEARCH USE ONLY]  Dr. Alex Morgan · clinician  |
|                                                        [ Sign out ]       |
+----------------+----------------------------------------------------------+
| * Overview     | Overview                               [ New analysis ] |
|   New analysis | Welcome back, Dr. Alex Morgan...                         |
|   Records      |                                                          |
|   Model perf.  | +---------+ +---------+ +---------+ +---------+ +-------+ |
|   Audit trail  | | TOTAL   | | 7 DAYS  | | MALIGN. | | BENIGN  | | NORMAL| |
|                | |   12    | |    4    | |    5    | |    3    | |   4   | |
|                | +---------+ +---------+ +---------+ +---------+ +-------+ |
|                | +---------+ +---------+                                  |
|                | | LOW CONF| |  below  |                                  |
|                | |    2    | |   60%   |                                  |
|                | +---------+ +---------+                                  |
|                |                                                          |
|                | +-------------------------------+ +---------------------+ |
|                | | Recent analyses               | | Validation snapshot | |
|                | | Accession  Patient  Result .. | | Accuracy 85.9% ± .. | |
|                | | CT-2026..  PT-0001  [Malig.]  | | Macro F1 78.7% ± .. | |
|                | | CT-2026..  PT-0002  [Norm.]   | | ROC-AUC  97.1% ± .. | |
|                | | ...                           | | Malig rec 96.8% ±.. | |
|                | |                               | | 3 runs, held-out... | |
|                | |                               | +---------------------+ |
|                | |                               | | Dataset             | |
|                | |                               | | [Normal] 416        | |
|                | |                               | | [Benign] 120        | |
|                | |                               | | [Malig.] 561        | |
|                | |                               | | Total 1,097         | |
|                | +-------------------------------+ +---------------------+ |
| research note  |                                                          |
+----------------+----------------------------------------------------------+
```

#### W3 — New analysis (desktop)

```
+----------------+----------------------------------------------------------+
| sidebar        | New analysis                             [View records] |
|                | Enter patient context, upload one CT slice...            |
|                | +----------------------------------+ +-------------------+ |
|                | | Patient reference *              | | Before you upload | |
|                | | [PT-0001________] pseudonymous   | | - one axial slice | |
|                | | Age *      | Sex *               | | - pseudonymous id | |
|                | | [ 62 ]     | [ Female  v ]       | | - Grad-CAM is ... | |
|                | | Referring clinician (optional)   | | - below 60% flag  | |
|                | | [______________________________] | | - re-encoded ...  | |
|                | | Clinical indication (optional)   | | - first use slow  | |
|                | | [______________________________] | |                   | |
|                | | Model                            | | Research use only | |
|                | | [ ResNet50 · seed 42 (98 MB) v ] | +-------------------+ |
|                | | CT slice image *                 |                       |
|                | | +----------------------------+   |                       |
|                | | |  Choose a CT slice image   |   |                       |
|                | | |  click or drop JPG / PNG   |   |                       |
|                | | +----------------------------+   |                       |
|                | | JPG or PNG, up to 10 MB.         |                       |
|                | | [ preview image when chosen ]    |                       |
|                | | [x] I confirm research use ...   |                       |
|                | | [ Run analysis ]  [ Cancel ]     |                       |
|                | +----------------------------------+                       |
+----------------+----------------------------------------------------------+
```

#### W4 — Result (desktop)

```
+----------------+----------------------------------------------------------+
| sidebar        | <- Records                                               |
|                | CT-20261217-A1B2C3                          [Delete]     |
|                | Patient PT-0001 · 17 Dec 2026, 09:00 · Dr. Alex Morgan   |
|                | +------------------------------------------------------+ |
|                | | ! Low confidence. Top class is below the 60%...      | |  (only if flagged)
|                | +------------------------------------------------------+ |
|                | +---------------------------------+ +------------------+ |
|                | | PREDICTED CLASS                 | | Record details   | |
|                | | [ Malignant ]                   | | Patient ref ...  | |
|                | | 97.1% confidence                | | Age / sex ...    | |
|                | | ResNet50 · seed 42 · 1840 ms    | | Accession ...    | |
|                | |                                 | | Created ...      | |
|                | | Normal    [##              ] .1% | | Model ...        | |
|                | | Benign    [###             ]2.8% | | Processing ...   | |
|                | | Malignant [################]97.1%| | Threshold 60%    | |
|                | +---------------------------------+ | Image 512x512    | |
|                | | Images                          | | SHA-256 ...      | |
|                | | +-------------+ +-------------+ | | Retention 30 d   | |
|                | | |             | |             | +------------------+ |
|                | | |  original   | |  Grad-CAM   | | +----------------+ | |
|                | | |  slice      | |  overlay    | | | Research use   | | |
|                | | |             | |             | | | only. Not a    | | |
|                | | +-------------+ +-------------+ | | medical device.| | |
|                | | scan.jpg 512x512  Red = influence| +----------------+ | |
|                | +---------------------------------+                      |
+----------------+----------------------------------------------------------+
```

#### W5 — Records (desktop)

```
+----------------+----------------------------------------------------------+
| sidebar        | Records                                [ New analysis ] |
|                | All saved analyses, newest first.                        |
|                | +------------------------------------------------------+ |
|                | | [Search accession, patient, model] [All results v]  | |
|                | |                               Showing 25 of 42       | |
|                | | Accession   Patient  Age/sex  Result   Conf  Model   | |
|                | | CT-2026..   PT-0001  62/F     [Malig]  97.1% seed42  | |
|                | | CT-2026..   PT-0002  51/M     [Norm.]  41.2% low ... | |
|                | | ...                                                  | |
|                | |                    [ Load more ]                     | |
|                | +------------------------------------------------------+ |
+----------------+----------------------------------------------------------+
```

Empty search result: "No analyses found." with a **New analysis** button.

#### W6 — Model performance (desktop)

```
+----------------+----------------------------------------------------------+
| sidebar        | Model performance                                        |
|                | Evaluation over 3 runs on the held-out test split.       |
|                | +-------------------------------+ +---------------------+ |
|                | | Summary (mean ± SD)           | | Dataset             | |
|                | | Metric        Mean      SD    | | [Normal] 416        | |
|                | | Accuracy      85.9%   6.3%   | | [Benign] 120        | |
|                | | Macro F1      78.7%   7.1%   | | [Malig.] 561        | |
|                | | ROC-AUC       97.1%   1.6%   | | Total 1,097         | |
|                | | Malig recall  96.8%   1.8%   | +---------------------+ |
|                | | ...                           |                         |
|                | | ! slice-level split caveat    |                         |
|                | +-------------------------------+                         |
|                | +------------------------------------------------------+ |
|                | | Runs                                                  | |
|                | | Run                 Seed  Acc   F1    AUC   Recall  n | |
|                | | resnet50_seed42     42   78.8% 70.8% 95.5% 96.4%  165 | |
|                | | resnet50_seed7       7   90.9% 84.3% 98.6% 98.8%  165 | |
|                | | resnet50_seed2024 2024   87.9% 81.1% 97.0% 95.2%  165 | |
|                | +------------------------------------------------------+ |
|                | +------------------------------------------------------+ |
|                | | Per-model detail                                      | |
|                | | Model [ ResNet50 · seed 42 v ]                        | |
|                | | Confusion matrix      True\Pred Normal Benign Malig. | |
|                | |                       Normal      34     29      0   | |
|                | |                       Benign       3     15      0   | |
|                | |                       Malignant    1      2     81   | |
|                | | Per-class metrics     Class   Prec   Recall   F1     | |
|                | +------------------------------------------------------+ |
+----------------+----------------------------------------------------------+
```

#### W7 — Audit trail (desktop)

```
+----------------+----------------------------------------------------------+
| sidebar        | Audit trail                                              |
|                | Account scope: events for your account. Latest 100...   |
|                | +------------------------------------------------------+ |
|                | | Time      User       Action            Outcome ...   | |
|                | | 09:00     clinician  analysis created  [Success]     | |
|                | | 09:00     clinician  login success     [Success]     | |
|                | | 08:59     clinician  login failed      [Failure]     | |
|                | +------------------------------------------------------+ |
+----------------+----------------------------------------------------------+
```

#### W8 — Mobile (≤ 960 px)

```
+-----------------------------+
| [P] PulmoAI     [Sign out]  |
+-----------------------------+
| Overview                    |
| +-------------------------+ |
| | Total analyses    12    | |
| +-------------------------+ |
| | Malignant          5    | |
| +-------------------------+ |
| Recent analyses             |
| (table scrolls sideways)    |
|                             |
|                             |
+-----------------------------+
| Overview  New  Records  Models  Audit |
+-----------------------------+
```

On the result page the image pair stacks to one column.

### 9.4 States

| State | Behaviour |
|---|---|
| Loading | Short "Loading…" line in the main view |
| Empty records | Table row with "No analyses found." and a new-analysis button |
| Low confidence | Amber banner above the result grid, "low confidence" text in records |
| API error | Error panel in the main view with a back link, or a toast for actions |
| Session expired | Any `401` returns to the sign-in screen |
| Upload too large / wrong type | Inline message under the form before upload, server checks again |

---

## 10. Security and privacy design

### 10.1 Controls implemented

| Area | Control |
|---|---|
| Passwords | PBKDF2-HMAC-SHA256, 16-byte random salt, 600,000 iterations (`backend/security.py`). Never logged or returned. |
| Session cookie | `pulmoai_session`: HttpOnly, SameSite=Strict, Path=/, Secure in production, 8-hour lifetime. Token is 256-bit random; the DB stores only its SHA-256. |
| CSRF | Every POST/DELETE checks `X-CSRF-Token` against the session value with constant-time compare. Logout and delete included. |
| Brute force | `LoginThrottle`: 5 failed tries per IP + username in 5 minutes, then `429`. Failed tries are audited. |
| Timing | Unknown users still run a dummy PBKDF2 check. |
| XSS | Frontend builds DOM with `textContent`; strict CSP: `default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'`; no inline scripts, styles or event handlers. |
| Clickjacking | `X-Frame-Options: DENY` and `frame-ancestors 'none'`. |
| MIME sniffing | `X-Content-Type-Options: nosniff`. |
| Referrer / features | `Referrer-Policy: no-referrer`, `Permissions-Policy` blocks camera, microphone, geolocation, payment. |
| Caching | API and private images: `no-store` / `private, no-store`. |
| Upload validation | Magic-byte decode with Pillow, JPG/PNG only, 64–4096 px, decompression-bomb guard (20 MP), max 10 MB checked twice (middleware and handler), EXIF orientation applied, pixels re-encoded to a fresh RGB PNG. Original bytes are never stored or passed to the model. |
| Filename safety | Original name cleaned to `[A-Za-z0-9._() -]`, max 120 chars, used for display only. Stored names come from the server-generated UUID. |
| Path traversal | Private path resolved and checked to stay inside `private_dir`. |
| Authorization | All data routes need a session. Image routes need a session. Delete needs the creator or an admin. Audit shows own events unless admin. |
| Stored data | SQLite + PNG files outside the static folder. No name, MRN or free-text identifier field (pattern-limited pseudonymous reference). |
| Retention | Analyses older than 30 days (configurable) are deleted with their files on start-up, with an audit event. |
| Audit trail | Sign-in success/failure, logout, create, failure, delete, cleanup. Details avoid patient identifiers. |
| Errors | User-facing messages are generic for server faults; stack traces go to server logs only. |
| Secrets | Environment variables or git-ignored `.env`. No secret in source. |
| Dependencies | Pinned minimum versions in `requirements.txt`; small dependency set. |

### 10.2 Threat model (summary)

| Threat | Mitigation | Residual risk |
|---|---|---|
| Stolen session cookie | HttpOnly, SameSite=Strict, Secure in production, 8 h expiry, logout deletes | No MFA; a stolen cookie works until expiry. Add MFA and shorter idle timeout in production. |
| Cross-site request forgery | CSRF header token required on all mutations | Low |
| Cross-site scripting | `textContent` everywhere, strict CSP, no inline code | Low |
| Malicious image file | Decode validation, size limits, bomb guard, re-encode | Image parser bugs; keep Pillow updated and run with a low-privilege account |
| Path traversal via ids or names | Server UUIDs, containment check | Low |
| Brute-force sign-in | In-memory throttle per IP + username | In-memory only: resets on restart and does not scale across workers. Add shared limiter in production. |
| Insider access to files | OS folder permissions on `var/private`, audit trail | Local admins can read `var/`. Use full-disk encryption and OS access control. |
| Data remanence on delete | Row and both files removed | SQLite WAL pages and SSD blocks may keep old bytes until overwritten. Enable whole-disk encryption. |
| Denial of service | 10 MB upload cap, single-model lock | A large image still uses CPU/RAM; deploy behind a reverse proxy with rate limits. |
| Model misuse | Attestation check, disclaimers on every screen, low-confidence flag | A determined user can ignore the notices. This is a governance problem. |

### 10.3 Known security gaps before any production use

- No HTTPS in the built-in server: terminate TLS at a reverse proxy and set
  `PULMOAI_ENV=production` and `PULMOAI_SECURE_COOKIES=1`.
- No MFA, no account lockout persistence, no admin UI for user management.
- No encryption at rest inside the app: use OS or volume encryption.
- No tamper-evident audit log (the DB admin can edit rows): ship audit events to an
  append-only log store in production.
- Throttling and sessions are single-process: use one worker or move them to a shared store.

---

## 11. Regulatory and standards alignment

**Alignment only. No certification, clearance or conformity assessment exists.**

| Framework | How the design aligns | Gap to close for real clinical use |
|---|---|---|
| HIPAA Security Rule (administrative, physical, technical safeguards) | Access control, audit controls, integrity controls, session protection, automatic logoff, data minimisation | Signed BAAs, risk analysis, workforce training, documented policies, HIPAA-compliant hosting, breach process |
| HIPAA Privacy Rule | Pseudonymous references only, no direct identifiers requested, retention limit | De-identification review; the dataset of origin must be checked for PHI |
| GDPR (EU) | Data minimisation, purpose limitation, storage limitation, security of processing, local processing | Lawful basis, DPIA, data subject rights process, DPA with the hosting provider |
| EU AI Act (transparency duties for AI systems) | Clear "research use only" notices, model metrics and limitations shown, audit trail of use, human review expected | Formal role classification (likely high-risk if ever clinical), technical documentation, QMS, human oversight measures, logging to the Act's standard |
| FDA / IMDRF SaMD principles | Intended-use statement, risk awareness, model card, performance data with caveats, human-in-the-loop framing | Regulatory classification, pre-submission, analytic and clinical validation, QMS, post-market surveillance |
| IEC 62304 (medical device software lifecycle) | Modular design, configuration control, requirements traceability in this plan, tests | Full software safety class assessment, formal SOUP list, verification reports, CAPA process |
| ISO 14971 (risk management) | Threat model and risk table, mitigations, low-confidence flag, disclaimers | Formal hazard analysis, risk acceptability matrix, residual risk review, post-production monitoring |
| ISO/IEC 27001 (information security management) | Concrete technical controls (sessions, CSRF, CSP, hashing, least privilege) | ISMS, policies, supplier management, internal audit, certification |
| WCAG 2.2 AA (accessibility) | Semantic HTML, labels, focus visible, contrast, keyboard use, responsive | Manual screen-reader and contrast audit; target size and reflow checks on real devices |
| IEC 81001-5-1 (health software security) | Secure design, threat model, dependency control | Security risk management file and lifecycle process |
| NHS DSPT / local hospital IT policy (if deployed in a hospital) | Local hosting, audit trail, retention | Local IT security review and data protection impact assessment |

---

## 12. Testing and validation plan

### 12.1 Automated checks (in repo)

| Area | Check | Command |
|---|---|---|
| API and security | `tests/test_api.py`: health and headers, CSP, auth required, login/cookie flags, logout CSRF, throttle, password hashing, create/list/detail, private file storage and PNG re-encode, image auth, low-confidence flag, CSRF, field validation, bad images, oversize upload, delete and audit, delete permission, models/dashboard, sanitizer unit tests | `.venv/Scripts/python.exe -m pytest tests/test_api.py -q` |
| Data and splits | `tests/test_data.py` (existing) | `.venv/Scripts/python.exe -m pytest tests/test_data.py -q` |
| Real inference | Single-slice CLI check against a dataset image | `.venv/Scripts/python.exe -m src.predict "<slice.jpg>" --model models/resnet50_seed42.keras` |
| Real end-to-end | Sign in, upload a dataset slice in the browser, confirm the result page, images and audit row | Manual (see runbook) |

### 12.2 Manual test script (to run before each demo)

1. Start the server. Open `http://127.0.0.1:8000`. Confirm the login screen and disclaimer.
2. Sign in with wrong password three times: generic error, no lock yet. Sign in correctly.
3. Overview shows six stat cards, empty recent list, validation snapshot (85.9% ± 6.3%
   accuracy), dataset counts.
4. New analysis: submit with empty fields (blocked); paste "John Smith" as reference
   (blocked by pattern); upload a PDF renamed `.jpg` (inline error); upload a real
   malignant slice (preview appears); leave attestation unchecked (blocked); check it and
   run.
5. Result: malignant badge, three probability bars, original and Grad-CAM images, model
   name, threshold, SHA-256, research notice. Confirm the heatmap loaded.
6. Records: record appears, search by patient ref, filter by label, open it.
7. Audit: `analysis_created` and `login_success` rows exist.
8. Delete from the result page: confirm dialog, return to Records, record gone, files
   gone under `var/private`.
9. Narrow window below 960 px: sidebar hides, bottom nav shows, result images stack.
10. Sign out: sign-in screen returns; back button does not show data.

### 12.3 Validation still needed (not done)

| Type | What | Why |
|---|---|---|
| External validation | Evaluate on a second dataset and scanner | Check generalisation |
| Patient-grouped split | Re-run training with `data/patient_map.csv` (110 patients) | Remove slice-level leakage |
| Calibration | Reliability curve, expected calibration error, threshold study | Justify the 60% low-confidence rule |
| Reader study | Clinicians review a sample of outputs and Grad-CAM | Measure usefulness and automation bias |
| Usability test | 5–8 clinical staff complete the test script | Measure errors and time on task |
| Accessibility audit | Screen reader, keyboard only, contrast, zoom 200% | Confirm WCAG 2.2 AA |
| Security review | Dependency scan, penetration test of session/CSRF/upload | Independent assurance |

---

## 13. Deployment and operations

### 13.1 Run locally (development)

```bash
# one-time
.venv/Scripts/python.exe -m pip install -r requirements.txt
cp .env.example .env            # change PULMOAI_CLINICIAN_PASSWORD

# start the web app
.venv/Scripts/python.exe -m backend.main
# open http://127.0.0.1:8000  (default local account: clinician / ChangeMe-Local-Only-2026!)
```

API docs (non-production only): `http://127.0.0.1:8000/api/docs`.

### 13.2 Production checklist (before real deployment)

- [ ] Serve behind a reverse proxy with HTTPS. Set `PULMOAI_ENV=production`, `PULMOAI_SECURE_COOKIES=1`, `PULMOAI_HOST=127.0.0.1` and a non-default strong
      `PULMOAI_CLINICIAN_PASSWORD`.
- [ ] Run under a dedicated low-privilege OS account. Restrict permissions on `var/` and `models/`.
- [ ] Enable full-disk encryption and tested backups (DB + `var/private` + audit export).
- [ ] Add MFA, persistent lockout, user management, and a shared session/throttle store, or keep
      a single worker behind the proxy.
- [ ] Ship audit logs to append-only storage.
- [ ] Set `PULMOAI_RETENTION_DAYS` to the institutional policy value.
- [ ] Complete the regulatory and security gaps in sections 10.3 and 11.
- [ ] Publish a privacy notice, incident response plan and clinical safety case.

### 13.3 Operations

| Task | How |
|---|---|
| Backup | Copy `var/pulmoai.db` (use SQLite online backup for WAL safety) and `var/private/` together |
| Restore | Stop server, restore DB and folder, restart |
| Retention | Runs on start-up; to run on a schedule, restart or add a cron job calling the purge |
| Logs | Server logs to stdout/stderr (uvicorn). No patient data in logs except error context without image content |
| Model update | Drop `models/<backbone>_seed<N>.keras` and optional `results/metrics_<key>.json`, restart. Seed 42 sorts first as default |
| Incident | Disable the account, rotate the password by recreating the DB or updating the `users` row, review `audit_logs`, rotate `var/private` contents |

---

## 14. Milestones

| Phase | Scope | Status |
|---|---|---|
| M0 — Audit of existing repo | Read training, evaluation, Grad-CAM code; check real inference | Done |
| M1 — Backend foundation | Config, security, database, imaging, inference wrapper, FastAPI app | Done |
| M2 — Frontend SPA | Shell, login, overview, new analysis, result, records, performance, audit, mobile layout | Done |
| M3 — Tests | API/security test suite with fake predictor; real inference check | Done |
| M4 — Documentation | This plan, README with web app steps and caveats | Done |
| M5 — Real end-to-end demo | Start server, sign in, run one real dataset slice in the browser | Partly done (real inference checked through the API; browser file-picker upload still in the manual script) |
| M6 — Validation (future) | Patient-grouped split, external dataset, calibration, usability, security review | Planned |
| M7 — Major project (future) | 3D volume model, nodule detection on LUNA16 / LIDC-IDRI, production hardening | Planned |

---

## 15. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Users treat research output as diagnosis | Medium | High | Persistent disclaimers, attestation checkbox, low-confidence banner, "research use only" tag, documentation |
| Overstated metrics from slice-level split | High (already true) | High | Caveat shown on Overview and Model performance; external validation planned |
| Weak benign vs normal separation | High | Medium | Benign recall and confusion matrix shown; low-confidence flag; human review required |
| Sensitive data leaks via storage or backup | Low–Medium | High | Private folder, pseudonymous IDs, retention, git-ignore; production needs encryption and OS controls |
| Single-user/single-process limits | Medium | Medium | Documented; production checklist covers shared stores and MFA |
| Model unavailable / load failure | Low | Medium | Generic 503 message, audited failure, lazy load, first-use note |
| Large model memory use on CPU | Medium | Low | One model kept loaded at a time; seed 42 model is ~98 MB |
| Local demo password left unchanged | Medium | High | README and `.env.example` warn; production mode has no default password and refuses to start without one |
| Hash routing / CSP breaks feature | Low | Medium | Strict CSP respected by design (no inline code); manual test script covers each screen |

---

## 16. Future roadmap

1. **Evidence:** patient-grouped split, second dataset test, calibration, threshold tuning,
   and a reader study.
2. **Clinical usability:** DICOM input, series viewer, structured report export, worklist
   integration, configurable templates.
3. **Major project:** 3D CT volume model and nodule detection on LUNA16 / LIDC-IDRI.
4. **Security and governance:** TLS, MFA, role management UI, append-only audit export,
   encryption at rest, monitoring, QMS documents for SaMD if clinical use is pursued.
5. **Platform:** PostgreSQL, multi-worker deployment, container image, CI pipeline running
   tests and dependency scans.

---

## 17. Assumptions and open decisions

- **Single local workspace:** all signed-in users see all analyses; roles differ only for
  audit scope and delete rights.
- **English-only UI:** no translations in this release.
- **Decision threshold 0.60:** taken from `config.LOW_CONFIDENCE`; needs calibration study.
- **Default model:** seed 42 is first in the catalogue for quick demos. Seed 7 has the best
  test-split numbers, so a study may prefer it.
- **No name or MRN field:** the pseudonymous reference pattern is deliberate. Real
  deployments may need a separate mapping held outside this system.
- **Dataset counts:** read from `results/splits_*.csv`, with a folder-count fallback.
