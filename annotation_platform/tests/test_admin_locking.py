"""Administrative exclusions and assignments serialize against review saves."""
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from lift_annotations.admin_actions import assign_items, set_disposition
from lift_annotations.models import Assignment, ReviewItem, User
from lift_annotations.reviews import assignment_for


def test_exclusion_waits_for_review_save_lock(app, assignment_id):
    engine = app.extensions["annotation_engine"]
    ids = app.config["FIXTURE_IDS"]
    with Session(engine) as saving, Session(engine) as admin:
        row = assignment_for(saving, assignment_id, ids["users"]["reviewer"], lock=True)
        actor = admin.get(User, ids["users"]["admin"])
        admin.execute(text("SET LOCAL lock_timeout = '100ms'"))
        with pytest.raises(OperationalError):
            set_disposition(admin, actor, row.item_id, "excluded", "Scope changed")
        admin.rollback()
        saving.rollback()
        set_disposition(admin, admin.get(User, ids["users"]["admin"]),
                        ids["item"], "excluded", "Scope changed")
        admin.commit()
    with Session(engine) as session:
        assert session.get(ReviewItem, ids["item"]).disposition == "excluded"


def test_assignment_batch_locks_items_before_creating(app, assignment_id):
    engine = app.extensions["annotation_engine"]
    ids = app.config["FIXTURE_IDS"]
    with Session(engine) as first, Session(engine) as second:
        actor = first.get(User, ids["users"]["admin"])
        assert assign_items(first, actor, [ids["item"]], "", [actor.id], 3) == 1
        second.execute(text("SET LOCAL lock_timeout = '100ms'"))
        with pytest.raises(OperationalError):
            assign_items(second, second.get(User, actor.id), [ids["item"]], "", [actor.id], 3)
        second.rollback()
        first.commit()
        assert assign_items(second, second.get(User, actor.id), [ids["item"]], "", [actor.id], 3) == 0
        second.commit()
    with Session(engine) as session:
        rows = list(session.scalars(select(Assignment)))
        assert len(rows) == 3


def test_account_changes_and_batches_share_one_account_lock_order(app):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from time import monotonic
    from sqlalchemy import event
    from lift_annotations.admin_actions import update_account

    engine = app.extensions["annotation_engine"]
    ids = app.config["FIXTURE_IDS"]
    target_id = "00000000-0000-4000-8000-000000000001"
    with Session(engine) as session:
        session.add(User(id=target_id, username="aaa_concurrent", role="annotator",
                         password_hash="unused-test-account"))
        session.commit()

    role_locked = Event()
    continue_role = Event()

    def role_change():
        with engine.connect() as connection, Session(bind=connection) as session:
            def after_query(conn, cursor, statement, parameters, context, many):
                if "FROM users" in statement and "FOR UPDATE" in statement:
                    role_locked.set()
                    assert continue_role.wait(5), "Batch did not reach the expected lock."

            event.listen(connection, "after_cursor_execute", after_query)
            actor = session.get(User, ids["users"]["admin"])
            update_account(session, actor, target_id, "admin", True)
            session.commit()

    def batch_assignment():
        with Session(engine) as session:
            session.execute(text("SET LOCAL application_name = 'step5_lock_order_test'"))
            actor = session.get(User, ids["users"]["admin"])
            count = assign_items(session, actor, [ids["item"]], "", [target_id, actor.id], 3)
            session.commit()
            return count

    with ThreadPoolExecutor(max_workers=2) as executor:
        role_future = executor.submit(role_change)
        try:
            assert role_locked.wait(5)
            batch_future = executor.submit(batch_assignment)
            waiting = False
            deadline = monotonic() + 4
            # Use fresh transactions so pg_stat_activity is not cached.
            while monotonic() < deadline:
                with engine.connect() as connection:
                    waiting = connection.scalar(text(
                        "SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
                        "WHERE application_name='step5_lock_order_test' AND wait_event_type='Lock')"
                    ))
                if waiting:
                    break
                continue_role.wait(0.02)
            assert waiting, "The batch never waited on the account lock."
        finally:
            continue_role.set()
        role_future.result(timeout=5)
        assert batch_future.result(timeout=5) == 1

    with Session(engine) as session:
        assert session.get(User, target_id).role == "admin"
        assert len(list(session.scalars(select(Assignment)))) == 3
