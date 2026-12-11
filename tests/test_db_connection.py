"""Offline tests for PostgreSQL configuration, caching, and transactions."""

import subprocess
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, call

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from db import connection


VALID_URL = "postgresql+psycopg://test_user:test_secret@localhost:5432/testdb"
SRC = Path(__file__).resolve().parents[1] / "src"


@pytest.fixture(autouse=True)
def isolated_configuration(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DB_ECHO", raising=False)
    connection.dispose_engine()
    yield
    connection.dispose_engine()


@pytest.fixture
def psycopg_stub(monkeypatch):
    """Let SQLAlchemy create a real engine without loading the native driver."""
    driver = ModuleType("psycopg")
    driver.__version__ = "3.3.10"
    driver.paramstyle = "pyformat"
    driver.adapters = Mock()
    driver.connect = Mock(side_effect=AssertionError("Unexpected PostgreSQL connection"))
    adapt = ModuleType("psycopg.adapt")
    adapt.AdaptersMap = Mock()
    monkeypatch.setitem(sys.modules, "psycopg", driver)
    monkeypatch.setitem(sys.modules, "psycopg.adapt", adapt)
    yield driver
    driver.connect.assert_not_called()


def test_import_does_not_create_engine_or_connect():
    code = """
import sys
from unittest.mock import Mock, patch

sys.path.insert(0, sys.argv[1])
driver = Mock()
with patch.dict(sys.modules, {"psycopg": driver}):
    with patch("sqlalchemy.create_engine") as create:
        import db.connection
    create.assert_not_called()
    driver.connect.assert_not_called()
"""
    subprocess.run([sys.executable, "-B", "-c", code, str(SRC)], check=True)


@pytest.mark.parametrize("accessor", [connection.get_engine, connection.get_session_factory])
def test_missing_database_url(accessor):
    with pytest.raises(connection.DatabaseConfigurationError, match="DATABASE_URL is required"):
        accessor()


@pytest.mark.parametrize(
    "url",
    [
        " ",
        "not-a-url",
        "sqlite:///local.db",
        "postgresql://localhost/testdb",
        "postgresql+psycopg2://localhost/testdb",
        "postgresql+psycopg://localhost:invalid/testdb",
    ],
)
def test_invalid_url_rejected(monkeypatch, url):
    monkeypatch.setenv("DATABASE_URL", url)
    with pytest.raises(connection.DatabaseConfigurationError, match="DATABASE_URL"):
        connection.get_engine()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False), ("false", False), ("0", False), ("no", False),
        ("true", True), ("1", True), ("yes", True), (" TRUE ", True),
    ],
)
def test_engine_accepts_psycopg_url_and_echo_settings(monkeypatch, psycopg_stub, value, expected):
    monkeypatch.setenv("DATABASE_URL", VALID_URL)
    if value is not None:
        monkeypatch.setenv("DB_ECHO", value)

    engine = connection.get_engine()
    assert engine.url.drivername == "postgresql+psycopg"
    assert engine.url.username == "test_user"
    assert engine.url.host == "localhost"
    assert engine.url.port == 5432
    assert engine.url.database == "testdb"
    assert engine.echo is expected
    assert engine.pool._pre_ping is True


@pytest.mark.parametrize("value", ["", "maybe", "2", "on", "off"])
def test_invalid_echo_rejected(monkeypatch, value):
    monkeypatch.setenv("DATABASE_URL", VALID_URL)
    monkeypatch.setenv("DB_ECHO", value)
    with pytest.raises(connection.DatabaseConfigurationError, match="DB_ECHO"):
        connection.get_engine()


def test_concurrent_access_reuses_engine_and_factory(monkeypatch, psycopg_stub):
    monkeypatch.setenv("DATABASE_URL", VALID_URL)

    def get_resources():
        return connection.get_engine(), connection.get_session_factory()

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(get_resources) for _ in range(8)]
        resources = [future.result() for future in futures]

    engine, factory = resources[0]
    assert isinstance(factory, sessionmaker)
    assert factory.kw["bind"] is engine
    assert all(pair == (engine, factory) for pair in resources)


def test_dispose_resets_engine_and_factory(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", VALID_URL)
    first_engine = Mock(spec=Engine)
    second_engine = Mock(spec=Engine)
    create = Mock(side_effect=[first_engine, second_engine])
    monkeypatch.setattr(connection, "create_engine", create)

    first_factory = connection.get_session_factory()
    assert connection.get_engine() is first_engine
    assert connection.get_session_factory() is first_factory
    connection.dispose_engine()
    connection.dispose_engine()
    first_engine.dispose.assert_called_once_with()

    second_factory = connection.get_session_factory()
    assert second_factory is not first_factory
    assert second_factory.kw["bind"] is second_engine
    assert connection.get_engine() is second_engine
    assert create.call_count == 2


@pytest.fixture
def session(monkeypatch):
    session = Mock(spec=Session)
    factory = Mock(return_value=session)
    monkeypatch.setattr(connection, "get_session_factory", Mock(return_value=factory))
    return session


def test_success_commits_and_closes(session):
    with connection.session_scope() as opened:
        assert opened is session
        assert not session.mock_calls
    assert session.mock_calls == [call.commit(), call.close()]


def test_exception_rolls_back_and_closes(session):
    error = RuntimeError("transaction failed")
    with pytest.raises(RuntimeError) as caught:
        with connection.session_scope():
            raise error
    assert caught.value is error
    assert session.mock_calls == [call.rollback(), call.close()]


def test_commit_failure_rolls_back_and_closes(session):
    session.commit.side_effect = RuntimeError("commit failed")
    with pytest.raises(RuntimeError, match="commit failed"):
        with connection.session_scope():
            pass
    assert session.mock_calls == [call.commit(), call.rollback(), call.close()]


@pytest.mark.parametrize("invalid_setting", ["url", "echo", "engine_options", "driver"])
def test_configuration_errors_do_not_expose_credentials(monkeypatch, caplog, invalid_setting):
    url = VALID_URL
    if invalid_setting == "url":
        url = url.replace("5432", "invalid-port")
    monkeypatch.setenv("DATABASE_URL", url)

    if invalid_setting == "echo":
        monkeypatch.setenv("DB_ECHO", url)
    if invalid_setting in {"engine_options", "driver"}:
        error_type = ValueError if invalid_setting == "engine_options" else ImportError
        monkeypatch.setattr(connection, "create_engine", Mock(side_effect=error_type(url)))

    with pytest.raises(connection.DatabaseConfigurationError) as caught:
        connection.get_engine()

    rendered = "".join(traceback.format_exception(caught.value)) + caplog.text
    assert url not in rendered
    assert "test_secret" not in rendered
    assert "test_user" not in rendered
