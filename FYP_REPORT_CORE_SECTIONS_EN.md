# FYP report — core sections (English, AWS-aligned)

Use this file to keep your **written thesis/report** consistent with the **current implementation**.  
**File storage is Amazon S3.** Client-side encryption uses **AES in the browser (Web Crypto)** before upload. Optional **Firebase Authentication** is **auth only**; it is **not** used for encrypted blob storage.

### Viva alignment (say the same thing as the running system)

When presenting or defending the project, match this stack to avoid examiner pushback:

| Topic | Say |
|-------|-----|
| **Blob storage** | **Amazon S3** (`encrypted_files/...` keys), not Firebase Storage. |
| **Database** | **PostgreSQL** in production (e.g. **Neon** or **RDS**); SQLite only for local dev. |
| **API hosting** | **AWS App Runner** (or your actual host) running **FastAPI** + `uvicorn`; [`apprunner.yaml`](apprunner.yaml) for build/run. |
| **OTP / email** | Second factor after password; **SMTP optional**; **demo inbox** on the login OTP screen for reliable FYP demos ([`docs/APP_RUNNER_FYP_CHECKLIST.md`](docs/APP_RUNNER_FYP_CHECKLIST.md)). |
| **Frontend → API** | `REACT_APP_API_URL` points to the **full** App Runner URL; **CORS** via `CDEAAS_CORS_ORIGINS`. |

---

## Abstract

This project delivers a **client-side encrypted cloud document exchange** system so that ciphertext and non-secret metadata are stored on the server while **plaintext and encryption secrets remain on the client**. A React web application encrypts files in the browser using **AES (Web Crypto API)** and uploads only ciphertext to a **FastAPI** backend. **Encrypted blobs are stored in Amazon S3** using deterministic object keys; relational **metadata** (file records, access requests, OTP state, audit events) is stored in a **SQL database** (e.g. SQLite locally or **PostgreSQL** in production, commonly **managed PostgreSQL** such as **Neon** for cost-effective hosting, or **Amazon RDS** if fully on AWS). **Access control** combines role-based rules with a **one-time password (OTP)** step-up for sensitive actions such as login confirmation and decrypt authorization. The service provider therefore cannot derive user file contents from stored data alone, which supports a **zero-knowledge** narrative appropriate for regulated or privacy-sensitive workflows. The architecture separates **static frontend hosting**, **API compute**, **database**, and **object storage** so that deployment can follow standard **AWS** patterns (API on a host or container, **S3** for blobs, optional **S3 + CloudFront** only for serving the built SPA—not for storing user ciphertext). This document aligns all report wording with that stack so that examiners do not see a mismatch between documentation and implementation.

---

## 1. Introduction

Organizations increasingly rely on cloud-hosted collaboration, but **outsourcing storage** raises questions about **confidentiality** and **trust in the provider**. This work implements a **Confidential Document Encryption as a Service (CDEaaS)** style system in which **encryption is performed before upload**, so the backend stores **ciphertext** and operational metadata only.

**Scope and contribution.** The system provides user and admin portals, **encrypted upload and download**, **OTP-gated** decrypt and login flows, and **audit-oriented** logging. The implementation stack is intentionally straightforward for explanation in a viva: **React** frontend, **FastAPI** backend, **SQLAlchemy**-backed database, and **boto3**-based **Amazon S3** for blob storage. **Firebase** may appear only in the context of **optional server-side ID token verification** in non-development deployments; **Firebase Cloud Storage is not part of the design** and must not be described as the ciphertext store.

**Report consistency.** Any figure, table, or narrative that previously referred to **Firebase Cloud Storage** or a generic “cloud bucket” without naming S3 should be revised to **AWS S3 object storage** for encrypted files, while keeping **Firebase** mentions **strictly limited to authentication** if still applicable.

---

## 2. Architecture

### 2.1 High-level components

| Component | Responsibility |
|-----------|----------------|
| **Browser (React)** | User interface; **AES encryption/decryption (Web Crypto)**; API calls with session bearer token. |
| **API (FastAPI)** | Authentication and session handling; metadata CRUD; OTP issue/verify; presigned or server-mediated S3 read/write as implemented; audit logging. |
| **SQL database** | Users, roles, encrypted file **metadata** (e.g. `storage_path`), access requests, OTP records, notifications, audit events. |
| **Amazon S3** | **Exclusive store for encrypted file blobs**; object key convention such as `encrypted_files/{user_id}/{file_id}`. |

