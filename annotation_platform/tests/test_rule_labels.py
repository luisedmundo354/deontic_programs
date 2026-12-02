"""Document ordinals remain stable when source labels, filters, or pages differ."""
import copy
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from lift_annotations.models import Document, ReviewItem
from lift_annotations.preparation.models import PreparationRule
from lift_annotations.preparation.package import import_package, package_hash
from lift_annotations.rule_labels import item_indices, preparation_indices, source_reference


def test_preparation_numbers_partition_versions_and_packages(app, client, login, source_package):
    source_package["rules"][0]["position"] = 10
    source_package["rules"][1]["position"] = 40
    new_source = copy.deepcopy(source_package["sources"][0])
    new_source.update(external_key="source-2", research_id=2, edition="v2", position=0)
    source_package["sources"].append(new_source)
    new_rule = copy.deepcopy(source_package["rules"][0])
    new_rule.update(external_key="rule-3", research_id=3, source_id="source-2", position=25)
    source_package["rules"].append(new_rule)
    source_package["content_hash"] = package_hash(source_package)
    with Session(app.extensions["annotation_engine"]) as session:
        first, _ = import_package(session, None, source_package)
        source_package["dataset_key"] = "test-lift-v2"
        source_package["content_hash"] = package_hash(source_package)
        second, _ = import_package(session, None, source_package)
        session.commit()
        rules = list(session.scalars(select(PreparationRule)))
        indices = preparation_indices(session, rules)
        for dataset in (first, second):
            rows = {row.external_key: row for row in rules if row.dataset_id == dataset.id}
            assert indices[rows["rule-1"].id] == 1
            assert indices[rows["rule-2"].id] == 2
            assert indices[rows["rule-3"].id] == 1
            assert preparation_indices(session, [rows["rule-2"]]) == {rows["rule-2"].id: 2}
    login("admin")
    bodies = re.findall(r"<tbody>(.*?)</tbody>", client.get("/admin/rules").text, re.S)
    assert len(bodies) == 4 and all(body.count('scope="rowgroup"') == 1 for body in bodies)


def test_numbering_survives_filtering_pagination_and_exclusion(app, client, login, source_package):
    original = source_package["rules"][0]
    source_package["rules"] = []
    source_package["links"] = []
    for index in range(7):
        row = copy.deepcopy(original)
        row.update(external_key=f"rule-{index}", research_id=index + 1, position=10 * index,
                   section_key=f"clause-{index}", heading=f"Heading {index}")
        source_package["rules"].append(row)
    source_package["content_hash"] = package_hash(source_package)
    with Session(app.extensions["annotation_engine"]) as session:
        import_package(session, None, source_package)
        session.commit()
        hidden = session.scalar(select(PreparationRule).where(PreparationRule.external_key == "rule-0"))
        hidden.disposition, hidden.disposition_reason = "excluded", "Outside this batch"
        session.commit()
    app.extensions["admin_editor"]["page_size"] = 5
    login("admin")
    page = client.get("/admin/rules?page=2").text
    assert "<strong>Rule 6</strong>" in page and "<strong>Rule 7</strong>" in page
    filtered = client.get("/admin/rules?q=Heading+6&disposition=included").text
    assert "<strong>Rule 7</strong>" in filtered and "<strong>Rule 1</strong>" not in filtered
    assert "Reference: clause-6" in filtered
    assert "Rule 2 · Reference: clause-1" in client.get("/admin/units?disposition=included").text


def test_annotation_item_numbers_use_all_document_items_and_stable_ties(app):
    with Session(app.extensions["annotation_engine"]) as session:
        original = session.get(ReviewItem, app.config["FIXTURE_IDS"]["item"])
        another = Document(title="Another document")
        session.add(another); session.flush()
        items = []
        for identifier, document_id in (("00000000-0000-4000-8000-000000000002", original.document_id),
                                         ("00000000-0000-4000-8000-000000000003", original.document_id),
                                         ("00000000-0000-4000-8000-000000000004", another.id)):
            item = ReviewItem(id=identifier, document_id=document_id, position=50, title="Unnumbered title",
                              source_text="Rule.", representation_text="Meaning.", content_hash="b" * 64,
                              disposition="excluded", disposition_reason="Not in this batch")
            session.add(item); items.append(item)
        session.flush()
        indices = item_indices(session, items)
        assert [indices[item.id] for item in items] == [2, 3, 1]
        assert item_indices(session, [items[1]]) == {items[1].id: 3}


def test_source_references_are_secondary_labels():
    assert source_reference("1.1.1") == "Source §1.1.1"
    assert source_reference("zone-red") == "Reference: zone-red"
    assert source_reference("") == ""
