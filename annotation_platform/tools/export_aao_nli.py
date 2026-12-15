"""Export the pinned NLI checkpoint once for the annotation web image."""

import argparse
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import onnxruntime as ort
import torch
from huggingface_hub import snapshot_download
from onnxruntime.quantization import QuantType, quantize_dynamic
from transformers import AutoModelForSequenceClassification, AutoTokenizer
from transformers.models.modernbert import modeling_modernbert

from lift_annotations.evidence_checkpoint import MODEL_FILENAME, MODEL_IDENTIFIER, MODEL_REVISION


@torch.jit.script
def tiled_attention(
    query: torch.Tensor, key: torch.Tensor, value: torch.Tensor,
    padding: torch.Tensor, scaling: float, window: int,
) -> torch.Tensor:
    """Keep attention memory bounded for selections that span the full decision."""
    chunks = torch.jit.annotate(list[torch.Tensor], [])
    token_count = query.size(2)
    tile_size = 64 if token_count > 1024 else 192
    transposed_key = key.transpose(2, 3)
    for query_start in range(0, token_count, tile_size):
        query_end = min(query_start + tile_size, token_count)
        key_start = max(0, query_start - window) if window >= 0 else 0
        key_end = min(token_count, query_end + window) if window >= 0 else token_count
        allowed = padding[:, None, None, key_start:key_end] != 0
        if window >= 0:
            query_positions = torch.arange(query_start, query_end, device=query.device)
            key_positions = torch.arange(key_start, key_end, device=query.device)
            allowed = allowed & ((query_positions[:, None] - key_positions).abs() <= window)
        logits = query[:, :, query_start:query_end] @ transposed_key[:, :, :, key_start:key_end]
        logits = (logits * scaling).masked_fill(~allowed, -3.4028234663852886e38)
        chunks.append(torch.softmax(logits, dim=-1) @ value[:, :, key_start:key_end])
    return torch.cat(chunks, dim=2).transpose(1, 2).contiguous()


def export_attention(module, query, key, value, attention_mask, scaling, **_):
    window = module.config.sliding_window if module.sliding_window is not None else -1
    return tiled_attention(query, key, value, attention_mask, scaling, window), None


class ExportClassifier(torch.nn.Module):
    def __init__(self, checkpoint: torch.nn.Module) -> None:
        super().__init__()
        self.checkpoint = checkpoint

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        # The export handles padding and sliding windows inside attention tiles.
        masks = {"full_attention": attention_mask, "sliding_attention": attention_mask}
        token_embeddings = self.checkpoint.model(input_ids=input_ids, attention_mask=masks)[0]
        pooled = (token_embeddings * attention_mask.unsqueeze(-1)).sum(dim=1) / attention_mask.sum(dim=1, keepdim=True)
        return self.checkpoint.classifier(self.checkpoint.head(pooled))


def export_checkpoint(output_directory: Path) -> None:
    output_directory.mkdir(parents=True, exist_ok=True)
    snapshot = Path(snapshot_download(
        MODEL_IDENTIFIER, revision=MODEL_REVISION, headers={"Accept-Encoding": "identity"},
        allow_patterns=["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json"],
    ))
    model = AutoModelForSequenceClassification.from_pretrained(
        snapshot, local_files_only=True, trust_remote_code=False, attn_implementation="eager",
    ).eval()
    if model.config.classifier_pooling != "mean" or model.config.num_labels != 3:
        raise ValueError("The pinned checkpoint has an unexpected classifier.")
    tokenizer = AutoTokenizer.from_pretrained(snapshot, local_files_only=True)
    example = tokenizer(
        ["The appeal was filed in March.", "The record describes the appeal in detail. " * 160],
        ["The appeal was filed in April.", "The record describes the appeal."],
        padding=True, return_tensors="pt",
    )
    inputs = example["input_ids"], example["attention_mask"]
    optimized_model = ExportClassifier(model).eval()
    with TemporaryDirectory(prefix="finecat-onnx-") as temporary, torch.no_grad():
        fp32_path = Path(temporary) / "model.onnx"
        original_logits = model(*inputs).logits
        with patch.object(modeling_modernbert, "eager_attention_forward", export_attention):
            torch.testing.assert_close(optimized_model(*inputs), original_logits, atol=1e-4, rtol=1e-4)
            torch.onnx.export(
                optimized_model, inputs, str(fp32_path), dynamo=False, opset_version=17,
                input_names=["input_ids", "attention_mask"], output_names=["logits"],
                dynamic_axes={**{name: {0: "batch", 1: "tokens"} for name in ("input_ids", "attention_mask")},
                              "logits": {0: "batch"}},
            )
        quantized_path = Path(temporary) / MODEL_FILENAME
        quantize_dynamic(
            fp32_path, quantized_path, weight_type=QuantType.QUInt8, op_types_to_quantize=["MatMul", "Gather"],
            extra_options={"MatMulConstBOnly": True},
        )
        session_options = ort.SessionOptions()
        session_options.intra_op_num_threads = 1
        session = ort.InferenceSession(str(quantized_path), session_options, providers=["CPUExecutionProvider"])
        feeds = {"input_ids": inputs[0].numpy(), "attention_mask": inputs[1].numpy()}
        actual_logits = session.run(["logits"], feeds)[0]
        if not np.isfinite(actual_logits).all() or not np.array_equal(actual_logits.argmax(1), original_logits.argmax(1)):
            raise ValueError("The exported classifier failed the checkpoint comparison.")
        copyfile(quantized_path, output_directory / MODEL_FILENAME)
    copyfile(snapshot / "tokenizer.json", output_directory / "tokenizer.json")
    (output_directory / "checkpoint.json").write_text(
        json.dumps({"identifier": MODEL_IDENTIFIER, "revision": MODEL_REVISION}) + "\n", encoding="utf-8",
    )
    print(f"Exported {MODEL_IDENTIFIER} at {MODEL_REVISION}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    torch.set_num_threads(2)
    export_checkpoint(parser.parse_args().output_directory)
