"""One request-scoped SQLAlchemy session; no catalogue imports."""
from flask import current_app, g
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

def init_database(app):
    engine = create_engine(app.config["DATABASE_URL"], pool_pre_ping=True,
                           pool_size=5, max_overflow=5)
    app.extensions["annotation_engine"] = engine
    @app.teardown_appcontext
    def close_session(error=None):
        session = g.pop("annotation_session", None)
        if session:
            session.rollback()
            session.close()

def get_session():
    if "annotation_session" not in g:
        g.annotation_session = Session(current_app.extensions["annotation_engine"],
                                       expire_on_commit=False)
    return g.annotation_session
