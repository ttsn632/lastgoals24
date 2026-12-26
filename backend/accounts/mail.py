"""Login mails by SMTP (standard library), or the server log while no server is set."""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from backend.config import Settings

logger = logging.getLogger(__name__)

SMTP_TIMEOUT_SECONDS = 15
TEXT = """Hallo,

mit diesem Link meldest du dich in der Lastgoals24-App an. Öffne ihn auf dem Handy,
auf dem die App installiert ist:

{link}

Der Link gilt {minutes} Minuten und nur einmal. Wenn du keine Anmeldung angefordert
hast, kannst du diese E-Mail ignorieren.

Lastgoals24
"""


class MailError(RuntimeError):
    """The mail server did not accept the message."""


async def send_login_link(settings: Settings, email: str, link: str, minutes: int) -> None:
    """Mail the link. Without `SMTP_HOST` (development) it only goes to the log.

    Raises:
        MailError: if the mail could not be handed over.
    """
    if not settings.smtp_host:
        logger.warning("SMTP_HOST is not set. Login link for %s: %s", email, link)
        return
    message = EmailMessage()
    message["Subject"] = "Dein Anmelde-Link für Lastgoals24"
    message["From"] = settings.smtp_from or settings.smtp_user
    message["To"] = email
    message.set_content(TEXT.format(link=link, minutes=minutes))
    try:
        await asyncio.to_thread(_send, settings, message)
    except (OSError, smtplib.SMTPException) as error:
        logger.error("Sending a login mail failed: %s", type(error).__name__)
        raise MailError from error


def _send(settings: Settings, message: EmailMessage) -> None:
    context = ssl.create_default_context()
    host, port = settings.smtp_host, settings.smtp_port
    server: smtplib.SMTP
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=SMTP_TIMEOUT_SECONDS, context=context)
    else:
        server = smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT_SECONDS)
    with server:
        if port != 465:
            server.starttls(context=context)
        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_pass.get_secret_value())
        server.send_message(message)
