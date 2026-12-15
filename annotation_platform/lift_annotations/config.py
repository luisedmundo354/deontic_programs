"""Configuration isolated from the research catalogue."""
import os
from pathlib import Path
from dotenv import dotenv_values
from sqlalchemy.engine import make_url

APP_ROOT = Path(__file__).resolve().parent.parent
LOCAL_DATABASES = {"deonticbench_annotations", "deonticbench_annotations_test"}

def settings(overrides=None):
    overrides = overrides or {}
    local = dotenv_values(APP_ROOT / ".env")
    mode = os.environ.get("ANNOTATION_ENV", local.get("ANNOTATION_ENV", "development"))
    if mode not in {"development", "production"}:
        raise RuntimeError("ANNOTATION_ENV must be development or production.")
    production = mode == "production"
    secret = os.environ.get("ANNOTATION_SECRET_KEY")
    if not production:
        secret = secret or local.get("ANNOTATION_SECRET_KEY")
    database = (os.environ.get("DATABASE_URL") if production else
                os.environ.get("ANNOTATION_DATABASE_URL", local.get("ANNOTATION_DATABASE_URL")))
    result = {
        "SECRET_KEY": secret, "DATABASE_URL": database, "PRODUCTION": production,
        "SESSION_COOKIE_HTTPONLY": True, "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": production, "WTF_CSRF_TIME_LIMIT": 28800,
        "MAX_CONTENT_LENGTH": 524288, "TESTING": False,
        "EVIDENCE_MODEL_DIRECTORY": os.environ.get("ANNOTATION_EVIDENCE_MODEL_DIRECTORY"),
    }
    result.update(overrides)
    if not result["SECRET_KEY"] or not result["DATABASE_URL"]:
        raise RuntimeError("Configure the annotation app first: python -m lift_annotations configure-local")
    url = make_url(result["DATABASE_URL"])
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg":
        raise RuntimeError("The annotation app requires PostgreSQL with psycopg.")
    if not production and url.database not in LOCAL_DATABASES:
        raise RuntimeError("Refusing a development database outside the annotation project.")
    if result["TESTING"] and url.database != "deonticbench_annotations_test":
        raise RuntimeError("Tests require the dedicated annotation test database.")
    if production:
        url = url.update_query_dict({"sslmode": "require"})
    result["DATABASE_URL"] = url.render_as_string(hide_password=False)
    return result
