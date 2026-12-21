"""Delivery channels. ``EmailChannel`` is an interface; ``SmtpEmailChannel`` is the only adapter
and is active only when ``SMTP_HOST`` is configured. Without configuration nothing is ever
reported as sent."""

from __future__ import annotations

import smtplib
import ssl
from abc import ABC, abstractmethod
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from flask import current_app


class EmailNotConfigured(Exception):
    """The SMTP channel has no configuration (the delivery is SKIPPED, not failed)."""


@dataclass(frozen=True)
class EmailMessageData:
    to: str
    subject: str
    body: str


class EmailChannel(ABC):
    @property
    @abstractmethod
    def configured(self) -> bool: ...

    @abstractmethod
    def send(self, message: EmailMessageData) -> None:
        """Send or raise (``EmailNotConfigured`` / any transport error)."""


class SmtpEmailChannel(EmailChannel):
    def __init__(self, config: dict) -> None:
        self.host = config.get("SMTP_HOST")
        self.port = int(config.get("SMTP_PORT") or 587)
        self.user = config.get("SMTP_USER")
        self.password = config.get("SMTP_PASSWORD")
        self.sender = config.get("SMTP_FROM") or self.user
        self.starttls = bool(config.get("SMTP_STARTTLS", True))
        self.timeout = int(config.get("NOTIFY_TIMEOUT_SECONDS") or 10)

    @property
    def configured(self) -> bool:
        return bool(self.host and self.sender)

    def send(self, message: EmailMessageData) -> None:
        if not self.configured:
            raise EmailNotConfigured("SMTP no configurado (SMTP_HOST / SMTP_FROM).")
        mail = EmailMessage()
        mail["From"] = self.sender
        mail["To"] = message.to
        mail["Subject"] = message.subject.replace("\r", " ").replace("\n", " ")[:200]
        mail["Date"] = formatdate(localtime=False)
        mail["Message-ID"] = make_msgid()
        mail.set_content(message.body)
        with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as smtp:
            smtp.ehlo()
            if self.starttls:
                smtp.starttls(context=ssl.create_default_context())
                smtp.ehlo()
            if self.user and self.password:
                smtp.login(self.user, self.password)
            refused = smtp.send_message(mail)
            if refused:
                raise smtplib.SMTPRecipientsRefused(refused)


def get_email_channel() -> EmailChannel:
    return SmtpEmailChannel(current_app.config)
