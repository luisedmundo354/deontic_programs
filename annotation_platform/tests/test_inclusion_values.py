"""Two inclusion choices, with a migration that never reinterprets Skipped."""
import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lift_annotations.manage import migration_config
from lift_annotations.models import AuditEvent, ReviewItem
from lift_annotations.preparation.models import PreparationRule


def test_skipped_requests_are_rejected_without_changes(app, client, login, prepared):
    token = login("admin")
    item = app.config["FIXTURE_IDS"]["item"]
    assert client.post(f"/admin/items/{item}/disposition", data={
        "csrf_token": token, "disposition": "skipped", "reason": "Set aside",
    }).status_code == 400
    path = f"/api/admin/preparation/rules/{prepared['rule']}/units"
    before = client.get(path).json
    payload = {key: before[key] for key in ("revision", "text_hash", "disposition", "disposition_reason")}
    payload["units"] = [{key: row[key] for key in ("slot", "active", "start", "end")} for row in before["units"]]
    payload.update(disposition="skipped", disposition_reason="Set aside")
    assert client.put(path, json=payload, headers={"X-CSRFToken": token}).status_code == 400
    assert client.get(path).json == before
    for url in ("/admin/items", "/admin/rules", f"/admin/rules/{prepared['rule']}/units"):
        assert 'value="skipped"' not in client.get(url).text
    for url in ("/admin/items?disposition=skipped", "/admin/rules?disposition=skipped"):
        assert client.get(url).status_code == 400


@pytest.mark.parametrize("model", [ReviewItem, PreparationRule])
def test_database_rejects_skipped(app, prepared, model):
    with Session(app.extensions["annotation_engine"]) as session:
        row = session.scalar(select(model))
        row.disposition, row.disposition_reason = "skipped", "Set aside"
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


@pytest.mark.parametrize("table", ["review_items", "preparation_rules"])
def test_migration_refuses_skipped_without_partial_changes(app, prepared, table):
    engine = app.extensions["annotation_engine"]
    with app.app_context():
        config = migration_config()
        command.downgrade(config, "0003")
        try:
            with engine.begin() as connection:
                connection.execute(text(f"UPDATE {table} SET disposition='skipped', disposition_reason='Awaiting a decision'"))
            with pytest.raises(RuntimeError, match="skipped record"):
                command.upgrade(config, "head")
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0003"
                assert connection.scalar(text(f"SELECT count(*) FROM {table} WHERE disposition='skipped'")) > 0
        finally:
            with engine.begin() as connection:
                connection.execute(text(f"UPDATE {table} SET disposition='included' WHERE disposition='skipped'"))
            command.upgrade(config, "head")


def test_historical_skipped_decisions_remain_in_exports(app, client, login):
    with Session(app.extensions["annotation_engine"]) as session:
        session.add(AuditEvent(action="item_disposition", payload={"before": {"disposition": "skipped"},
                                                                 "after": {"disposition": "included"}}))
        session.commit()
    login("admin")
    assert client.get("/admin/exports/json").json["audit_events"][0]["payload"]["before"]["disposition"] == "skipped"
