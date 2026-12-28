"""Optional FastAPI adapter. Applications supply their own durable event handler."""

from collections.abc import Callable

from .errors import ConfigurationError, ProviderError, WebhookVerificationError
from .models import WebhookEvent
from .webhooks import PlaidWebhookVerifier


def create_webhook_app(
    verifier: PlaidWebhookVerifier,
    enqueue: Callable[[WebhookEvent], None],
):
    """Create a receiver at POST /webhooks/plaid.

    enqueue must durably record the notification or raise; do not perform a long
    transaction sync inside it. The caller owns Item lookup, deduplication, and workers.
    """
    try:
        from fastapi import FastAPI, HTTPException, Request
        from starlette.concurrency import run_in_threadpool
    except ImportError:
        raise ConfigurationError("Install myfinancekit[server] to serve webhooks.") from None

    app = FastAPI(title="MyFinanceKit Webhooks", docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/webhooks/plaid")
    async def receive(request: Request):
        signature = request.headers.get("Plaid-Verification", "")
        if not signature:
            raise HTTPException(400, "Missing webhook verification header.")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 1_000_000:
                raise HTTPException(413, "Webhook body is too large.")
        try:
            event = await run_in_threadpool(verifier.verify, bytes(body), signature)
        except WebhookVerificationError:
            raise HTTPException(400, "Invalid webhook.") from None
        except ProviderError:
            raise HTTPException(503, "Verification unavailable.") from None
        try:
            await run_in_threadpool(enqueue, event)
        except Exception:
            # Fail closed. Plaid may retry, so the enqueue operation must be idempotent.
            raise HTTPException(503, "Event queue unavailable.") from None
        return {"accepted": True}

    return app
