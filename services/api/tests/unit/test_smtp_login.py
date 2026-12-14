"""SMTP: STARTTLS and login for a real mail service (Amazon SES); plain for Mailpit."""

from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from pydantic import SecretStr

from app.modules.notifications import service


class FakeSMTP:
    instances: ClassVar[list["FakeSMTP"]] = []

    def __init__(self, host: str, port: int, timeout: int) -> None:
        self.calls: list[tuple[str, Any]] = [("connect", (host, port))]
        FakeSMTP.instances.append(self)

    def __enter__(self) -> "FakeSMTP":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def starttls(self, context: Any) -> None:
        self.calls.append(("starttls", None))

    def login(self, user: str, password: str) -> None:
        self.calls.append(("login", (user, password)))

    def send_message(self, msg: Any) -> None:
        self.calls.append(("send", msg["To"]))


def settings(**kw: Any) -> SimpleNamespace:
    base = {"smtp_host": "email-smtp.us-east-1.amazonaws.com", "smtp_port": 587, "mail_from": "Flyzenia <b@x.com>",
            "smtp_starttls": False, "smtp_username": None, "smtp_password": None}
    return SimpleNamespace(**(base | kw))


@pytest.mark.parametrize(("kw", "expected"), [
    ({}, ["connect", "send"]),
    ({"smtp_starttls": True, "smtp_username": "AKIAEXAMPLE", "smtp_password": SecretStr("pw")},
     ["connect", "starttls", "login", "send"]),
])
def test_smtp_login_and_starttls(monkeypatch: pytest.MonkeyPatch, kw: dict[str, Any], expected: list[str]) -> None:
    FakeSMTP.instances.clear()
    monkeypatch.setattr(service.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(service, "runtime", lambda: SimpleNamespace(settings=settings(**kw)))
    service._send_smtp("ada@example.com", "Hi", "Body")
    calls = FakeSMTP.instances[0].calls
    assert [c[0] for c in calls] == expected
    if "login" in expected:
        assert ("login", ("AKIAEXAMPLE", "pw")) in calls
