"""Mailers: the factory, the log mailer and the SMTP transport."""

import logging
import smtplib

import pytest

from app.config import Settings
from app.services import mail


def make_settings(**kw) -> Settings:
    return Settings(_env_file=None, debug=True, **kw)


def test_no_smtp_host_logs_the_whole_message(caplog):
    mailer = mail.make_mailer(make_settings())
    assert isinstance(mailer, mail.LogMailer)
    with caplog.at_level(logging.WARNING, logger="app.mail"):
        mailer.send("a@uni-heidelberg.de", "Subject line", "Body with http://x/auth/confirm?token=abc")
    assert caplog.records[0].levelno == logging.WARNING
    text = caplog.text
    assert "a@uni-heidelberg.de" in text and "Subject line" in text and "token=abc" in text


def test_smtp_host_makes_smtp_mailer():
    settings = make_settings(smtp_host="mail.example.org", smtp_port=2525, smtp_security="SSL")
    mailer = mail.make_mailer(settings)
    assert isinstance(mailer, mail.SmtpMailer)
    assert (mailer.host, mailer.port, mailer.security) == ("mail.example.org", 2525, "ssl")


def test_unknown_security_is_refused():
    with pytest.raises(ValueError, match="SMTP_SECURITY"):
        mail.SmtpMailer("h", 25, "tls13", "", "", "x@y.z")


class FakeSmtp:
    """Stands in for `smtplib.SMTP`; records what is done to it."""

    instances: list["FakeSmtp"] = []

    def __init__(self, host, port, timeout=None, context=None):
        self.args = (host, port, timeout)
        self.calls: list[str] = []
        self.message = None
        FakeSmtp.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(f"login:{user}")

    def send_message(self, message):
        self.calls.append("send")
        self.message = message


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSmtp.instances = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSmtp)
    return FakeSmtp


@pytest.mark.parametrize(
    ("security", "calls"),
    [
        ("starttls", ["starttls", "login:u", "send"]),
        ("ssl", ["login:u", "send"]),
        ("none", ["login:u", "send"]),
    ],
)
def test_smtp_transport_modes(fake_smtp, security, calls):
    mailer = mail.SmtpMailer("h", 587, security, "u", "pw", "Spin <noreply@x.org>")
    mailer.send("a@uni-heidelberg.de", "Hi", "Body")
    server = fake_smtp.instances[0]
    assert server.args == ("h", 587, 15)
    assert server.calls == calls
    assert server.message["To"] == "a@uni-heidelberg.de"
    assert server.message["From"] == "Spin <noreply@x.org>"
    assert server.message["Subject"] == "Hi"


def test_no_login_without_user(fake_smtp):
    mail.SmtpMailer("h", 25, "none", "", "", "x@y.z").send("a@b.c", "s", "b")
    assert fake_smtp.instances[0].calls == ["send"]


def test_send_safely_swallows_and_logs(caplog):
    class Broken:
        def send(self, to, subject, body):
            raise OSError("connection refused")

    with caplog.at_level(logging.ERROR, logger="app.mail"):
        mail.send_safely(Broken(), "a@b.c", "s", "b")
    assert "Sending mail to a@b.c failed" in caplog.text
