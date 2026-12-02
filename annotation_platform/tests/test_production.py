"""Production HTTPS handling behind Heroku's single TLS-terminating router."""
import pytest
from sqlalchemy.engine import make_url

from lift_annotations import create_app


@pytest.fixture
def production_app(monkeypatch):
    monkeypatch.setenv("ANNOTATION_ENV", "production")
    monkeypatch.setenv(
        "DATABASE_URL", "postgres://unused:unused@localhost/deonticbench_annotations_test"
    )
    app = create_app({"SECRET_KEY": "production-test-key", "TESTING": True})
    yield app
    app.extensions["annotation_engine"].dispose()


def test_production_redirects_http_without_serving_login(production_app):
    client = production_app.test_client()
    response = client.get("/login?next=review", base_url="http://example.test")
    assert response.status_code == 308
    assert response.location == "https://example.test/login?next=review"
    assert "Set-Cookie" not in response.headers


def test_forwarded_https_renders_login_and_sets_secure_cookie(production_app):
    response = production_app.test_client().get(
        "/login", base_url="http://example.test",
        headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "untrusted.test"},
    )
    assert response.status_code == 200
    assert '<h1 id="login-heading">Sign in</h1>' in response.text
    cookie = response.headers["Set-Cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert response.headers["Cache-Control"] == "no-store"
    assert "untrusted.test" not in response.text
    database = make_url(production_app.config["DATABASE_URL"])
    assert database.drivername == "postgresql+psycopg"
    assert database.query["sslmode"] == "require"


def test_only_last_forwarded_protocol_is_trusted(production_app):
    response = production_app.test_client().get(
        "/login", base_url="http://example.test",
        headers={"X-Forwarded-Proto": "https, http"},
    )
    assert response.status_code == 308


def test_native_development_does_not_trust_forwarded_protocol(client):
    response = client.get("/login", headers={"X-Forwarded-Proto": "https"})
    assert response.status_code == 200
    assert "Secure;" not in response.headers["Set-Cookie"]
