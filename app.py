"""
app.py — Entry point for Railway/Render.
Mounts the license server and Stripe webhook together.
"""

from fastapi import FastAPI
from main import app as license_app
from stripe_webhook import router as stripe_router

# Mount the Stripe webhook router onto the license app
license_app.include_router(stripe_router)

app = license_app
