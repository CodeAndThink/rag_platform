"""Import documents from the command line."""
import argparse
from pathlib import Path

from app.config import ROOT


def split_text(text: str, size: int, overlap: int) -> list[str]:
    if not 0 <= overlap < size:
        raise ValueError("Overlap phải nhỏ hơn chunk size")
    chunks = []
    for start in range(0, len(text), size - overlap):
        part = text[start:start + size]
        if part.strip():
            chunks.append(part)
        if start + size >= len(text):
            break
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
