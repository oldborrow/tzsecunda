import logging
from typing import Any

from fastapi import FastAPI, Request

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger("webhook_sink")

app = FastAPI(title="Webhook Sink")

received: list[dict[str, Any]] = []


@app.post("/webhook")
async def receive_webhook(request: Request) -> dict[str, str]:
    body = await request.json()
    entry = {
        "body": body,
        "signature": request.headers.get("X-Webhook-Signature", ""),
    }
    received.append(entry)
    logger.info("webhook received: %s", entry)
    return {"status": "received"}


@app.get("/received")
async def list_received() -> list[dict[str, Any]]:
    return received
