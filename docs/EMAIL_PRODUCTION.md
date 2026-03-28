# E-mel production (Resend atau SMTP)

Backend: `app/services/email_service.py`. Field **`GET /health`** → **`smtp_configured`** ialah `true` jika salah satu diset:

1. **`RESEND_API_KEY`** (disyorkan), **atau**
2. **`SMTP_EMAIL`** + **`SMTP_PASSWORD`**.

Tambah pembolehubah di **Render** (atau PaaS lain) → **Environment**, bukan dalam Git.

---

## Resend

1. [resend.com](https://resend.com) → **API Keys** → cipta key (`re_...`).
2. Dalam dashboard hosting (contoh **Render** → **Environment**): `RESEND_API_KEY` = `re_...`.
3. (Pilihan) `RESEND_FROM` — jika kosong, default kod guna `CDEaaS Security <onboarding@resend.dev>` (trial).
4. Redeploy jika perlu → `/health` → `smtp_configured: true`.

---

## SMTP (Gmail)

| Name | Contoh |
|------|--------|
| `SMTP_EMAIL` | `your-service@gmail.com` |
| `SMTP_PASSWORD` | Gmail **App Password** |

Pilihan: `SMTP_SERVER`, `SMTP_PORT`.

---

## Bila masih `false`

- Nama variable salah / nilai kosong.
- Servis belum redeploy selepas ubah env.
- Semak log aplikasi untuk `[EMAIL]` / `[CDEaaS] Email:`.

Jangan commit `.env` ke Git.
