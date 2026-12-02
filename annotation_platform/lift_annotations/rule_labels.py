"""Document-local display numbers, independent of source references and filters."""
import re

from sqlalchemy import func, select

from .models import ReviewItem
from .preparation.models import PreparationRule


def _indices(session, model, identifiers, partition, *, where=None):
    if not identifiers:
        return {}
    ranked_query = select(
        model.id,
        func.row_number().over(partition_by=partition, order_by=(model.position, model.id)).label("number"),
    )
    if where is not None:
        ranked_query = ranked_query.where(where)
    ranked = ranked_query.subquery()
    # Filter outside the window query so hidden items retain their source number.
    return dict(session.execute(select(ranked).where(ranked.c.id.in_(identifiers))).all())


def item_indices(session, items):
    return _indices(session, ReviewItem, [item.id for item in items], ReviewItem.document_id)


def preparation_indices(session, rules):
    return _indices(session, PreparationRule, [rule.id for rule in rules], (
        PreparationRule.dataset_id, PreparationRule.source["external_key"].as_string(),
    ), where=PreparationRule.superseded_by_id.is_(None))


def source_reference(value):
    if not value:
        return ""
    if re.fullmatch(r"\d+(?:\.\d+)*–\d+(?:\.\d+)*", value):
        return f"Source §§{value}"
    return f"Source §{value}" if re.fullmatch(r"\d+(?:\.\d+)*", value) else f"Reference: {value}"
