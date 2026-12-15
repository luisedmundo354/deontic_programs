"""Explicit application commands; no automatic database resets or account seeding."""
import hashlib
import json
import uuid
from pathlib import Path
import click
from alembic import command
from alembic.config import Config
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy import select
from .admin_actions import AdminError, create_account
from .config import APP_ROOT
from .db import get_session
from .models import Assignment, Document, ReviewItem, User

def migration_config():
    config = Config(str(APP_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(APP_ROOT / "migrations"))
    config.attributes["engine"] = current_app.extensions["annotation_engine"]
    return config

@click.command("db-upgrade")
@with_appcontext
def db_upgrade():
    command.upgrade(migration_config(), "head")
    click.echo("Annotation database is up to date.")

@click.command("create-user")
@click.option("--username", required=True)
@click.option("--role", type=click.Choice(["admin", "annotator"]), default="annotator")
@click.password_option(confirmation_prompt=True)
@with_appcontext
def create_user(username, role, password):
    try:
        create_account(get_session(), username, password, role)
        get_session().commit()
    except AdminError as error:
        raise click.ClickException(str(error)) from error
    click.echo("Account created.")

def demo_identifier(value):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "deonticbench-demo:" + value))

@click.command("seed-demo")
@click.option("--annotator", help="Assign demo items to this existing account.")
@with_appcontext
def seed_demo(annotator):
    session = get_session()
    user = None
    if annotator:
        user = session.scalar(select(User).where(User.username == annotator, User.active.is_(True)))
        if not user:
            raise click.ClickException("Create that active account first.")
    fixtures = json.loads((Path(__file__).parent / "fixtures" / "demo.json").read_text())
    for position, document in enumerate(fixtures):
        document_id = demo_identifier(document["key"])
        if not session.get(Document, document_id):
            session.add(Document(id=document_id, title=document["title"], position=position,
                                 source_label="Prepared demo · not research annotations"))
        session.flush()
        for order, item in enumerate(document["items"]):
            item_id = demo_identifier(document["key"] + ":" + str(order))
            if not session.get(ReviewItem, item_id):
                digest = hashlib.sha256(json.dumps(item, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                session.add(ReviewItem(id=item_id, document_id=document_id, position=order,
                                      content_hash=digest, **item))
                session.flush()
            if user and not session.scalar(select(Assignment.id).where(
                    Assignment.user_id == user.id, Assignment.item_id == item_id)):
                session.add(Assignment(user_id=user.id, item_id=item_id))
    session.commit()
    click.echo("Demo items ready." + (" Assignments ready." if user else " No accounts or assignments created."))

def register_commands(app):
    from .case_import import import_verified_cases_command
    from .fact_verbalization_pilot import apply_fact_verbalization_pilot_command
    from .preparation.commands import combine_rules_command, import_unit_code_command
    from .uscis_fact_review_import import import_uscis_fact_review_command
    for item in (db_upgrade, create_user, seed_demo, combine_rules_command, import_unit_code_command,
                 import_verified_cases_command, apply_fact_verbalization_pilot_command,
                 import_uscis_fact_review_command):
        app.cli.add_command(item)
