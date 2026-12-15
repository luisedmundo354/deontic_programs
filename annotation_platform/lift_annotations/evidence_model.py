"""Run the approved ONNX classifier locally with a bounded CPU workload."""

from functools import cache
import json
from pathlib import Path
from threading import Timer
from time import monotonic
from typing import TypedDict

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from .evidence_checkpoint import MAX_PAIR_TOKENS, MODEL_FILENAME, MODEL_IDENTIFIER, MODEL_LABELS, MODEL_REVISION


MAX_BATCH_SIZE = 8
PADDED_BATCH_TOKENS = 1536
REQUEST_BUDGET_SECONDS = 12.0
CPU_ARENA_BYTES = 224 * 1024 * 1024


class EvidenceScores(TypedDict):
    support: float
    contradiction: float
    neutral: float


@cache
def register_evidence_allocator() -> None:
    """Reuse bounded native buffers across requests on the Basic dyno."""
    memory = ort.OrtMemoryInfo("Cpu", ort.OrtAllocatorType.ORT_ARENA_ALLOCATOR, 0, ort.OrtMemType.DEFAULT)
    arena = ort.OrtArenaCfg({"max_mem": CPU_ARENA_BYTES, "arena_extend_strategy": 1})
    ort.create_and_register_allocator(memory, arena)


class EvidenceModel:
    def __init__(self, directory: Path) -> None:
        checkpoint = json.loads((directory / "checkpoint.json").read_text(encoding="utf-8"))
        if checkpoint != {"identifier": MODEL_IDENTIFIER, "revision": MODEL_REVISION}:
            raise ValueError("The evidence scorer requires the approved checkpoint.")
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        self.padding_id = self.tokenizer.token_to_id("[PAD]")
        if self.padding_id is None:
            raise ValueError("The evidence tokenizer is missing its padding token.")

        register_evidence_allocator()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.enable_mem_pattern = False
        options.add_session_config_entry("session.use_env_allocators", "1")
        self.session = ort.InferenceSession(
            str(directory / MODEL_FILENAME), sess_options=options, providers=["CPUExecutionProvider"],
        )

    def score_batch(self, pairs: list[tuple[str, str]], deadline: float) -> list[EvidenceScores]:
        """Score the next fitting batch. One long pair gets a batch to itself."""
        encoded = self.tokenizer.encode_batch([
            (" ".join(premise.split()), " ".join(claim.split())) for premise, claim in pairs[:MAX_BATCH_SIZE]
        ])
        chosen = []
        longest = 0
        for pair in encoded:
            token_count = len(pair.ids)
            if token_count > MAX_PAIR_TOKENS:
                raise ValueError(f"This pair exceeds the model limit of {MAX_PAIR_TOKENS:,} tokens.")
            batch_width = max(longest, token_count)
            if chosen and batch_width * (len(chosen) + 1) > PADDED_BATCH_TOKENS:
                break
            longest = batch_width
            chosen.append(pair.ids)

        input_ids = np.full((len(chosen), longest), self.padding_id, dtype=np.int64)
        attention_mask = np.zeros_like(input_ids)
        for index, token_ids in enumerate(chosen):
            input_ids[index, :len(token_ids)] = token_ids
            attention_mask[index, :len(token_ids)] = 1
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("The evidence scorer reached its request time limit.")
        run_options = ort.RunOptions()
        run_options.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")
        timeout = Timer(remaining, setattr, args=(run_options, "terminate", True))
        timeout.daemon = True
        timeout.start()
        try:
            logits, = self.session.run(
                ["logits"], {"input_ids": input_ids, "attention_mask": attention_mask}, run_options,
            )
        except Exception as error:
            if run_options.terminate:
                raise TimeoutError("The evidence scorer reached its request time limit.") from error
            raise
        finally:
            timeout.cancel()
        if logits.shape != (len(chosen), len(MODEL_LABELS)) or not np.isfinite(logits).all():
            raise RuntimeError("The evidence scorer returned invalid scores.")
        probabilities = np.exp(logits - logits.max(axis=1, keepdims=True))
        probabilities /= probabilities.sum(axis=1, keepdims=True)
        return [EvidenceScores(**dict(zip(MODEL_LABELS, row, strict=True))) for row in probabilities.tolist()]


@cache
def load_evidence_model(directory: Path) -> EvidenceModel:
    return EvidenceModel(directory)
