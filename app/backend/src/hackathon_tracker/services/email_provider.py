"""Email provider interface and implementations.

Provides an interchangeable email service:
- ResendEmailProvider: Production delivery via Resend API
- ConsoleEmailProvider: Fallback/testing delivery that logs and records outgoing emails
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import logging
from typing import Any, List, Optional
import httpx

from hackathon_tracker.config import settings

logger = logging.getLogger(__name__)


class BaseEmailProvider(ABC):
    """Abstract interface for email delivery providers."""

    @abstractmethod
    def send_email(
        self,
        to_email: str,
        subject: str,
        html_content: str,
        text_content: Optional[str] = None,
    ) -> bool:
        """Sends an email message. Returns True on success, False or raises on error."""
        pass


class ResendEmailProvider(BaseEmailProvider):
    """Production email provider using the Resend REST API."""

    def __init__(self, api_key: Optional[str] = None, from_address: Optional[str] = None, from_name: Optional[str] = None):
        self.api_key = api_key or settings.RESEND_API_KEY
        self.from_address = from_address or settings.EMAIL_FROM_ADDRESS
        self.from_name = from_name or settings.EMAIL_FROM_NAME
        self._fallback = ConsoleEmailProvider()

    def send_email(
        self,
        to_email: str,
        subject: str,
        html_content: str,
        text_content: Optional[str] = None,
    ) -> bool:
        if not self.api_key:
            logger.info("Resend API key is not configured. Falling back to ConsoleEmailProvider.")
            return self._fallback.send_email(to_email, subject, html_content, text_content)

        sender = f"{self.from_name} <{self.from_address}>" if self.from_name else self.from_address
        payload: dict[str, Any] = {
            "from": sender,
            "to": [to_email],
            "subject": subject,
            "html": html_content,
        }
        if text_content:
            payload["text"] = text_content

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            with httpx.Client(timeout=10.0) as client:
                res = client.post("https://api.resend.com/emails", json=payload, headers=headers)
                if res.status_code in (200, 201):
                    logger.info("Email successfully sent to %s via Resend.", to_email)
                    return True
                else:
                    logger.error("Resend API error (%s): %s", res.status_code, res.text)
                    raise RuntimeError(f"Resend API error: {res.status_code} - {res.text}")
        except Exception as exc:
            logger.exception("Failed to deliver email to %s via Resend: %s", to_email, exc)
            raise


class ConsoleEmailProvider(BaseEmailProvider):
    """Fallback and testing email provider that logs and captures emails in memory."""

    sent_emails: List[dict[str, Any]] = []

    def send_email(
        self,
        to_email: str,
        subject: str,
        html_content: str,
        text_content: Optional[str] = None,
    ) -> bool:
        record = {
            "to": to_email,
            "subject": subject,
            "html": html_content,
            "text": text_content,
            "from": settings.EMAIL_FROM_ADDRESS,
        }
        self.sent_emails.append(record)
        logger.info(
            "[ConsoleEmailProvider] Email captured: to=%s, subject=%r",
            to_email,
            subject,
        )
        return True

    @classmethod
    def clear_sent(cls) -> None:
        """Helper for test suites to reset captured emails."""
        cls.sent_emails.clear()


def get_email_provider() -> BaseEmailProvider:
    """Returns configured email provider based on application settings."""
    provider_type = (settings.EMAIL_PROVIDER or "").lower().strip()
    if provider_type == "resend" and settings.RESEND_API_KEY:
        return ResendEmailProvider()
    return ConsoleEmailProvider()
