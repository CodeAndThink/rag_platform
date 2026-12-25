"""Import documents from the command line."""
import argparse
import re
from bisect import bisect_left, bisect_right
from pathlib import Path

from app.config import ROOT

HEADING = re.compile(r"\s{0,3}#{1,6}\s")
TABLE_RULE = re.compile(r"\s*\|[\s|:-]*$")
SENTENCE_END = re.compile(r"[.!?…][\"'”’)\]*_]*\s+")
LIST_NUMBER = re.compile(r"\s*\d+\.\s+")


def boundaries(text: str) -> tuple[list[int], list[int], list[int]]:
    """Positions where a passage may start or end: paragraphs, then sentences and table rows, then other lines."""
    paragraphs, sentences, lines = [], [], []
    blank, previous = False, ""
    for match in re.finditer(r"[^\n]*\n|[^\n]+", text):
        line, start = match.group(), match.start()
        if not line.strip():
            blank = True
            continue
        table, heading = line.lstrip().startswith("|"), bool(HEADING.match(line))
        # A heading stays with the text below it, and a table header with its first row.
        if previous and not HEADING.match(previous) and not TABLE_RULE.match(line) and not TABLE_RULE.match(previous):
            if blank or heading:
                paragraphs.append(start)
            elif table or previous.lstrip().startswith("|"):
                sentences.append(start)
            else:
                lines.append(start)
        if not table and not heading:
            sentences += [start + end.end() for end in SENTENCE_END.finditer(line)
                          if not LIST_NUMBER.fullmatch(line[:end.end()])]
        blank, previous = False, line
    return paragraphs, sorted(set(sentences)), lines


def split_text(text: str, size: int, overlap: int) -> list[str]:
    """Split into verbatim passages of at most size characters, at the most natural boundary that fits."""
    if not 0 <= overlap < size:
        raise ValueError("Overlap phải nhỏ hơn chunk size")
    paragraphs, sentences, lines = boundaries(text)
    words = [match.end() for match in re.finditer(r"\s+", text)]
    natural = sorted({*paragraphs, *sentences, *lines})

    def last(positions: list[int], low: int, high: int) -> int | None:
        index = bisect_right(positions, high) - 1
        return positions[index] if index >= 0 and positions[index] >= low else None

    def first(positions: list[int], low: int, high: int) -> int | None:
        index = bisect_left(positions, low)
        return positions[index] if index < len(positions) and positions[index] < high else None

    chunks, start = [], 0
    while start < len(text):
        limit = start + size
        if limit >= len(text):
            end = len(text)
        else:
            low = start + overlap + 1  # The next passage must start after this one.
            half = max(low, start + size // 2)  # A better boundary is not worth a very short passage.
            end = (last(paragraphs, half, limit) or last(sentences, half, limit) or last(lines, half, limit)
                   or last(natural, low, limit) or last(words, low, limit) or limit)
        if text[start:end].strip():
            chunks.append(text[start:end])
        if end == len(text):
            break
        start = end
        if overlap:
            back = end - overlap
            row = text[text.rfind("\n", 0, end - 1) + 1:end].lstrip().startswith("|")
            # Part of a table row means little without the rest, so a long row is not repeated.
            start = first(natural, back, end) or (end if row else first(words, back, end + 1)) or back
    return chunks


def parse(path: Path, ocr: bool = False, ocr_language: str = "vi", ocr_engine: str = "rapid",
          assets: list | None = None) -> list[tuple[int | None, str]]:
    if path.suffix.lower() in {".md", ".txt"}:
        return [(None, path.read_text(encoding="utf-8"))]
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import EasyOcrOptions, PdfPipelineOptions, RapidOcrOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    options = PdfPipelineOptions()
    options.do_ocr = ocr
    options.generate_picture_images = assets is not None
    if ocr:
        if ocr_engine == "easy":
            languages = [ocr_language] if ocr_language == "en" else [ocr_language, "en"]
            options.ocr_options = EasyOcrOptions(
                lang=languages, use_gpu=False, model_storage_directory=str(ROOT / ".cache/easyocr"),
                download_enabled=False,
            )
        elif ocr_engine == "rapid":
            options.ocr_options = RapidOcrOptions(backend="onnxruntime", lang=[ocr_language])
        else:
            raise ValueError("OCR engine phải là rapid hoặc easy")
    converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    document = converter.convert(path).document
    if assets is not None:
        for picture in document.pictures:
            image = picture.get_image(document)
            if image is not None and image.width >= 80 and image.height >= 80:
                page = picture.prov[0].page_no if picture.prov else None
                assets.append((page, image))
    if document.pages:
        return [(int(page), document.export_to_markdown(page_no=int(page))) for page in sorted(document.pages)]
    return [(None, document.export_to_markdown())]


def main():
    from app.documents import Documents, VisibilityConflict

    parser = argparse.ArgumentParser(description="Nạp tài liệu")
    parser.add_argument("file", type=Path)
    parser.add_argument("--ocr", action="store_true", help="Bật OCR cho PDF scan")
    parser.add_argument("--ocr-language", default="vi", help="Mã ngôn ngữ OCR, ví dụ vi hoặc en")
    parser.add_argument("--ocr-engine", choices=["rapid", "easy"], default="rapid")
    parser.add_argument("--retry-failed", action="store_true", help="Xử lý lại bản trùng đã thất bại")
    parser.add_argument("--caption-images", action="store_true", help="Lưu mô tả ảnh bằng mô hình cục bộ")
    parser.add_argument("--visibility", choices=["public", "private"], default="public",
                        help="private chỉ dành cho Admin, mặc định public")
    args = parser.parse_args()
    path = args.file.resolve()
    service = Documents()
    try:
        row, created = service.register(path.name, path.read_bytes(), args.ocr, args.ocr_language, args.ocr_engine,
                                        caption_images=args.caption_images, visibility=args.visibility)
    except VisibilityConflict:
        raise SystemExit("Nội dung này đã tồn tại với chế độ hiển thị khác")
    if created or (args.retry_failed and service.retry(row["id"])):
        service.process(row["id"])
    result = service.get(row["id"])
    print(result["id"], result["status"])
    if result["status"] == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
