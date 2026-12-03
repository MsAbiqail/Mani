import asyncio
import hashlib
import hmac
import logging
import secrets
import smtplib
from email.message import EmailMessage

import httpx

from mani_app.config import get_settings


logger = logging.getLogger(__name__)
settings = get_settings()


class VerificationDeliveryError(Exception):
    pass


def generate_verification_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_verification_code(user_id: int, code: str) -> str:
    payload = f"signup-verification:{user_id}:{code}".encode("utf-8")
    return hmac.new(settings.secret_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _send_email_code(email: str, code: str) -> None:
    if not settings.smtp_host or not settings.smtp_from_email:
        raise VerificationDeliveryError("Email verification delivery is not configured.")

    message = EmailMessage()
    message["Subject"] = "Your MANI verification code"
    message["From"] = settings.smtp_from_email
    message["To"] = email
    message.set_content(
        f"Your MANI verification code is {code}. It expires in 10 minutes."
    )

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        if settings.smtp_use_tls:
            server.starttls()
        if settings.smtp_username:
            server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)


async def _send_sms_code(phone: str, code: str) -> None:
    if not (
        settings.twilio_account_sid
        and settings.twilio_auth_token
        and settings.twilio_from_number
    ):
        raise VerificationDeliveryError("SMS verification delivery is not configured.")

    url = (
        "https://api.twilio.com/2010-04-01/Accounts/"
        f"{settings.twilio_account_sid}/Messages.json"
    )
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                url,
                data={
                    "To": phone,
                    "From": settings.twilio_from_number,
                    "Body": f"Your MANI verification code is {code}. It expires in 10 minutes.",
                },
                auth=(settings.twilio_account_sid, settings.twilio_auth_token),
            )
            response.raise_for_status()
    except httpx.HTTPError as error:
        logger.exception("Could not deliver a MANI SMS verification code.")
        raise VerificationDeliveryError(
            "Could not send the SMS verification code. Try again later."
        ) from error


async def send_verification_code(contact: str, channel: str, code: str) -> None:
    if channel == "email":
        try:
            await asyncio.to_thread(_send_email_code, contact, code)
        except (OSError, smtplib.SMTPException) as error:
            logger.exception("Could not deliver a MANI email verification code.")
            raise VerificationDeliveryError(
                "Could not send the email verification code. Try again later."
            ) from error
        return

    await _send_sms_code(contact, code)


async def get_verification_sender():
    return send_verification_code
