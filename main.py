"""
license_server/main.py
FastAPI license server for RobloxTrader.

Endpoints:
  POST /activate   — bind a license key to a machine for the first time
  POST /validate   — check key + machine on every app startup
  GET  /version    — return latest version manifest for auto-updater
  POST /admin/generate  — (protected) generate a new license key

Deploy free on Railway.app or Render.com — see README.md
"""

import os
import time
import secrets
import hashlib
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from supabase import create_client, Client

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Supabase client — set these in your Railway/Render environment variables
# ---------------------------------------------------------------------------
SUPABASE_URL: str = os.environ["SUPABASE_URL"]
SUPABASE_KEY: str = os.environ["SUPABASE_SERVICE_KEY"]   # service role key
ADMIN_SECRET: str = os.environ["ADMIN_SECRET"]           # your private admin token
SIGNING_SECRET: str = os.environ["SIGNING_SECRET"]       # used to sign responses

db: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

app = FastAPI(title="RobloxTrader License Server", docs_url=None, redoc_url=None)

# ---------------------------------------------------------------------------
# Supabase table schema (run once in Supabase SQL editor):
#
# create table licenses (
#   id           bigserial primary key,
#   key          text unique not null,
#   machine_id   text,
#   plan         text not null default 'standard',
#   activated_at timestamptz,
#   expires_at   timestamptz,
#   active       boolean not null default true,
#   created_at   timestamptz not null default now(),
#   note         text
# );
# ---------------------------------------------------------------------------

MAX_MACHINES_PER_KEY = 1   # change to 2-3 if you want multi-seat licenses


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class ActivateRequest(BaseModel):
    key: str
    machine_id: str
    app_version: str


class ValidateRequest(BaseModel):
    key: str
    machine_id: str
    app_version: str


class GenerateRequest(BaseModel):
    plan: str = "standard"
    expires_days: Optional[int] = None   # None = lifetime
    note: Optional[str] = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sign(payload: str) -> str:
    """HMAC-style signature so client can verify response wasn't tampered with."""
    raw = f"{payload}:{SIGNING_SECRET}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _get_license(key: str) -> Optional[dict]:
    res = db.table("licenses").select("*").eq("key", key).execute()
    return res.data[0] if res.data else None


def _is_expired(row: dict) -> bool:
    if not row.get("expires_at"):
        return False
    exp = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
    return datetime.now(timezone.utc) > exp


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.post("/activate")
async def activate(req: ActivateRequest):
    """
    Called the first time a user runs the app on a new machine.
    Binds the key to their machine_id if not already bound.
    """
    log.info("Activate: key=%s machine=%s", req.key[:8] + "...", req.machine_id[:8] + "...")

    row = _get_license(req.key)
    if not row:
        raise HTTPException(status_code=404, detail="License key not found.")
    if not row["active"]:
        raise HTTPException(status_code=403, detail="License key has been revoked.")
    if _is_expired(row):
        raise HTTPException(status_code=403, detail="License key has expired.")

    existing_machine = row.get("machine_id")

    if existing_machine is None:
        # First activation — bind to this machine
        db.table("licenses").update({
            "machine_id": req.machine_id,
            "activated_at": datetime.now(timezone.utc).isoformat(),
        }).eq("key", req.key).execute()
        log.info("Key %s activated on machine %s", req.key[:8] + "...", req.machine_id[:8] + "...")
        status = "activated"

    elif existing_machine == req.machine_id:
        # Already bound to this machine — OK
        status = "already_activated"

    else:
        # Bound to a different machine
        raise HTTPException(
            status_code=403,
            detail=(
                "This license key is already activated on a different machine. "
                "Contact support to transfer your license."
            )
        )

    payload = f"{req.key}:{req.machine_id}:{status}"
    return {
        "valid": True,
        "status": status,
        "plan": row["plan"],
        "expires_at": row.get("expires_at"),
        "sig": _sign(payload),
    }


@app.post("/validate")
async def validate(req: ValidateRequest):
    """
    Called on every app startup. Fast check — key + machine must match.
    """
    row = _get_license(req.key)
    if not row:
        return JSONResponse({"valid": False, "reason": "key_not_found"})
    if not row["active"]:
        return JSONResponse({"valid": False, "reason": "revoked"})
    if _is_expired(row):
        return JSONResponse({"valid": False, "reason": "expired"})
    if row.get("machine_id") != req.machine_id:
        return JSONResponse({"valid": False, "reason": "machine_mismatch"})

    payload = f"{req.key}:{req.machine_id}:valid"
    return {
        "valid": True,
        "plan": row["plan"],
        "expires_at": row.get("expires_at"),
        "sig": _sign(payload),
    }


@app.get("/version")
async def version():
    """
    Returns the latest version manifest for the auto-updater.
    Edit this manually when you ship a new release,
    or store in Supabase and update via the admin panel.
    """
    return {
        "latest": os.environ.get("APP_VERSION_LATEST", "1.0.0"),
        "min_supported": os.environ.get("APP_VERSION_MIN", "1.0.0"),
        "download_url": os.environ.get("APP_DOWNLOAD_URL", ""),
        "sha256": os.environ.get("APP_SHA256", ""),
        "release_notes": os.environ.get("APP_RELEASE_NOTES", ""),
        "force_update": os.environ.get("APP_FORCE_UPDATE", "false").lower() == "true",
    }


@app.post("/admin/generate")
async def admin_generate(req: GenerateRequest, x_admin_secret: str = Header(...)):
    """
    Generate a new license key. Protected by ADMIN_SECRET header.
    Call this from your Stripe webhook handler or manually.
    """
    if x_admin_secret != ADMIN_SECRET:
        raise HTTPException(status_code=401, detail="Unauthorized.")

    key = "RTBOT-" + "-".join(
        secrets.token_hex(2).upper() for _ in range(4)
    )

    expires_at = None
    if req.expires_days is not None:
        expires_at = datetime.now(timezone.utc).timestamp() + (req.expires_days * 86400)
        expires_at = datetime.fromtimestamp(expires_at, tz=timezone.utc).isoformat()

    db.table("licenses").insert({
        "key": key,
        "plan": req.plan,
        "expires_at": expires_at,
        "note": req.note,
    }).execute()

    log.info("Generated key %s (plan=%s)", key, req.plan)
    return {"key": key, "plan": req.plan, "expires_at": expires_at}


@app.post("/admin/revoke")
async def admin_revoke(key: str, x_admin_secret: str = Header(...)):
    """Revoke a license key immediately."""
    if x_admin_secret != ADMIN_SECRET:
        raise HTTPException(status_code=401, detail="Unauthorized.")
    db.table("licenses").update({"active": False}).eq("key", key).execute()
    return {"revoked": key}


@app.get("/health")
async def health():
    return {"status": "ok", "ts": int(time.time())}
