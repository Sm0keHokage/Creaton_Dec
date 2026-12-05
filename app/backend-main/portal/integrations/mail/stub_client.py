import logging
from collections import deque

from portal.domain.mail import MailMessage
from portal.observability.metrics import MAIL_SENT

log = logging.getLogger(__name__)


class StubMailSender:
    """Заглушка: письмо пишется в лог и хранится в памяти (последние keep)."""

    def __init__(self, keep: int = 100):
        self.outbox: deque[MailMessage] = deque(maxlen=keep)

    async def send(self, message: MailMessage) -> bool:
        log.info("mail (stub) to %s: %s", message.to, message.subject)
        self.outbox.append(message)
        MAIL_SENT.labels("stub").inc()
        return True
