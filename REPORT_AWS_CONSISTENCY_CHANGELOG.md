# Report / documentation — AWS S3 consistency changelog

**Purpose:** Evidence that **project documentation matches implementation** (encrypted blobs in **Amazon S3**; **Firebase** only where **authentication** applies—not **Firebase Cloud Storage**).

**Audit date:** 26 March 2026 (maintenance pass).

---

## Keyword audit (project-owned Markdown only)

Searched under `CDEaaS/CDEaaS/*.md` and `pre_viva_cleanup_baseline_2026-03-26/*.md` (excluding `node_modules`, `venv`).

| Term | Result |
|------|--------|
| **Firebase Cloud Storage** | Used only to state it is **not** used for ciphertext (explicit negation in docs). |
| **Firebase / Firebase Authentication** | Retained only in **auth / env / optional Admin SDK** context. |
| **AWS / S3 / Amazon S3** | Used for **encrypted blob** storage, orphan cleanup, deploy, and smoke reports. |
| **GCS** | No project doc claims Google Cloud Storage for this system. |

---

## Files changed (summary)

| File | Change |
|------|--------|
| [`FYP_REPORT_CORE_SECTIONS_EN.md`](FYP_REPORT_CORE_SECTIONS_EN.md) | **New.** English **Abstract, Introduction, Architecture**, plus **Methodology, Implementation summary, Conclusion** aligned to **S3** and auth-only Firebase wording. |
| [`FYP_SETTLE_PACK.md`](FYP_SETTLE_PACK.md) | Phase D backend `.env` and env checklist: **separated S3 vs auth**; clarified **static SPA hosting** (S3+CloudFront) vs **ciphertext bucket**. |
| [`PHASE_B_SMOKE_REPORT.md`](PHASE_B_SMOKE_REPORT.md) | Login step note: mock token prefix is **naming only**; **blobs remain on AWS S3**. |
| [`README.md`](README.md) | Link to thesis/report core sections and consistency statement. |
| [`pre_viva_cleanup_baseline_2026-03-26/PRE_VIVA_CLEANUP_BASELINE.md`](pre_viva_cleanup_baseline_2026-03-26/PRE_VIVA_CLEANUP_BASELINE.md) | Explicit: **Firebase Cloud Storage not used** for encrypted objects. |
| [`REPORT_AWS_CONSISTENCY_CHANGELOG.md`](REPORT_AWS_CONSISTENCY_CHANGELOG.md) | **This file** — audit trail for viva / examiner questions. |

---

## Examiner-facing consistency statement (short)

> The implementation stores **encrypted file blobs in Amazon S3** and **metadata in a SQL database**. **Firebase** appears only for **optional authentication** in some deployments; **Firebase Cloud Storage is not the ciphertext store**. Documentation and smoke evidence use the same terminology.

---

## If your formal thesis is a `.docx`

1. Replace any **Firebase Cloud Storage** / vague “cloud bucket” wording for files with **AWS S3** (or **Amazon S3**).
2. Keep **Firebase** only in **Authentication** / identity sections, if accurate for your build.
3. Copy sections from [`FYP_REPORT_CORE_SECTIONS_EN.md`](FYP_REPORT_CORE_SECTIONS_EN.md) as the canonical English source.

---

## Implementation cross-check (code, not edited in this pass)

- S3 upload/download: `backend/app/services/s3_service.py`, `backend/app/s3_http.py`, routes under `backend/app/routes/files.py`, `access.py`.
- Optional Firebase Admin auth: `backend/app/auth/firebase_auth.py` (not storage).
