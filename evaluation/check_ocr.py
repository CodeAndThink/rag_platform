"""Evaluate OCR on rasterized pages from the public sample PDFs."""
import argparse
import json
import re

import pypdfium2 as pdfium

from app.config import ROOT
from app.ingest import parse


def normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=["rapid", "easy"], default="rapid")
    args = parser.parse_args()
    folder = ROOT / ".cache/ocr_samples"
    folder.mkdir(parents=True, exist_ok=True)
    cases = [
        ("RAG_module.pdf", "en", ["indexing", "retrieval", "generation"]),
        ("RAG_module_vi.pdf", "vi", ["lập chỉ mục", "truy xuất", "sinh"]),
    ]
    results = []
    for name, language, expected in cases:
        with pdfium.PdfDocument(ROOT / "data/raw/evaluation" / name) as document:
            image = document[3].render(scale=2.5).to_pil().convert("RGB")
            scan = folder / (language + "_page4_scan.pdf")
            image.save(scan, "PDF", resolution=180)
        pages = parse(scan, ocr=True, ocr_language=language, ocr_engine=args.engine)
        text = "\n".join(page for _, page in pages)
        (folder / (language + "_" + args.engine + "_ocr.md")).write_text(text, encoding="utf-8")
        normalized = normalize(text)
        found = {word: normalize(word) in normalized for word in expected}
        results.append({"source": name, "original_page": 4, "language": language,
                        "characters": len(text), "keywords": found})
        print(language, found, flush=True)
    (ROOT / ("evaluation/ocr_" + args.engine + "_results.json")).write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
