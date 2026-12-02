"""Immutable imports, rollback, access control, and unchanged annotation queues."""
import copy
import io
import json
import re

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lift_annotations.models import Assignment, Base, ReviewItem
from lift_annotations.preparation.actions import get_rule
from lift_annotations.preparation.data import code_data
from lift_annotations.preparation.models import EncodingReference, PreparationDataset, PreparationRule
from lift_annotations.preparation.package import Conflict, PreparationError, import_package, package_hash, validate_package


def upload(client, token, package):
    return client.post("/admin/rules/import", data={
        "csrf_token": token, "package": (io.BytesIO(json.dumps(package).encode()), "package.json"),
    }, content_type="multipart/form-data")


def test_import_is_immutable_idempotent_and_does_not_publish_tasks(app, prepared, source_package):
    with Session(app.extensions["annotation_engine"]) as session:
        rule = get_rule(session, prepared["rule"])
        unit = rule.units[0]
        assert (unit.slot, unit.active, unit.start, unit.end) == (1, True, 0, len(rule.text))
        assert len(rule.units) == 1
        assert code_data(unit, "scasp")["code_text"] == ""
        assert rule.references[0].reference.provenance["snapshot_status"] == "draft"
        assert session.scalar(select(func.count()).select_from(ReviewItem)) == 1
        assert session.scalar(select(func.count()).select_from(Assignment)) == 2
        assert not import_package(session, None, source_package)[1]
        session.commit()
        assert session.scalar(select(func.count()).select_from(PreparationRule)) == 2
        altered = copy.deepcopy(source_package)
        altered["sources"][0]["title"] = "Changed evidence"
        altered["content_hash"] = package_hash(altered)
        with pytest.raises(Conflict):
            import_package(session, None, altered)
        session.rollback()
        altered["dataset_key"] = "test-lift-v2"
        altered["content_hash"] = package_hash(altered)
        assert import_package(session, None, altered)[1]
        session.commit()
        assert session.scalar(select(func.count()).select_from(PreparationDataset)) == 2
        assert session.scalar(select(func.count()).select_from(PreparationRule)) == 4


@pytest.mark.parametrize("change", ["hash", "quote", "reference", "duplicate", "generation"])
def test_invalid_package_is_rejected_before_any_insert(app, source_package, change):
    if change == "hash":
        source_package["rules"][0]["text"] += "changed"
    elif change == "quote":
        source_package["links"][0]["source_spans"][0]["start"] = 8
    elif change == "reference":
        source_package["links"][0]["encoding_id"] = "missing"
    elif change == "duplicate":
        source_package["rules"].append(source_package["rules"][0])
    else:
        source_package["encodings"][0]["english_gloss"] = "Not generated evidence"
    source_package["content_hash"] = package_hash(source_package)
    with Session(app.extensions["annotation_engine"]) as session:
        with pytest.raises(PreparationError):
            import_package(session, None, source_package)
        assert session.scalar(select(func.count()).select_from(PreparationDataset)) == 0
        assert session.scalar(select(func.count()).select_from(EncodingReference)) == 0


def test_admin_upload_pages_escape_source_and_code_and_export_separately(client, login, prepared, source_package):
    token = login("admin")
    assert upload(client, token, source_package).status_code == 302
    for path in ("/admin/rules", "/admin/units", f"/admin/rules/{prepared['rule']}/units"):
        response = client.get(path)
        assert response.status_code == 200
        assert "<script>alert(" not in response.text
        assert "admin.js" in response.text
    editor = client.get(f"/admin/rules/{prepared['rule']}/units").text
    assert "&lt;script&gt;" in editor and "Original code references (read-only)" in editor
    assert 'id="unit-code"' not in editor and "Save all units" in editor
    boot = json.loads(re.search(r'<script id="unit-editor-data" type="application/json">(.*?)</script>',
                                editor, re.S).group(1))
    assert boot["references"][0]["text"] == source_package["encodings"][0]["program_text"]
    data = client.get("/admin/units/export.json").json
    assert data["kind"] == "preparation" and len(data["rules"]) == 2
    assert data["rules"][0]["references"][0]["program_text"] == source_package["encodings"][0]["program_text"]
    assert "password" not in json.dumps(data)
    legacy = client.get("/admin/exports/json").json
    assert legacy["schema_version"] == 1 and len(legacy["items"]) == 1


def test_preparation_access_and_csrf(client, login, prepared, source_package):
    paths = ["/admin/rules", "/admin/units", "/admin/units/export.json",
             f"/admin/rules/{prepared['rule']}/units",
             f"/api/admin/preparation/rules/{prepared['rule']}/units"]
    for path in paths:
        assert client.get(path).status_code == (401 if path.startswith('/api/') else 302)
    token = login()
    before = re.findall(r'href="(/review/[^"]+)"', client.get("/documents").text)
    for path in paths:
        assert client.get(path).status_code == 403
    assert upload(client, token, source_package).status_code == 403
    token = login("admin")
    assert upload(client, "wrong", source_package).status_code == 400
    assert client.put(paths[-1], json={}).status_code == 400
    login()
    assert re.findall(r'href="(/review/[^"]+)"', client.get("/documents").text) == before


def test_migration_metadata_has_no_drift(app):
    with app.extensions["annotation_engine"].connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection, opts={"compare_type": True}), Base.metadata) == []


@pytest.mark.parametrize("data", [None, [], {"schema_version": 1}])
def test_non_package_json_is_rejected(data):
    with pytest.raises(PreparationError):
        validate_package(data)
