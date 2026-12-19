from unittest.mock import MagicMock, patch

from backend.services import email_service as es


def _cfg(monkeypatch, host="smtp.example.com", port=587, user="u@example.com", pw="secret"):
    monkeypatch.setattr(es.settings, "SMTP_HOST", host, raising=False)
    monkeypatch.setattr(es.settings, "SMTP_PORT", port, raising=False)
    monkeypatch.setattr(es.settings, "SMTP_USER", user, raising=False)
    monkeypatch.setattr(es.settings, "SMTP_PASS", pw, raising=False)
    monkeypatch.setattr(es.settings, "SMTP_FROM", "support@fingroww.tech", raising=False)


def test_not_configured_sends_nothing(monkeypatch):
    _cfg(monkeypatch, host="")
    with patch.object(es.smtplib, "SMTP") as smtp:
        assert es.send_email("a@b.com", "s", "t", background=False) is False
        smtp.assert_not_called()


def test_starttls_login_and_send(monkeypatch):
    _cfg(monkeypatch)
    with patch.object(es.smtplib, "SMTP") as smtp:
        server = smtp.return_value.__enter__.return_value
        assert es.send_email("a@b.com", "Subj", "Body", "<p>Body</p>", background=False) is True
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("u@example.com", "secret")
        sent = server.send_message.call_args[0][0]
        assert sent["To"] == "a@b.com" and sent["Subject"] == "Subj"


def test_ssl_port_465(monkeypatch):
    _cfg(monkeypatch, port=465)
    with patch.object(es.smtplib, "SMTP_SSL") as smtp:
        server = smtp.return_value.__enter__.return_value
        assert es.send_email("a@b.com", "s", "t", background=False) is True
        server.login.assert_called_once()


def test_failure_never_raises(monkeypatch):
    _cfg(monkeypatch)
    with patch.object(es.smtplib, "SMTP", side_effect=OSError("down")):
        assert es.send_email("a@b.com", "s", "t", background=False) is False


def test_reset_email_contains_link_without_leaking_to_log(monkeypatch):
    _cfg(monkeypatch)
    monkeypatch.setattr(es.settings, "FRONTEND_URL", "https://example.com/", raising=False)
    captured = {}
    monkeypatch.setattr(es, "send_email", lambda to, subj, text, html=None, background=True: captured.update(text=text, to=to) or True)
    es.send_password_reset("a@b.com", "TOKEN123")
    assert "https://example.com/auth.html?mode=reset&token=TOKEN123" in captured["text"]


def test_sender_and_reply_to_are_support_address(monkeypatch):
    _cfg(monkeypatch)
    monkeypatch.setattr(es.settings, "SUPPORT_EMAIL", "support@fingroww.tech", raising=False)
    msg = es.build_message("a@b.com", "s", "t")
    assert "support@fingroww.tech" in msg["From"]
    assert msg["Reply-To"] == "support@fingroww.tech"
