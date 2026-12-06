"""Verify or retrieve SENTINEL embedding backbone weights cleanly.

If Git LFS was skipped or `models/embedding_backbone/model.safetensors` is an LFS
pointer (<1 MB) or missing, downloads `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`
using `transformers` into `models/embedding_backbone/`.
"""

from __future__ import annotations

from pathlib import Path

from transformers import AutoModel, AutoTokenizer

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKBONE_DIR = REPO_ROOT / "models" / "embedding_backbone"
HF_MODEL_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MIN_WEIGHTS_BYTES = 100 * 1024 * 1024  # 100 MB threshold distinguishes real SafeTensors from LFS pointer


def ensure_backbone_available() -> Path:
    weights_file = BACKBONE_DIR / "model.safetensors"
    if weights_file.exists() and weights_file.stat().st_size >= MIN_WEIGHTS_BYTES:
        print(
            f"[retrieve_models] Verified local backbone weights: {weights_file} "
            f"({weights_file.stat().st_size / (1024 * 1024):.2f} MB)"
        )
        return BACKBONE_DIR

    print(f"[retrieve_models] Local weights missing or LFS pointer; downloading {HF_MODEL_ID} ...")
    BACKBONE_DIR.mkdir(parents=True, exist_ok=True)
    tokenizer = AutoTokenizer.from_pretrained(HF_MODEL_ID)
    model = AutoModel.from_pretrained(HF_MODEL_ID)
    tokenizer.save_pretrained(str(BACKBONE_DIR))
    model.save_pretrained(str(BACKBONE_DIR))
    print(f"[retrieve_models] Saved model backbone to {BACKBONE_DIR}")
    return BACKBONE_DIR


if __name__ == "__main__":
    ensure_backbone_available()
