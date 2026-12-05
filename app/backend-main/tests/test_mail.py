"""Почта: заглушка, SMTP, автоответ из портала (вариант B). Тесту автоответа нужна PostgreSQL."""

import ssl

import pytest

from portal.domain.mail import MailMessage
from portal.integrations.mail import smtp_client
from portal.integrations.mail.provider import get_mail_sender, set_mail_sender
from portal.integrations.mail.smtp_client import SmtpMailSender
from portal.integrations.mail.stub_client import StubMailSender

KEY = {"X-Internal-Key": "test-internal"}
AUTOREPLY = "/api/internal/autoreply/mail"


class FakeSmtp:
    sent: list = []
    calls: list = []
    fail = False

    def __init__(self, host, port, timeout):
        if FakeSmtp.fail:
            raise OSError("connection refused")
        FakeSmtp.calls.append(("connect", host, port, timeout))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, *, context=None):
        # Контекст должен проверять сертификат и имя хоста, иначе пароль SMTP перехватывается
        FakeSmtp.calls.append(("starttls", context.verify_mode, context.check_hostname))

    def login(self, user, password):
        FakeSmtp.calls.append(("login", user, password))

    def send_message(self, email):
        FakeSmtp.sent.append(email)


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSmtp.sent, FakeSmtp.calls, FakeSmtp.fail = [], [], False
    monkeypatch.setattr(smtp_client.smtplib, "SMTP", FakeSmtp)
    return FakeSmtp


async def test_stub_keeps_letters():
    stub = StubMailSender(keep=2)
    for n in range(3):
        assert await stub.send(MailMessage(to=f"u{n}@example.local", subject="Тема", text="Текст"))
    assert [m.to for m in stub.outbox] == ["u1@example.local", "u2@example.local"]


def test_stub_by_default():
    set_mail_sender(None)
    try:
        assert isinstance(get_mail_sender(), StubMailSender)
    finally:
        set_mail_sender(None)


async def test_smtp_sender(fake_smtp):
    sender = SmtpMailSender("smtp.example.local", 587, "portal@example.local", "portal", "secret")
    letter = MailMessage(to="ivanov@example.local", subject="Re: Принтер", text="Ссылка на услугу")
    assert await sender.send(letter) is True
    assert fake_smtp.calls == [
        ("connect", "smtp.example.local", 587, 10.0),
        ("starttls", ssl.CERT_REQUIRED, True),
        ("login", "portal", "secret"),
    ]
    email = fake_smtp.sent[0]
    assert email["To"] == "ivanov@example.local" and email["From"] == "portal@example.local"
    assert email["Subject"] == "Re: Принтер"
    assert "Ссылка на услугу" in email.get_content()
    assert email["Date"] and email["Message-ID"].endswith("@example.local>")


async def test_smtp_error_does_not_raise(fake_smtp):
    fake_smtp.fail = True
    sender = SmtpMailSender("smtp.example.local", 25, "portal@example.local", starttls=False)
    assert await sender.send(MailMessage(to="ivanov@example.local", subject="Тема", text="Текст")) is False


async def test_autoreply_by_mail(client):
    stub = StubMailSender()
    set_mail_sender(stub)
    try:
        letter = {
            "sender": "ivanov@example.local",
            "subject": "Принтер\r\nBcc: all@example.local",
            "text": "Добрый день, не печатает принтер",
        }
        assert (await client.post(AUTOREPLY, json=letter)).status_code == 401
        response = await client.post(AUTOREPLY, json=letter, headers=KEY)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["sent"] is True
        assert body["service_name"] == "Проблема с принтером"
        # перевод строки в теме не превращается в новый заголовок письма
        assert body["subject"] == "Re: Принтер Bcc: all@example.local"
        assert body["url"] in body["text"] and body["assistant_url"] in body["text"]
        assert [(m.to, m.subject) for m in stub.outbox] == [("ivanov@example.local", body["subject"])]

        robot = {**letter, "sender": "MAILER-DAEMON@example.local"}
        response = await client.post(AUTOREPLY, json=robot, headers=KEY)
        assert response.status_code == 200 and response.json()["sent"] is False
        assert len(stub.outbox) == 1

        bad = {**letter, "sender": "ivanov"}
        assert (await client.post(AUTOREPLY, json=bad, headers=KEY)).status_code == 422
    finally:
        set_mail_sender(None)
