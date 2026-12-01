"""P-a: backend selection config — sqlite default unchanged, postgresql
accepted with a psycopg driver URI, garbage rejected loudly."""
import importlib
import os
import pytest


@pytest.fixture(autouse=True)
def _restore_config_module():
    """importlib.reload mutates the process-global config module — reload
    again at teardown so later tests see the real environment. Autouse
    fixtures tear down after monkeypatch reverts the env, so this picks
    up the unmodified process env."""
    original = os.environ.get("TO_DATABASE_URI")
    yield
    # deterministic regardless of fixture teardown ordering: restore the
    # pre-test env value first, then reload so the module reflects reality
    if original is None:
        os.environ.pop("TO_DATABASE_URI", None)
    else:
        os.environ["TO_DATABASE_URI"] = original
    import testorchestrator.config as cfg
    importlib.reload(cfg)


def _reload_config(monkeypatch, uri=None):
    if uri is None:
        monkeypatch.delenv("TO_DATABASE_URI", raising=False)
    else:
        monkeypatch.setenv("TO_DATABASE_URI", uri)
    import testorchestrator.config as cfg
    importlib.reload(cfg)
    return cfg


def test_default_is_sqlite(monkeypatch):
    cfg = _reload_config(monkeypatch)
    assert cfg.Config.SQLALCHEMY_DATABASE_URI.startswith("sqlite:///")


def test_postgresql_uri_accepted(monkeypatch):
    cfg = _reload_config(monkeypatch, "postgresql+psycopg://u:p@dbhost:5432/to")
    assert "postgresql" in cfg.Config.SQLALCHEMY_DATABASE_URI


def test_backend_name_helper(monkeypatch):
    cfg = _reload_config(monkeypatch, "postgresql+psycopg://u:p@dbhost/to")
    assert cfg.backend_name() == "postgresql"
    cfg2 = _reload_config(monkeypatch)
    assert cfg2.backend_name() == "sqlite"


def test_unknown_scheme_rejected(monkeypatch):
    with pytest.raises(ValueError, match="backend"):
        _reload_config(monkeypatch, "oracle://u:p@dbhost/to")


def test_bare_postgresql_without_driver_rejected(monkeypatch):
    # driver must be explicit — silent fallback surprises operators
    with pytest.raises(ValueError, match="psycopg"):
        _reload_config(monkeypatch, "postgresql://u:p@dbhost/to")
