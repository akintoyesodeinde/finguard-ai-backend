"""Adapter-based PaymentEventProvider protocol and Paystack Test Mode sandbox adapter."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from app.core.resilience import CircuitBreaker, retry_with_backoff
from app.core.security import verify_hmac_sha512


class PaymentEventProvider(Protocol):
    def verify_webhook(self, raw_body: bytes, signature: str) -> bool:
        ...

    async def verify_transaction(self, reference: str) -> dict[str, Any]:
        ...

    def normalize_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        ...


class PaystackTestModeProvider:
    """Paystack Test Mode adapter enforcing test-only credentials & HMAC-SHA512 webhook checks."""

    provider_code = "PAYSTACK_TEST"

    def __init__(
        self,
        *,
        secret_key: str,
        webhook_secret: str | None = None,
        base_url: str = "https://api.paystack.co",
    ) -> None:
        if secret_key.strip().startswith("sk_live_"):
            raise ValueError(
                "Live Paystack secret keys (sk_live_*) are strictly rejected by FinGuard AI."
            )
        self.secret_key = secret_key
        self.webhook_secret = webhook_secret or secret_key
        self.base_url = base_url.rstrip("/")
        self._breaker = CircuitBreaker("paystack_sandbox_api", failure_threshold=5)

    def verify_webhook(self, raw_body: bytes, signature: str) -> bool:
        """Constant-time HMAC-SHA512 verification against raw request body."""
        return verify_hmac_sha512(raw_body, self.webhook_secret, signature)

    async def verify_transaction(self, reference: str) -> dict[str, Any]:
        """Independently verify a sandbox transaction reference against Paystack Test Mode API."""
        url = f"{self.base_url}/transaction/verify/{reference}"
        headers = {"Authorization": f"Bearer {self.secret_key}"}

        async def _fetch() -> dict[str, Any]:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(url, headers=headers)
                resp.raise_for_status()
                return dict(resp.json())

        return await self._breaker.call_async(retry_with_backoff, _fetch, max_attempts=3)

    def normalize_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Normalize Paystack webhook payload into FinGuard AI's canonical transaction schema."""
        data = payload.get("data") or {}
        customer_data = data.get("customer") or {}
        metadata = data.get("metadata") or {}
        raw_channel = str(data.get("channel") or "CARD").upper()
        channel_map = {
            "CARD": "CARD",
            "BANK": "INTERNET_BANKING",
            "BANK_TRANSFER": "INTERNET_BANKING",
            "USSD": "MOBILE_BANKING",
            "MOBILE_MONEY": "WALLET",
            "DEDICATED_NUBAN": "INTERNET_BANKING",
            "QR": "MOBILE_BANKING",
        }
        occurred = (
            data.get("paid_at")
            or data.get("created_at")
            or datetime.now(UTC).isoformat()
        )
        return {
            "external_reference": str(data.get("reference") or f"PSK-{data.get('id', 'UNKNOWN')}"),
            "customer_reference": str(
                customer_data.get("customer_code")
                or customer_data.get("email")
                or f"PSK-CUST-{data.get('id', '0')}"
            ),
            "amount_minor": int(data.get("amount") or 100),
            "currency": str(data.get("currency") or "NGN").upper(),
            "transaction_type": "PAYMENT" if payload.get("event", "").startswith("charge") else "TRANSFER",
            "channel": channel_map.get(raw_channel, "API"),
            "country": str(
                (data.get("authorization") or {}).get("country_code")
                or metadata.get("country")
                or "NG"
            ).upper()[:2],
            "device_reference": metadata.get("device_reference") or data.get("ip_address"),
            "beneficiary_reference": metadata.get("beneficiary_reference") or "PAYSTACK-MERCHANT-SANDBOX",
            "ip_address": data.get("ip_address"),
            "occurred_at": occurred,
            "metadata": {"paystack_event": payload.get("event"), "sandbox": True},
        }
