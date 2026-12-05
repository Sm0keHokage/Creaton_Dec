import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from portal.domain.mail import MailMessage
from portal.observability.metrics import MAIL_SENT

log = logging.getLogger(__name__)


class SmtpMailSender:
    """Отправка через SMTP-сервер. Ошибки не пробрасываются: письмо не ушло - send() вернёт False.

    TLS (STARTTLS или SMTPS) всегда с проверкой сертификата и имени хоста: без неё логин, пароль и письма
    можно перехватить. Корпоративный CA - файлом ca_file (SMTP_CA_FILE).
    """

    def __init__(
        self,
        host: str,
        port: int,
        sender: str,
        user: str = "",
        password: str = "",
        starttls: bool = True,
        use_ssl: bool = False,
        timeout_s: float = 10.0,
        ca_file: str = "",
    ):
        self.host = host
        self.port = port
        self.sender = sender
        self.user = user
        self.password = password
        self.starttls = starttls
        self.use_ssl = use_ssl
        self.timeout_s = timeout_s
        self.ca_file = ca_file

    def _tls_context(self) -> ssl.SSLContext:
        return ssl.create_default_context(cafile=self.ca_file or None)

    def _build(self, message: MailMessage) -> EmailMessage:
        email = EmailMessage()
        email["From"] = self.sender
        email["To"] = message.to
        email["Subject"] = message.subject
        email["Date"] = formatdate(localtime=True)
        email["Message-ID"] = make_msgid(domain=self.sender.rpartition("@")[2] or None)
        email.set_content(message.text)
        if message.html:
            email.add_alternative(message.html, subtype="html")
        return email

    def _send_sync(self, email: EmailMessage) -> None:
        if self.use_ssl:
            smtp = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout_s, context=self._tls_context())
        else:
            smtp = smtplib.SMTP(self.host, self.port, timeout=self.timeout_s)
        with smtp:
            if self.starttls and not self.use_ssl:
                smtp.starttls(context=self._tls_context())
            if self.user:
                smtp.login(self.user, self.password)
            smtp.send_message(email)

    async def send(self, message: MailMessage) -> bool:
        try:
            await asyncio.to_thread(self._send_sync, self._build(message))
        except Exception as exc:  # noqa: BLE001
            log.warning("mail to %s failed: %r", message.to, exc)
            MAIL_SENT.labels("error").inc()
            return False
        MAIL_SENT.labels("ok").inc()
        return True
