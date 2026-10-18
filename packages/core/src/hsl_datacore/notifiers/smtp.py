# src/hsl_datacore/notifiers/smtp.py (type: email; not email.py, which would shadow the stdlib package)
"""
E-mail over SMTP — works with any provider (Google Workspace, Microsoft 365, a
transactional relay, the hosting provider's server).

    notifications:
      - type: email
        secret: smtp_url                      # see below
        to: [operaciones@cliente.com.py, luis@example.com]
        from: "Reportes <reportes@example.com>"   # optional; default: the SMTP user

The secret is an SMTP URL; user and password are percent-encoded (@ → %40):
  smtp://user:password@smtp.example.com:587     STARTTLS, required (default port 587)
  smtps://user:password@smtp.example.com:465    TLS from the start (default port 465)
  smtp+insecure://localhost:1025                no TLS — local relays and test servers only
"""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import ClassVar
from urllib.parse import unquote, urlsplit

from pydantic import Field, field_validator

from hsl_datacore.clients.config import NotificationConfig
from hsl_datacore.notifiers import NotifierConfig, NotifyError
from hsl_datacore.secrets import SecretsProvider

DEFAULT_PORTS = {"smtp": 587, "smtps": 465, "smtp+insecure": 25}


class EmailConfig(NotifierConfig):
    to: list[str] = Field(min_length=1)
    from_: str | None = Field(None, alias="from")

    @field_validator("to")
    @classmethod
    def _addresses(cls, value: list[str]) -> list[str]:
        bad = [a for a in value if "@" not in a]
        if bad:
            raise ValueError(f"not e-mail addresses: {', '.join(bad)}")
        return value


class EmailNotifier:
    name: ClassVar[str] = "email"
    Config: ClassVar[type[NotifierConfig]] = EmailConfig
    requires_secret: ClassVar[bool] = True

    def __init__(self, notification: NotificationConfig, secrets: SecretsProvider | None):
        self.notification = notification
        self.config: EmailConfig = EmailConfig.model_validate(notification.model_extra or {})
        self._secrets = secrets

    def _server(self) -> tuple[str, str, int, str, str]:
        """(scheme, host, port, user, password) from the secret. Errors never echo it."""
        name = self.notification.secret
        try:
            url = self._secrets.get(name) if self._secrets and name else None
        except KeyError:
            raise NotifyError(f"secret '{name}' not found") from None
        if url is None:
            raise NotifyError("e-mail notifications need a secret with the SMTP URL")
        parts = urlsplit(url)
        if parts.scheme not in DEFAULT_PORTS or not parts.hostname:
            raise NotifyError(f"secret '{name}' must be an SMTP URL like smtp://user:password@smtp.example.com:587")
        port = parts.port or DEFAULT_PORTS[parts.scheme]
        return parts.scheme, parts.hostname, port, unquote(parts.username or ""), unquote(parts.password or "")

    def message(self, subject: str, body: str, sender: str) -> EmailMessage:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.config.from_ or sender
        msg["To"] = ", ".join(self.config.to)
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain="hsl-datacore")
        msg.set_content(body)
        return msg

    def send(self, subject: str, body: str) -> None:
        scheme, host, port, user, password = self._server()
        sender = self.config.from_ or user or "hsl-datacore@localhost"
        msg = self.message(subject, body, sender)
        context = ssl.create_default_context()
        try:
            if scheme == "smtps":
                connection = smtplib.SMTP_SSL(host, port, timeout=30, context=context)
            else:
                connection = smtplib.SMTP(host, port, timeout=30)
            with connection as smtp:
                if scheme == "smtp":
                    smtp.starttls(context=context)  # raises SMTPNotSupportedError if the server can't
                if user:
                    smtp.login(user, password)
                smtp.send_message(msg)
        except smtplib.SMTPAuthenticationError:
            raise NotifyError(f"SMTP {host}:{port}: login failed for user '{user}'") from None
        except (smtplib.SMTPException, OSError) as e:
            raise NotifyError(f"SMTP {host}:{port}: {type(e).__name__}: {e}") from None
