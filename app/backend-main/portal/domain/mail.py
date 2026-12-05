from dataclasses import dataclass
from typing import Protocol


@dataclass
class MailMessage:
    to: str
    subject: str
    text: str
    html: str | None = None


class MailSender(Protocol):
    async def send(self, message: MailMessage) -> bool: ...
