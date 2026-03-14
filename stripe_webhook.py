"""
license_server/stripe_webhook.py
Stripe webhook handler — generates a license key when a payment completes
and emails it to the buyer.

Add this as a separate route or mount it alongside main.py.

Environment variables needed:
  STRIPE_SECRET_KEY       — from Stripe dashboard
  STRIPE_WEBHOOK_SECRET   — from Stripe webhook endpoint settings
  SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS  — for sending emails
  ADMIN_SECRET            — same as in main.py (to call /admin/generate)
  LICENSE_SERVER_URL      — URL of your deployed license server
"""

import os
import json
import hmac
import hashlib
import smtplib
import logging
import requests
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

import stripe
from fastapi import APIRouter, Request, HTTPException

log = logging.getLogger(__name__)
router = APIRouter()

stripe.api_key = os.environ.get("STRIPE_SECRET_KEY", "")
WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
ADMIN_SECRET   = os.environ.get("ADMIN_SECRET", "")
SERVER_URL     = os.environ.get("LICENSE_SERVER_URL", "http://localhost:8000")


def _generate_key(plan: str = "standard", note: str = "") -> str:
    """Call our own /admin/generate endpoint to create a key."""
    r = requests.post(
        f"{SERVER_URL}/admin/generate",
        json={"plan": plan, "note": note},
        headers={"x-admin-secret": ADMIN_SECRET},
        timeout=10,
    )
    r.raise_for_status()
    return r.json()["key"]


def _send_key_email(to_email: str, key: str, customer_name: str) -> None:
    """Send the license key to the buyer via email."""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = "Your RobloxTrader License Key"
    msg["From"]    = os.environ.get("SMTP_USER", "noreply@yourdomain.com")
    msg["To"]      = to_email

    text = f"""
Hi {customer_name or "there"},

Thank you for your purchase!

Your RobloxTrader license key is:

  {key}

To activate:
1. Download RobloxTrader from the link in your receipt.
2. Run RobloxTrader.exe
3. Enter your license key when prompted.

Your key is tied to one machine. If you need to transfer it, contact support.

— RobloxTrader Team
""".strip()

    html = f"""
<html><body>
<p>Hi {customer_name or "there"},</p>
<p>Thank you for your purchase!</p>
<p>Your <strong>RobloxTrader</strong> license key is:</p>
<pre style="background:#1a1a2e;color:#00ff88;padding:16px;font-size:18px;border-radius:8px;
            letter-spacing:2px;">{key}</pre>
<p><strong>To activate:</strong></p>
<ol>
  <li>Download RobloxTrader from the link in your receipt.</li>
  <li>Run <code>RobloxTrader.exe</code></li>
  <li>Enter your license key when prompted.</li>
</ol>
<p>Your key is tied to one machine. Contact support to transfer.</p>
<p>— RobloxTrader Team</p>
</body></html>
"""

    msg.attach(MIMEText(text, "plain"))
    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP_SSL(
            os.environ["SMTP_HOST"],
            int(os.environ.get("SMTP_PORT", 465))
        ) as server:
            server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
            server.sendmail(msg["From"], [to_email], msg.as_string())
        log.info("License key emailed to %s", to_email)
    except Exception as e:
        log.error("Failed to send email to %s: %s", to_email, e)
        raise


@router.post("/stripe/webhook")
async def stripe_webhook(request: Request):
    payload   = await request.body()
    sig_header = request.headers.get("stripe-signature", "")

    # Verify the webhook came from Stripe
    try:
        event = stripe.Webhook.construct_event(payload, sig_header, WEBHOOK_SECRET)
    except stripe.error.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="Invalid Stripe signature.")

    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]

        customer_email = session.get("customer_details", {}).get("email", "")
        customer_name  = session.get("customer_details", {}).get("name", "")
        # Store the Stripe session ID as the note for traceability
        note = f"stripe_session:{session['id']}"

        # Determine plan from metadata (set this in your Stripe product)
        plan = session.get("metadata", {}).get("plan", "standard")

        try:
            key = _generate_key(plan=plan, note=note)
            _send_key_email(customer_email, key, customer_name)
            log.info("License issued for %s (session %s)", customer_email, session["id"])
        except Exception as e:
            log.error("Failed to issue license for session %s: %s", session["id"], e)
            # Don't raise — return 200 so Stripe doesn't retry
            # Log to your monitoring instead

    return {"received": True}
