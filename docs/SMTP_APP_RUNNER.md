# E-mel di App Runner: Resend (disyorkan) atau SMTP

Backend: `app/services/email_service.py`. Field `/health` → **`smtp_configured`** ialah `true` jika **salah satu** diset:

1. **`RESEND_API_KEY`** (API HTTP — mudah, tiada port SMTP), **atau**
2. **`SMTP_EMAIL` + `SMTP_PASSWORD`** (Gmail app password / SMTP biasa).

Jika **`RESEND_API_KEY`** diset, penghantaran guna **Resend dahulu** (SMTP diabaikan untuk OTP).

---

## Pilihan A — Resend (disyorkan jika SMTP susah)

1. Daftar di [https://resend.com](https://resend.com) → **API Keys** → cipta key (`re_...`).
2. App Runner → **Configuration** → **Environment variables**:
   - `RESEND_API_KEY` = `re_...` (satu baris, tanpa petik).
3. (Pilihan) `RESEND_FROM` — untuk percubaan awal boleh biarkan kosong; default kod guna `CDEaaS Security <onboarding@resend.dev>` (had Resend trial). Untuk production, verify domain di Resend dan set contoh: `CDEaaS Security <noreply@domainanda.com>`.
4. **Save** → tunggu **deploy** siap → `GET /health` → `smtp_configured: true`.
5. Logs: `[CDEaaS] Email: Resend configured (RESEND_API_KEY).`

**Jangan** commit key ke GitHub — hanya di App Runner / `.env` local.

---

## Pilihan B — SMTP (Gmail)

| Nama (mesti tepat) | Contoh |
|--------------------|--------|
| `SMTP_EMAIL` | `your-service@gmail.com` |
| `SMTP_PASSWORD` | Gmail **App Password** |

Pilihan: `SMTP_SERVER` (default `smtp.gmail.com`), `SMTP_PORT` (default `587`).

### Langkah di App Runner

1. **Environment variables** → `SMTP_EMAIL`, `SMTP_PASSWORD` → **Save** → tunggu deploy.
2. Uji `/health` — `smtp_configured` harus `true`.
3. Logs: `[CDEaaS] Email: SMTP configured ...`

### Gmail App Password

Google Account → **Security** → **2-Step Verification** → **App passwords** → cipta untuk Mail.

---

## Bila `smtp_configured` masih `false`

- Nama variable salah atau nilai kosong.
- Variable pada **servis salah** atau bukan **runtime** instance.
- Deployment belum selesai — refresh atau **Deploy latest version**.

## Nota

- **Secrets Manager** tidak wajib untuk env biasa.
- Jangan commit `.env` (sudah dalam `.gitignore`).
