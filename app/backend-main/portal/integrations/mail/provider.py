"""Почта: отправка писем. Две реализации:
- SmtpMailSender - через SMTP-сервер (MAIL_MODE=smtp, настройки SMTP_*);
- StubMailSender - заглушка: письмо пишется в лог и хранится в памяти (последние 100).
"""

from portal.config import get_settings
from portal.domain.mail import MailSender
from portal.integrations.mail.smtp_client import SmtpMailSender
from portal.integrations.mail.stub_client import StubMailSender

_sender: MailSender | None = None


def get_mail_sender() -> MailSender:
    global _sender
    if _sender is None:
        settings = get_settings()
        if settings.mail_mode == "smtp" and settings.smtp_host:
            _sender = SmtpMailSender(
                settings.smtp_host,
                settings.smtp_port,
                settings.smtp_from,
                settings.smtp_user,
                settings.smtp_password,
                settings.smtp_starttls,
                settings.smtp_ssl,
                settings.smtp_timeout_s,
                settings.smtp_ca_file,
            )
        else:
            _sender = StubMailSender()
    return _sender


def set_mail_sender(sender: MailSender | None) -> None:
    """Подмена отправителя в тестах; None - выбрать заново по настройкам."""
    global _sender
    _sender = sender
