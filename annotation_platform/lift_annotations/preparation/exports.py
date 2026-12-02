"""Versioned preparation export, separate from the existing judgment contract."""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AuditEvent
from .actions import rule_query
from .config import INDEX_CONVENTION
from .data import reference_data, rule_data
from .models import PreparationDataset


def preparation_snapshot(engine):
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        with connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            with Session(bind=connection) as session:
                datasets = list(session.scalars(select(PreparationDataset).order_by(PreparationDataset.key)))
                rules = list(session.scalars(rule_query().order_by(
                    *rule_order()
                )))
                events = list(session.scalars(select(AuditEvent).where(
                    AuditEvent.action.startswith("preparation_")
                ).order_by(AuditEvent.created_at, AuditEvent.id)))
                return {
                    "schema_version": 2, "kind": "preparation",
                    "index_convention": INDEX_CONVENTION,
                    "exported_at": datetime.now(timezone.utc).isoformat(),
                    "current_rule_ids": [rule.id for rule in rules if rule.superseded_by_id is None],
                    "datasets": [{"id": row.id, "key": row.key, "content_hash": row.content_hash,
                                  "sources": row.sources, "imported_at": row.imported_at.isoformat()}
                                 for row in datasets],
                    "rules": [{
                        **rule_data(rule, include_code=True), "dataset_id": rule.dataset_id,
                        "superseded_by_id": rule.superseded_by_id, "combination": rule.combination,
                        "external_key": rule.external_key, "source": rule.source,
                        "section_key": rule.section_key, "heading": rule.heading,
                        "position": rule.position, "text": rule.text,
                        "references": [reference_data(link) for link in sorted(
                            rule.references, key=lambda link: link.reference_id
                        )],
                    } for rule in rules],
                    "history": [{"id": row.id, "actor_id": row.actor_id, "action": row.action,
                                 "created_at": row.created_at.isoformat(), "payload": row.payload}
                                for row in events],
                }


def rule_order():
    from .models import PreparationRule
    return (PreparationRule.dataset_id, PreparationRule.source["position"].as_integer(),
            PreparationRule.source_key, PreparationRule.source["external_key"].as_string(),
            PreparationRule.position, PreparationRule.id)
