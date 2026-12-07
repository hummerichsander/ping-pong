"""Outgoing email: a `Mailer` protocol, an SMTP implementation, one that logs, and the factory."""

import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from app.config import Settings

log = logging.getLogger("app.mail")

SMTP_TIMEOUT_S = 15


class Mailer(Protocol):
    """Anything that can send a plain-text message."""

    def send(self, to: str, subject: str, body: str) -> None:
        """Send `body` to the address `to`."""
        ...


class SmtpMailer:
    """Sends through an SMTP server with `starttls`, `ssl` or no transport security."""

    def __init__(
        self,
        host: str,
        port: int,
        security: str,
        user: str,
        password: str,
        sender: str,
    ) -> None:
        if security not in ("starttls", "ssl", "none"):
            raise ValueError(f"SMTP_SECURITY must be starttls, ssl or none, not {security!r}")
        self.host, self.port, self.security = host, port, security
        self.user, self.password, self.sender = user, password, sender

    def send(self, to: str, subject: str, body: str) -> None:
        """Send one message; raises `OSError` or `smtplib.SMTPException` on failure."""
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        if self.security == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(
                self.host, self.port, timeout=SMTP_TIMEOUT_S, context=ssl.create_default_context()
            )
        else:
            server = smtplib.SMTP(self.host, self.port, timeout=SMTP_TIMEOUT_S)
        with server:
            if self.security == "starttls":
                server.starttls(context=ssl.create_default_context())
            if self.user:
                server.login(self.user, self.password)
            server.send_message(message)


class LogMailer:
    """Writes the whole message to the log at WARNING; used while no mail server is configured."""

    def send(self, to: str, subject: str, body: str) -> None:
        """Log the message so a sign-in link can be read from the container log."""
        log.warning("Mail not sent (no SMTP_HOST). To: %s | Subject: %s\n%s", to, subject, body)


def make_mailer(settings: Settings) -> Mailer:
    """An `SmtpMailer` when `SMTP_HOST` is set, otherwise a `LogMailer`."""
    if not settings.smtp_host:
        return LogMailer()
    return SmtpMailer(
        settings.smtp_host,
        settings.smtp_port,
        settings.smtp_security.lower(),
        settings.smtp_user,
        settings.smtp_password,
        settings.mail_from,
    )


def send_safely(mailer: Mailer, to: str, subject: str, body: str) -> None:
    """Send in a background task: a failure is logged, never raised into the finished response."""
    try:
        mailer.send(to, subject, body)
    except Exception:
        log.exception("Sending mail to %s failed", to)
