# Kết quả kiểm tra tiếp theo

## 1. Kiểm thử thành phần

Đã chạy 24 kiểm thử tự động bằng `unittest`. Các nhóm gồm API và SSE, chia đoạn, BM25, RRF, chọn trích đoạn, pipeline và retry lời gọi LLM. Tất cả đạt sau khi sửa phần chia đoạn thừa ở cuối văn bản.

Lệnh tái lập

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Các kiểm thử API dùng pipeline giả lập. Một lượt kiểm tra thực tế qua FastAPI, ParadeDB và Groq cũng trả HTTP 200 cho query và SSE. SSE phát đủ meta, answer, citations và done. Readiness trả 200, câu hỏi vượt giới hạn token trả 413.

## 2. Dữ liệu đã nạp

[ingestion_results.json](../../evaluation/ingestion_results.json) ghi kết quả đối chiếu PostgreSQL. Bản Anh có 62 chunk, bản Việt có 60 chunk. Cả hai có đủ 17 trang và vector 1.024 chiều. Nạp trùng hash trả lại ID hiện có.

## 3. RRF có trọng số

Kết quả trên 10 câu có đáp án, chấm theo trang PDF và tên tài liệu. Các tỷ lệ là Dense : pg_search.

| Phương pháp | Recall@5 | nDCG@5 | Recall@10 |
|---|---:|---:|---:|
| Dense | 0.85 | 0.794 | 0.95 |
| RRF 1:1 | 0.55 | 0.568 | 0.75 |
| RRF 2:1 | 0.65 | 0.651 | 0.75 |
| RRF 4:1 | 0.65 | 0.678 | 0.85 |
| RRF 8:1 | 0.75 | 0.736 | 0.90 |
| Dense và reranking | 0.75 | 0.784 | 0.85 |
| RRF 1:1 và reranking | 0.80 | 0.825 | 0.80 |
| RRF 2:1 và reranking | 0.75 | 0.794 | 0.75 |
| RRF 4:1 và reranking | 0.75 | 0.794 | 0.75 |
| RRF 8:1 và reranking | 0.75 | 0.792 | 0.75 |

Chi tiết ở [weighted_results.json](../../evaluation/weighted_results.json). Cấu hình `rrf_weights` trong `config/retrieval.yaml` điều chỉnh tỷ lệ. Mặc định vẫn là 1:1. Trên bộ nhỏ này, Dense có Recall cao nhất. Cần thêm câu hỏi về mã và thuật ngữ chính xác trước khi chọn trọng số sản xuất.

```bash
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4 .venv/bin/python -m evaluation.run_weighted
.venv/bin/python -m evaluation.check_ingestion
```

## 4. Đánh giá căn cứ

Script `evaluation/judge_answers.py` dùng Groq 20B đánh giá từng phát biểu dựa trên các chunk đã trích. Nhãn được lưu vào `evaluation/judge_results.json` khi chạy. Kết quả cần được người đọc đối chiếu mẫu để xác định độ tin cậy của bộ chấm. Bộ chấm có thể bỏ sót phát biểu hoặc đánh giá sai.

Lượt chạy trên 10 câu cho 10 kết quả đúng định dạng, với 19/19 phát biểu được bộ chấm gắn nhãn có căn cứ. Đây là đánh giá tự động trên câu trả lời đã lưu. Ví dụ câu q07 cần người đọc kiểm tra lại mức độ khái quát của nhận định về tính đa dạng khi xếp hạng lại. Khi chạy lại sẽ phát sinh lượt gọi Groq.

```bash
.venv/bin/python -m evaluation.judge_answers
```

## 5. Phạm vi còn lại

Text-to-SQL cần schema và kết quả chuẩn của dữ liệu có cấu trúc. API quản lý tài liệu và luồng tài liệu private theo role chưa được triển khai đầy đủ. Các phép đo hiện tại dùng hai bản của cùng một bài báo.

## 6. OCR cho PDF scan

Đã tạo bản scan từ trang 4 của mỗi PDF và chạy qua luồng nhập. RapidOCR nhận đủ 3/3 từ khóa tiếng Anh và 1/3 tiếng Việt. EasyOCR nhận 3/3 từ khóa ở cả hai bản trong phép thử này. Đây là kiểm tra từ khóa trên một trang, chưa đo tỷ lệ lỗi ký tự hay chất lượng bảng và hình. EasyOCR chạy chậm hơn và cần tải mô hình trước.

Kết quả ở [RapidOCR](../../evaluation/ocr_rapid_results.json) và [EasyOCR](../../evaluation/ocr_easy_results.json). Cài thêm `pip install -e '.[ocr-easy]'` và đặt các mô hình EasyOCR vào `.cache/easyocr` trước khi dùng. Luồng nhập mặc định vẫn dùng RapidOCR. Chọn `--ocr --ocr-engine easy --ocr-language vi` cho bản scan tiếng Việt sau khi chuẩn bị mô hình.

```bash
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4 .venv/bin/python -m evaluation.check_ocr --engine easy
```
