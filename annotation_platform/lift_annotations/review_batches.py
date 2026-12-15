"""Stable identities for the imported USCIS review batches."""

from dataclasses import dataclass
import uuid


@dataclass(frozen=True)
class ReviewBatch:
    key: str
    title: str
    context_fields: str

    def identifier(self, *parts: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, ":".join(("deonticbench", self.key, *parts))))


PROLOG_BATCH = ReviewBatch(
    "received-uscis-aao-fact-review-30", "USCIS-AAO · Received case fact review",
    "authorities_text encoded_rules_text encoded_reasoning_text",
)
INFERENCE_BATCH = ReviewBatch(
    "received-uscis-aao-inference-fact-review-30", "USCIS-AAO · Inference fact review",
    "authorities_text decision_url inference_question",
)
INFERENCE_REVIEW_DOCUMENT_ID = INFERENCE_BATCH.identifier()
