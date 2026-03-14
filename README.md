# RobloxTrader License Server

Backend license validation server for RobloxTrader. Built with FastAPI + Supabase. Deploys free on Railway.

---

## What This Does

- Issues and validates license keys for paying customers
- Binds each key to one machine (prevents sharing)
- Generates keys automatically when a Stripe payment completes
- Emails the key to the buyer
- Serves the auto-updater version manifest

---

## Deploy to Render (5 minutes)

### 1. Fork or push this repo to GitHub

### 2. Create your Supabase database

Go to https://supabase.com → New Project → SQL Editor → run this:

```sql
create table licenses (
  id           bigserial primary key,
  key          text unique not null,
  machine_id   text,
  plan         text not null default 'standard',
  activated_at timestamptz,
  expires_at   timestamptz,
  active       boolean not null default true,
  created_at   timestamptz not null default now(),
  note         text
);

create index idx_licenses_key on licenses(key);
```

Then go to **Settings → API** and copy:
- **Project URL** → `SUPABASE_URL`
- **service_role** secret → `SUPABASE_SERVICE_KEY`

### 3. Deploy on Render

1. Go to https://render.com → **New → Web Service**
2. Connect your GitHub account and select this repo
3. Render auto-detects the settings from `render.yaml`
4. Click **Environment** and fill in all the variables below (marked `sync: false` in render.yaml need manual values)
5. Click **Create Web Service** — deploys in about 60 seconds
6. Copy your Render URL (e.g. `https://robloxtrader-license-server.onrender.com`) → set as `LICENSE_SERVER_URL`

> **Free tier note:** Render free services spin down after 15 minutes of inactivity
> and take ~30 seconds to wake up on the next request. This means the first
> startup validation of the day may be slow. To avoid this, add a free uptime
> monitor (e.g. https://uptimerobot.com) that pings your `/health` endpoint
> every 10 minutes — keeps the server warm at no cost.

---

## Environment Variables

Set all of these in your Render service under **Environment**:

| Variable | Description |
|---|---|
| `SUPABASE_URL` | From Supabase Settings → API |
| `SUPABASE_SERVICE_KEY` | service_role key from Supabase |
| `ADMIN_SECRET` | Any long random string — protects /admin endpoints |
| `SIGNING_SECRET` | Any long random string — signs server responses |
| `APP_VERSION_LATEST` | Current latest version, e.g. `1.0.0` |
| `APP_VERSION_MIN` | Minimum supported version, e.g. `1.0.0` |
| `APP_DOWNLOAD_URL` | CDN URL to the latest .zip release |
| `APP_SHA256` | SHA256 hash of the zip (printed by build pipeline) |
| `APP_RELEASE_NOTES` | What's new in the latest version |
| `APP_FORCE_UPDATE` | `true` to force all users to update, `false` otherwise |
| `STRIPE_SECRET_KEY` | From Stripe Dashboard → Developers → API keys |
| `STRIPE_WEBHOOK_SECRET` | From Stripe Dashboard → Webhooks → signing secret |
| `SMTP_HOST` | e.g. `smtp.gmail.com` |
| `SMTP_PORT` | e.g. `465` |
| `SMTP_USER` | Your sending email address |
| `SMTP_PASS` | Your email app password |
| `LICENSE_SERVER_URL` | Your Railway public URL, e.g. `https://your-app.railway.app` |

**Generate strong secrets:**
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

---

## Set Up Stripe Webhook

1. Stripe Dashboard → **Developers → Webhooks → Add endpoint**
2. URL: `https://your-app.railway.app/stripe/webhook`
3. Events to listen for: `checkout.session.completed`
4. Copy the **signing secret** → set as `STRIPE_WEBHOOK_SECRET`
5. On your Stripe Product, add metadata: `plan = standard`

---

## API Endpoints

### `POST /activate`
Called on first run. Binds the license key to the user's machine.
```json
{ "key": "RTBOT-XXXX-XXXX-XXXX-XXXX", "machine_id": "abc123", "app_version": "1.0.0" }
```

### `POST /validate`
Called on every startup. Fast check.
```json
{ "key": "RTBOT-XXXX-XXXX-XXXX-XXXX", "machine_id": "abc123", "app_version": "1.0.0" }
```

### `GET /version`
Returns update manifest for the auto-updater.

### `POST /admin/generate`
Generate a new license key. Requires `x-admin-secret` header.
```bash
curl -X POST https://your-app.railway.app/admin/generate \
  -H "x-admin-secret: YOUR_ADMIN_SECRET" \
  -H "Content-Type: application/json" \
  -d '{"plan": "standard", "note": "manual issue"}'
```

### `POST /admin/revoke?key=RTBOT-XXXX`
Revoke a key immediately. Requires `x-admin-secret` header.

### `GET /health`
Health check. Returns `{"status": "ok"}`.

---

## Common Support Tasks

**Customer got a new PC — transfer their license:**
```bash
# 1. Revoke old key
curl -X POST https://your-app.railway.app/admin/revoke?key=RTBOT-OLD-KEY \
  -H "x-admin-secret: YOUR_SECRET"

# 2. Generate new key
curl -X POST https://your-app.railway.app/admin/generate \
  -H "x-admin-secret: YOUR_SECRET" \
  -H "Content-Type: application/json" \
  -d '{"plan": "standard", "note": "transfer - old key RTBOT-OLD-KEY"}'
```

**Push a new update to all users:**
```
1. Build new version with build pipeline
2. Upload zip to CDN
3. In Render Dashboard → Environment, update:
   APP_VERSION_LATEST = 1.1.0
   APP_DOWNLOAD_URL   = https://cdn.../RobloxTrader-1.1.0-win64.zip
   APP_SHA256         = <hash from build>
   APP_RELEASE_NOTES  = What changed
4. All users see update prompt on next startup
```

**Force everyone to update (e.g. Roblox broke something):**
```
In Render → Environment:
APP_FORCE_UPDATE  = true
APP_VERSION_MIN   = 1.1.0
```
