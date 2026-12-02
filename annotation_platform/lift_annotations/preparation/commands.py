"""Explicit, reviewed preparation curation; dry-run is the default."""
import json

import click
from flask.cli import with_appcontext
from sqlalchemy import text

from ..db import get_session
from .combinations import combine_rules
from .package import PreparationError


@click.command("combine-rules")
@click.argument("manifest_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--apply", is_flag=True, help="Apply the reviewed manifest in one transaction.")
@with_appcontext
def combine_rules_command(manifest_path, apply):
    session = get_session()
    try:
        with open(manifest_path, encoding="utf-8") as stream:
            manifest = json.load(stream)
        if not apply:
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        result = combine_rules(session, None, manifest, apply=apply)
        if apply:
            session.commit()
        else:
            session.rollback()
    except (PreparationError, OSError, ValueError) as error:
        session.rollback()
        raise click.ClickException(str(error)) from error
    click.echo(json.dumps(result, ensure_ascii=False))


@click.command("import-unit-code")
@click.argument("package_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--apply", is_flag=True, help="Import unchanged empty unit/language drafts in one transaction.")
@with_appcontext
def import_unit_code_command(package_path, apply):
    from .generation_imports import import_unit_code_package

    session = get_session()
    try:
        with open(package_path, encoding="utf-8") as stream:
            package = json.load(stream)
        if not apply:
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        result = import_unit_code_package(session, None, package, apply=apply)
        if apply:
            session.commit()
        else:
            session.rollback()
    except (PreparationError, OSError, ValueError, KeyError, TypeError) as error:
        session.rollback()
        raise click.ClickException("Generated-code import failed; check the package and preview.") from error
    click.echo(json.dumps(result, ensure_ascii=False))
