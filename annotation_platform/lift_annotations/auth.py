"""Session authentication; authorization is enforced on every assignment."""
from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from sqlalchemy import select
from werkzeug.security import check_password_hash, generate_password_hash
from .db import get_session
from .models import User

auth = Blueprint("auth", __name__)
DUMMY_HASH = generate_password_hash("not-an-account-password")

def init_auth(app):
    manager = LoginManager()
    manager.login_view = "auth.login"
    manager.init_app(app)
    @manager.user_loader
    def load_user(identifier):
        user = get_session().get(User, identifier)
        return user if user and user.active else None
    @manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith("/api/"):
            return jsonify(error="unauthorized", message="Please sign in again before saving."), 401
        return redirect(url_for("auth.login"))
    app.register_blueprint(auth)

@auth.get("/workspace")
@login_required
def workspace():
    endpoint = "admin.overview" if current_user.role == "admin" else "work.documents"
    return redirect(url_for(endpoint))

@auth.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("auth.workspace"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        user = get_session().scalar(select(User).where(User.username == username))
        correct = check_password_hash(user.password_hash if user else DUMMY_HASH,
                                      request.form.get("password", ""))
        if user and user.active and correct:
            session.clear()
            login_user(user)
            return redirect(url_for("auth.workspace"))
        error = "The username or password wasn't recognized."
    return render_template("login.html", error=error)

@auth.post("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("auth.login"))
