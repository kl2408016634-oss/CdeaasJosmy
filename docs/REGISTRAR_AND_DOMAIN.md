# Domain registrar choice (FYP / production)

## Recommendation (in order)

1. **Cloudflare Registrar** (if it supports your TLD in your country)  
   - **Why:** Often the lowest **renewal** price (near wholesale), DNS included, solid uptime.  
   - **Check:** Compare **renewal** price on Cloudflare vs promo “first year” prices elsewhere.

2. **Namecheap** (good fallback)  
   - **Why:** Easy UI, student-friendly, widely supports TLDs.  
   - Watch for: first-year discounts that jump on renewal — compare **year 2+** cost.

## What to compare before you buy

| Criterion        | Notes |
|-----------------|--------|
| Renewal price   | More important than first-year promo |
| DNS / WHOIS     | Free DNS is enough; privacy often included or cheap |
| Your TLD        | Some registrars cannot sell `.edu`, some ccTLDs, etc. |

## DNS layout (for CDEaaS)

After deployment, you will point:

- **Frontend:** e.g. `www.yourdomain.com` (or apex `yourdomain.com`) → static host / CDN.
- **API:** e.g. `api.yourdomain.com` → your backend service URL.

Exact values come from your cloud console (see [DEPLOY_AWS.md](../DEPLOY_AWS.md)).

## Your decision checklist

- [ ] Chosen registrar (Cloudflare preferred, else Namecheap).
- [ ] Confirmed TLD is supported and **renewal** price is acceptable.
- [ ] Domain purchased; DNS will be edited only after frontend/backend URLs exist.
