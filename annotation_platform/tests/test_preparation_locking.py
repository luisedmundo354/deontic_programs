"""Competing all-unit saves serialize and reject the stale definition."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from lift_annotations.preparation.actions import get_rule, save_units
from lift_annotations.preparation.data import rule_data
from lift_annotations.preparation.package import Conflict


def test_unit_saves_share_one_rule_lock_and_keep_the_first_result(app, prepared):
    engine = app.extensions["annotation_engine"]
    with Session(engine) as first, Session(engine) as second:
        data = rule_data(get_rule(first, prepared["rule"]))
        data.pop("id")
        for row in data["units"]:
            for key in ("id", "revision"):
                row.pop(key)
        data["units"][0].update(active=False, start=None, end=None)
        save_units(first, None, prepared["rule"], data)
        second.execute(text("SET LOCAL lock_timeout='100ms'"))
        with pytest.raises(OperationalError):
            save_units(second, None, prepared["rule"], data)
        second.rollback()
        first.commit()
        with pytest.raises(Conflict):
            save_units(second, None, prepared["rule"], data)
        second.rollback()
        assert not get_rule(second, prepared["rule"]).units[0].active
