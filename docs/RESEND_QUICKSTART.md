# Resend — aktifkan OTP e-mel (pantas)

Kod backend sudah sokong Resend (`app/services/email_service.py`). Anda hanya perlu **akaun + env var**.

## 1. Akaun & API key

1. Buka [https://resend.com](https://resend.com) → daftar / log masuk.
2. **API Keys** → **Create API Key** → salin nilai (`re_...`).

## 2. Local (`.env` di folder backend)

```env
RESEND_API_KEY=re_xxxxxxxx
```

(Optional) Alamat `from` sendiri selepas verify domain di Resend:

```env
RESEND_FROM=CDEaaS Security <noreply@domain-anda.com>
```

Jika **tidak** set `RESEND_FROM`, backend guna `CDEaaS Security <onboarding@resend.dev>` (sesuai untuk cubaan — ikut had polisi Resend).

Restart backend → `GET http://127.0.0.1:8000/health` → `"smtp_configured": true`.

## 3. AWS App Runner

1. Servis anda → **Configuration** → **Environment variables**.
2. Tambah `RESEND_API_KEY` = `re_...` (satu baris, jangan commit ke Git).
3. **Save** → tunggu deploy siap.
4. Semak `/health` dan **CloudWatch logs**: cari `Email: Resend configured`.

## 4. Nota

- **Jangan** letak key dalam GitHub.
- Jika `RESEND_API_KEY` diset, backend **utamakan Resend** (SMTP diabaikan untuk OTP).
- Panduan penuh (SMTP alternatif): [`SMTP_APP_RUNNER.md`](SMTP_APP_RUNNER.md).
