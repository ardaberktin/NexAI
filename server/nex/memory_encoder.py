"""Embed private queries and facts with a locally staged multilingual Sentence Transformer."""

import hashlib
import logging
import os
from functools import lru_cache
from pathlib import Path
from threading import Lock

LOG = logging.getLogger(__name__)
MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
REPOSITORY = f"sentence-transformers/{MODEL_NAME}"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
MODEL_ID = f"{REPOSITORY}@{REVISION}:mean-128-v1"
ASSETS = {
    "model.onnx": "10f7a088420252b26caf819236ca2c9d2987afd0fc06fec7553b542a5655a05a",
    "tokenizer.json": "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8",
}
LOAD_LOCK = Lock()


def verify_assets(folder):
    for name, expected in ASSETS.items():
        with (folder / name).open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise ValueError(f"Unexpected memory encoder asset digest for {name}")


class MemoryEncoder:
    model_id = MODEL_ID

    def __init__(self, folder):
        verify_assets(folder)
        import onnxruntime as ort
        from tokenizers import Tokenizer

        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=128)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("<pad>"), pad_token="<pad>")

    def encode(self, texts):
        import numpy as np

        tokens = self.tokenizer.encode_batch(texts)
        mask = np.asarray([item.attention_mask for item in tokens], dtype=np.int64)
        inputs = {"input_ids": np.asarray([item.ids for item in tokens], dtype=np.int64),
                  "attention_mask": mask, "token_type_ids": np.zeros_like(mask)}
        hidden, = self.session.run(["last_hidden_state"], inputs)
        # Padding is excluded from the mean. The index and query use unit-length float32 vectors.
        pooled = np.einsum("btd,bt->bd", hidden, mask.astype(np.float32)) / mask.sum(axis=1, keepdims=True)
        return (pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)).tolist()


@lru_cache(maxsize=1)
def _load(folder):
    try:
        return MemoryEncoder(folder)
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        LOG.warning("Local memory encoder unavailable (%s). Using lexical and hash recall.", type(exc).__name__)
        return None


def model_folder(store):
    shared_assets = getattr(store, "model_assets", store.root / "assets")
    return Path(os.environ.get("NEX_MEMORY_MODEL_DIR") or shared_assets / MODEL_NAME)


def staged_encoder(store):
    folder = model_folder(store)
    if not folder.is_dir():
        return None
    with LOAD_LOCK:
        return _load(folder.resolve())
