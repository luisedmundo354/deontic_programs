"""Application factory for the standalone annotation platform."""
from pathlib import Path
from flask import Flask, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from .config import settings
from .db import init_database

def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(settings(test_config))
    if app.config["PRODUCTION"]:
        # Heroku terminates TLS at one router and sets X-Forwarded-Proto.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1)

        @app.before_request
        def require_https():
            if not request.is_secure:
                return redirect(request.url.replace("http://", "https://", 1), code=308)

    init_database(app)
    CSRFProtect(app)
    from .auth import init_auth
    from .api import api
    from .admin import admin
    from .preparation.config import editor_settings
    from .models import INCLUSION_DECISIONS
    from .rule_labels import source_reference
    from .preparation.views import preparation, preparation_api
    from .manage import register_commands
    from .uscis_pilot import uscis_pilot
    from .work import work
    init_auth(app)
    app.register_blueprint(api)
    app.register_blueprint(work)
    app.register_blueprint(admin)
    app.register_blueprint(preparation)
    app.register_blueprint(preparation_api)
    app.register_blueprint(uscis_pilot)
    app.extensions["admin_editor"] = editor_settings()
    app.jinja_env.globals.update(inclusion_decisions=INCLUSION_DECISIONS, source_reference=source_reference)
    register_commands(app)
    @app.get("/")
    def index():
        if not current_user.is_authenticated:
            return render_template("landing.html")
        endpoint = "admin.overview" if current_user.role == "admin" else "work.documents"
        return redirect(url_for(endpoint))
    @app.get("/health")
    def health():
        try:
            with app.extensions["annotation_engine"].connect() as connection:
                connection.execute(text("SELECT 1"))
            return jsonify(status="ok")
        except SQLAlchemyError:
            return jsonify(status="unavailable"), 503
    @app.errorhandler(CSRFError)
    def csrf_error(error):
        if request.path.startswith("/api/"):
            return jsonify(error="csrf", message="Your session needs refreshing. Save your text before reloading."), 400
        return "Your session needs refreshing. Reload the page and try again.", 400
    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.path.startswith("/api/"):
            return jsonify(error=error.name, message=error.description), error.code
        return error
    @app.after_request
    def private_responses(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        return response
    @app.context_processor
    def assets():
        asset = Path(app.static_folder) / "dist" / "annotation.js"
        return {"asset_version": int(asset.stat().st_mtime) if asset.exists() else 0,
                "admin_editor": app.extensions["admin_editor"]}
    return app