### 2.2 Data flow (upload)

1. User selects a file and supplies encryption material in the browser (implementation-specific; password-derived or app-managed as in your codebase—**do not change crypto logic in the report to match a different scheme**).
2. The client produces **ciphertext** and integrity-related metadata acceptable to the API.
3. The backend persists **metadata** in the database and writes the **blob to S3** at the stored `storage_path`.

### 2.3 Data flow (authorized decrypt)

1. User passes **OTP** (and any other gates) so the API authorizes the session for download.
2. The API fetches the **ciphertext** from **S3** and returns it to the client.
3. **Decryption** happens **only in the browser**; plaintext is not persisted on the server.

### 2.4 Deployment note (AWS)

- **Blob bucket:** dedicated S3 bucket (or prefix policy) for `encrypted_files/…` objects.  
- **Frontend static assets:** may be served via **nginx**, **Amazon S3 static website hosting**, or **S3 + Amazon CloudFront**—this is **only** the React `build/` bundle, **not** the same conceptual layer as user ciphertext storage unless you deliberately use one bucket with separated prefixes (document your choice consistently).  
- **Database:** **PostgreSQL** for relational metadata (e.g. **Neon** or **Amazon RDS**). **Amazon S3 is not a relational database**—use it only for object/blob storage.  
- **Secrets:** `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `AWS_BUCKET_NAME` (or IAM role on the compute host); `DATABASE_URL`; email for OTP; optional **Firebase Admin** credentials **for auth only**.

### 2.5 Relationship to Firebase

If the report mentions **Firebase**, state explicitly: **Firebase Authentication (optional / dev vs prod)** verifies identity tokens where configured; **all encrypted file objects reside in S3**. Do **not** state or imply **Firebase Cloud Storage** for ciphertext.

---

## 3. Methodology

Development followed an incremental, testable path: **requirements and threat framing** (client-side encryption, OTP gates, admin read-only oversight), **implementation** of the React client and FastAPI services, and **verification** via automated API smoke tests and manual UI runs. **Storage correctness** was validated by ensuring database `storage_path` values match **S3 object keys** (e.g. under `encrypted_files/…`). **No encryption primitives were redesigned** for the report; methodology text should describe the **existing** AES-in-browser and S3 persistence behavior as implemented in the repository.

---

## 4. Implementation summary (for report body)

- **Frontend:** React; encrypt/decrypt in the browser; communicates with the REST API over HTTPS in production (`REACT_APP_API_URL`).
- **Backend:** FastAPI routes for auth, files, OTP, admin; **boto3** accesses **Amazon S3** for upload/download/delete of ciphertext; SQL database for metadata and audit tables.
- **Security narrative:** Server stores ciphertext and policy metadata; **plaintext and user encryption secrets are not required on the server** for routine storage.

---

## 5. Conclusion

The system demonstrates that **practical zero-knowledge-oriented document exchange** can be built with a conventional web stack by **moving encryption to the client** and using **Amazon S3 for durable ciphertext**. The separation of **API**, **database**, and **object storage** matches common cloud deployment practice and avoids examiner confusion when the written report states **AWS S3** consistently. Future work may extend **key management**, **stronger identity integration**, or **formal threat modeling**—without changing the core claim that **Firebase is not the ciphertext store** unless you substantially change the codebase.

---

## Suggested one-line viva alignment sentence

> “Ciphertext lives in **Amazon S3**; **PostgreSQL** (e.g. Neon or RDS) holds metadata and policy; **Firebase**, if used, is **authentication only**, not file storage.”

---

## Related project docs

- Operational checklist and deploy hints: [`FYP_SETTLE_PACK.md`](FYP_SETTLE_PACK.md)  
- Smoke evidence: [`PHASE_B_SMOKE_REPORT.md`](PHASE_B_SMOKE_REPORT.md)  
- Run instructions: [`README.md`](README.md)  
- Consistency audit / viva notes: [`REPORT_AWS_CONSISTENCY_CHANGELOG.md`](REPORT_AWS_CONSISTENCY_CHANGELOG.md)
