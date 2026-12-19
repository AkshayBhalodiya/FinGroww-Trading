from backend.services import auth_service as a


def test_dev_secrets_hidden_in_production(monkeypatch):
    monkeypatch.setattr(a.settings, "SMTP_HOST", "", raising=False)
    monkeypatch.setattr(a._config, "_IS_PRODUCTION", True)
    assert a._expose_dev_secrets() is False


def test_dev_secrets_hidden_when_smtp_configured(monkeypatch):
    monkeypatch.setattr(a.settings, "SMTP_HOST", "smtp.example.com", raising=False)
    monkeypatch.setattr(a._config, "_IS_PRODUCTION", False)
    assert a._expose_dev_secrets() is False


def test_dev_secrets_only_local_without_smtp(monkeypatch):
    monkeypatch.setattr(a.settings, "SMTP_HOST", "", raising=False)
    monkeypatch.setattr(a._config, "_IS_PRODUCTION", False)
    assert a._expose_dev_secrets() is True
