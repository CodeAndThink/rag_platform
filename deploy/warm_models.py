"""Download every local model once, so that the service can run offline afterwards.

Run from the project folder: .venv/bin/python deploy/warm_models.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# The same places as in rag-platform.service.
os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(ROOT / ".cache" / "tiktoken"))

from app import prepare_vision  # noqa: E402
from app.config import load_config  # noqa: E402
from app.ingest import parse  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402
from app.retrieval import LocalModels  # noqa: E402


def sample_pdf(path: Path) -> None:
    """A page that is only a picture of text, which needs the layout, table and OCR models."""
    from PIL import Image, ImageDraw
    page = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(page).text((120, 200), "The north gate closes at 9 pm.", fill="black", font_size=48)
    page.save(path, "PDF", resolution=150)


def main() -> None:
    import easyocr
    from tempfile import TemporaryDirectory

    print("Question length", flush=True)
    Pipeline.token_count("")
    print("Embedding and reranking", flush=True)
    # Also when reranking is off here, so that it can be turned on later without a download.
    LocalModels(load_config("retrieval.yaml") | {"rerank_enabled": True}).preload()
    print("Image descriptions", flush=True)
    prepare_vision.main()
    print("EasyOCR", flush=True)
    folder = ROOT / ".cache" / "easyocr"
    folder.mkdir(parents=True, exist_ok=True)
    easyocr.Reader(["vi", "en"], gpu=False, model_storage_directory=str(folder), verbose=False)
    with TemporaryDirectory() as temporary:
        pdf = Path(temporary) / "sample.pdf"
        sample_pdf(pdf)
        for engine in ("rapid", "easy"):
            for language in ("vi", "en"):
                text = " ".join(part for _, part in parse(pdf, ocr=True, ocr_language=language, ocr_engine=engine))
                print("PDF reading", engine, language, "ok" if "north gate" in text else f"unexpected text: {text!r}", flush=True)
    print("Done")


if __name__ == "__main__":
    main()
