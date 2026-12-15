import stat
import pytest
from lift_annotations import create_app
from lift_annotations.config import settings
from lift_annotations.local_setup import configure_local
TEST_URL = "postgresql+psycopg://test:test@127.0.0.1:5434/deonticbench_annotations_test"

def test_local_configuration_private_and_preserved(tmp_path):
    assert configure_local(tmp_path)
    path = tmp_path / ".env"
    original = path.read_bytes()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not configure_local(tmp_path)
    assert path.read_bytes() == original

def test_conflicting_symlink_refused(tmp_path):
    (tmp_path / ".env").symlink_to(tmp_path / "missing")
    with pytest.raises(RuntimeError):
        configure_local(tmp_path)

def test_catalogue_database_refused(monkeypatch):
    monkeypatch.setenv("ANNOTATION_ENV", "development")
    monkeypatch.setenv("DATABASE_URL", "postgresql://other/research")
    with pytest.raises(RuntimeError, match="outside"):
        settings({"SECRET_KEY": "test", "DATABASE_URL": "postgresql://test/research"})

def test_tests_cannot_use_development_database():
    with pytest.raises(RuntimeError, match="dedicated"):
        settings({"SECRET_KEY": "test", "DATABASE_URL": TEST_URL.replace("_test", ""), "TESTING": True})

def test_factory_and_csrf_available():
    app = create_app({"SECRET_KEY": "test", "DATABASE_URL": TEST_URL, "TESTING": True})
    assert app.test_client().get("/").status_code == 200
    app.extensions["annotation_engine"].dispose()
