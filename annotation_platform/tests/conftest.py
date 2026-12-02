"""All destructive test setup is restricted to the annotation test database."""
import re
import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from werkzeug.security import generate_password_hash
from lift_annotations import create_app
from lift_annotations.config import settings
from lift_annotations.manage import migration_config
from lift_annotations.models import Assignment, Document, ReviewItem, User

PASSWORD = "Only-for-tests-12345"

@pytest.fixture(scope="session")
def database_url():
    url = make_url(settings()["DATABASE_URL"]).set(database="deonticbench_annotations_test")
    assert url.database == "deonticbench_annotations_test" and url.port == 5434
    assert url.host in {"127.0.0.1", "localhost"}
    return url.render_as_string(hide_password=False)

@pytest.fixture
def app(database_url):
    app = create_app({"SECRET_KEY": "isolated-test-session", "DATABASE_URL": database_url, "TESTING": True})
    engine = app.extensions["annotation_engine"]
    with app.app_context():
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT current_database()")) == "deonticbench_annotations_test"
        command.upgrade(migration_config(), "head")
        with engine.begin() as connection:
            connection.execute(text(
                "TRUNCATE verified_rule_modules, factual_cases, preparation_datasets, audit_events, span_issues, reviews, "
                "assignments, review_items, documents, users CASCADE"
            ))
        with Session(engine, expire_on_commit=False) as session:
            users = {name: User(username=name, role="admin" if name == "admin" else "annotator",
                                password_hash=generate_password_hash(PASSWORD)) for name in ("reviewer", "other", "admin")}
            session.add_all(users.values())
            document = Document(title="Test document", source_label="Test", position=0)
            session.add(document)
            session.flush()
            item = ReviewItem(document_id=document.id, title="Test item", position=0,
                              source_text="Before 🛩️ flight, inspect aircraft.\nThen inspect aircraft.",
                              representation_text="Before 🛩️ flight, inspect aircraft.",
                              content_hash="a"*64, code="inspect(Aircraft).", language="s(CASP)")
            session.add(item)
            session.flush()
            rows = {name: Assignment(user_id=users[name].id, item_id=item.id) for name in ("reviewer", "other")}
            session.add_all(rows.values())
            session.commit()
            app.config["FIXTURE_IDS"] = {
                "users": {name: user.id for name, user in users.items()},
                "assignments": {name: row.id for name, row in rows.items()}, "item": item.id,
                "source": item.source_text, "representation": item.representation_text,
            }
    yield app
    engine.dispose()

@pytest.fixture
def client(app):
    return app.test_client()

@pytest.fixture
def login(client):
    def perform(username="reviewer", password=PASSWORD):
        with client.session_transaction() as state:
            state.clear()
        page = client.get("/login")
        token = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
        response = client.post("/login", data={"username": username, "password": password, "csrf_token": token})
        if response.status_code == 302:
            return client.get("/api/session").get_json()["csrf_token"]
        return None
    return perform

@pytest.fixture
def payload():
    return dict(revision=0, content_hash="a"*64, rating=None, cannot_assess=False, comment="", issues=[])

@pytest.fixture
def assignment_id(app):
    return app.config["FIXTURE_IDS"]["assignments"]["reviewer"]


@pytest.fixture
def source_package():
    from lift_annotations.preparation.config import INDEX_CONVENTION
    from lift_annotations.preparation.package import digest, package_hash

    source = "Before 🛩️ flight.\nRepeat flight. <script>alert('source')</script>"
    code = "\n<script>alert('code')</script>\r\nflies(Aircraft)."
    package = {
        "schema_version": 1, "dataset_key": "test-lift-v1", "index_convention": INDEX_CONVENTION,
        "sources": [{"external_key": "source-1", "research_id": 1, "source_key": "darpa_lift_rules",
                     "title": "Test LIFT", "edition": "v1", "parser_version": "1",
                     "source_url": "https://example.org/rules", "artifact_hash": "a" * 64, "position": 0}],
        "rules": [{"external_key": "rule-1", "research_id": 1, "source_id": "source-1",
                   "section_key": "1.1", "heading": "Flight", "position": 0,
                   "text": source, "text_hash": digest(source)},
                  {"external_key": "rule-2", "research_id": 2, "source_id": "source-1",
                   "section_key": "1.2", "heading": "Other", "position": 1,
                   "text": "An unencoded rule.", "text_hash": digest("An unencoded rule.")}],
        "encodings": [{"external_key": "encoding-1", "language": "scasp", "module": "flight",
                       "program_text": code, "program_hash": digest(code), "provenance": {
                           "research_id": 1, "snapshot_id": 1, "snapshot_name": "pilot",
                           "snapshot_version": "1", "snapshot_status": "draft", "language_version": "",
                           "engine_version": "", "review_status": "unreviewed", "interpretation_notes": "",
                       }}],
        "links": [{"rule_id": "rule-1", "encoding_id": "encoding-1", "role": "substantive",
                   "source_spans": [{"start": 7, "end": 9, "quote": "🛩️"}]}],
    }
    package["content_hash"] = package_hash(package)
    return package


@pytest.fixture
def prepared(app, source_package):
    from lift_annotations.preparation.package import import_package, stable_id

    with Session(app.extensions["annotation_engine"]) as session:
        dataset, _ = import_package(session, None, source_package)
        session.commit()
        rule_id = stable_id(source_package["dataset_key"], "rule", "rule-1")
        return {"dataset": dataset.id, "rule": rule_id, "unit": stable_id(rule_id, 1)}


@pytest.fixture
def combination_manifest(app, prepared):
    from sqlalchemy import select
    from lift_annotations.preparation.actions import rule_query
    from lift_annotations.preparation.combination_manifest import json_digest, original_state
    from lift_annotations.preparation.models import PreparationDataset, PreparationRule
    from lift_annotations.preparation.package import digest, stable_id

    with Session(app.extensions["annotation_engine"]) as session:
        dataset = session.get(PreparationDataset, prepared["dataset"])
        originals = list(session.scalars(rule_query().where(
            PreparationRule.dataset_id == dataset.id).order_by(PreparationRule.position)))
        manifest = {"schema_version": 1, "key": "test-combinations-v1", "dataset_id": dataset.id,
                    "dataset_content_hash": dataset.content_hash,
                    "source_external_key": originals[0].source["external_key"],
                    "source_key": originals[0].source_key, "separator": "\n\n",
                    "duplicate_review_hash": "d" * 64, "groups": []}
        components = []
        offset = 0
        for number, rule in enumerate(originals, 1):
            components.append({"rule_id": rule.id, "original_number": number,
                               "section_key": rule.section_key, "text_hash": rule.text_hash,
                               "revision": rule.revision, "state_hash": json_digest(original_state(rule)),
                               "provision_research_id": rule.source["provision_research_id"],
                               "start": offset, "end": offset + len(rule.text)})
            offset += len(rule.text) + 2
        manifest["groups"] = [{"key": "A", "heading": "Combined flight requirements",
                               "rule_id": stable_id(dataset.id, "combination", manifest["key"], "A"),
                               "section_key": "1.1–1.2", "position": 0,
                               "text_hash": digest("\n\n".join(rule.text for rule in originals)),
                               "components": components}]
        manifest["content_hash"] = json_digest(manifest)
        return manifest
