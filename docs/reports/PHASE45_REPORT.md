# Kết quả giai đoạn 4–5

## Giai đoạn 4

Luồng nhập mới lưu đoạn cha và đoạn con, liên kết với trang Markdown. Cấu hình `chunk_strategy` trong `config/retrieval.yaml` nhận `page` hoặc `heading`. Chế độ `heading` tạo đoạn theo tiêu đề và thêm tiêu đề vào văn bản dùng để tạo embedding. Đoạn trích dẫn vẫn lấy từ nội dung nguồn.

Mặc định chọn `page` theo kết quả thử bên dưới. Các tài liệu cũ giữ nguyên đoạn và vector đã có, luồng hỏi đáp tiếp tục mở rộng theo trang cho chúng. Tài liệu mới dùng cấu trúc cha–con. Chưa tái lập chỉ mục toàn bộ tài liệu cũ.

OCR RapidOCR và EasyOCR đã được thử trước đó. Có thể bật `caption_images=true` khi tải tài liệu hoặc `--caption-images` khi nạp qua dòng lệnh. Ảnh và mô tả được lưu riêng theo trang. Mô hình BLIP chạy cục bộ và có thể mô tả sơ đồ quá chung hoặc sai. Mô tả tự động chưa được dùng làm căn cứ cho câu trả lời.

Phép thử một trang PDF tìm được một ảnh, lưu và tải lại thành công. [Kết quả mô tả](../../evaluation/caption_results.json) ghi lại mô tả thực tế.

## Giai đoạn 5

Dense, BM25 và RRF đã chạy với cả BM25 trong ứng dụng và `pg_search` trên ParadeDB. API hỗ trợ `filters.document_ids` và `filters.metadata` để thu hẹp kết quả tìm kiếm. Hai nhánh tìm kiếm cùng áp dụng bộ lọc. Kết quả sinh câu trả lời kèm tên tài liệu, trang và đoạn trích nguyên văn từ chunk.

Ví dụ yêu cầu

```json
{
  "question": "RAG gồm những thành phần nào?",
  "filters": {
    "document_ids": ["document-id"],
    "metadata": {"category": "manual"}
  }
}
```

## So sánh trên hai PDF public

Đo 10 câu có đáp án theo tên tài liệu và trang nguồn. Các bản Việt và Anh là hai bản của cùng một bài. Mỗi vị trí nguồn được tính một lần trong top K. Kết quả chỉ phản ánh bộ mẫu này.

| Cách chia / tìm kiếm | Recall@5 | nDCG@5 | Recall@10 |
|---|---:|---:|---:|
| Theo tiêu đề, Dense | 0.75 | 0.703 | 0.90 |
| Theo trang, Dense | 0.85 | 0.794 | 0.95 |
| Theo trang, BM25 ParadeDB | 0.50 | 0.462 | 0.55 |
| Theo trang, RRF 1:1 | 0.55 | 0.568 | 0.75 |
| Theo trang, RRF 4:1 | 0.65 | 0.678 | 0.85 |
| Theo trang, RRF 8:1 | 0.75 | 0.736 | 0.95 |

Tỷ lệ là Dense : BM25. Với BM25 trong ứng dụng, RRF 8:1 cũng đạt Recall@5 là 0.75 và Recall@10 là 0.95. Dense vẫn có Recall@5 cao nhất. Chọn RRF 8:1 để giữ khả năng tìm từ khóa và giảm mức suy giảm trên bộ mẫu. Cần thêm câu hỏi có mã và thuật ngữ chính xác để đánh giá lựa chọn này.

Kết quả ở [chia theo tiêu đề](../../evaluation/phase45_heading_pg_search_results.json), [chia theo trang với ParadeDB](../../evaluation/phase45_page_pg_search_results.json) và [BM25 trong ứng dụng](../../evaluation/phase45_page_python_bm25_results.json). Hai câu hỏi thử qua Groq trả lời được và các đoạn trích khớp nguồn. [Kiểm tra cấu hình mặc định](../../evaluation/phase45_smoke.json) cũng xác nhận 2/2 trích dẫn khớp chunk.

## Chạy lại

```bash
.venv/bin/python -m app.migrate
.venv/bin/python -m app.prepare_vision
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4 .venv/bin/python -m evaluation.check_captions
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4 .venv/bin/python -m evaluation.check_phase45 --strategy page
```

Với ParadeDB, đặt `DATABASE_URL` trỏ tới cơ sở dữ liệu ParadeDB, chạy migration với `--pg-search`, rồi thêm `--pg-search` vào lệnh đánh giá. Tùy chọn `--ask` gọi Groq cho hai câu và có thể tiêu thụ quota. Phép thử tạo rồi xóa bản sao tạm của PDF.

Kiểm tra ID và đoạn trích xác nhận vị trí nguồn. Điều này chưa chứng minh mọi phát biểu trong câu trả lời đều được nguồn hỗ trợ.
