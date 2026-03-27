# Viva evidence checklist (screenshots + dates)

Use with [`FYP_SETTLE_PACK.md`](../FYP_SETTLE_PACK.md) Phase B and [`GO_LIVE_SMOKE_CHECKLIST.md`](../GO_LIVE_SMOKE_CHECKLIST.md).

**Date completed:** _______________

## Minimum screenshots (redact secrets)

| # | What to capture | Done |
|---|-----------------|------|
| 1 | Browser: `GET …/health` showing `"status": "ok"` and `"smtp_configured"` (true/false is fine) | [ ] |
| 2 | Login → OTP screen with **Get code (demo inbox — FYP)** visible (or real inbox if SMTP works) | [ ] |
| 3 | User area: **Upload / encrypt** success | [ ] |
| 4 | **My files** or equivalent list showing the uploaded file | [ ] |
| 5 | **Decrypt / download** flow after OTP (if in scope) | [ ] |
| 6 | (Optional) **Admin** dashboard or audit view | [ ] |

## AWS / config (redact keys and passwords)

| # | What to capture | Done |
|---|-----------------|------|
| 1 | App Runner service **Overview** (service URL visible) | [ ] |
| 2 | Environment variables **names only** (blur values) showing `DATABASE_URL`, `CDEAAS_CORS_ORIGINS`, `AWS_*`, `SMTP_*` as applicable | [ ] |

## Report alignment

- Skim [`FYP_REPORT_CORE_SECTIONS_EN.md`](../FYP_REPORT_CORE_SECTIONS_EN.md) **Viva alignment** table before presenting.
