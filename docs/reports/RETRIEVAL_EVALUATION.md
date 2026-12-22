# Kết quả đánh giá retrieval

## Phạm vi

Đã nạp hai PDF Việt/Anh của cùng một bài Modular RAG, tổng cộng 122 chunk. Bộ chuẩn có 10 câu có đáp án và 2 câu thiếu căn cứ. Chỉ 10 câu có đáp án được tính vào chỉ số xếp hạng.

Đơn vị chấm là cặp tên tài liệu và trang PDF. Mỗi bản ngôn ngữ được tính là một nguồn riêng. Vì hai bản gần tương đương, kết quả có thể thiên lệch và không đại diện cho kho tài liệu lớn.

## Kết quả

| Phương pháp | Recall@5 | nDCG@5 | Recall@10 | nDCG@10 |
|---|---:|---:|---:|---:|
| Dense | 0.85 | 0.794 | 0.95 | 0.833 |
| BM25 trong ứng dụng | 0.50 | 0.525 | 0.60 | 0.563 |
| Hybrid RRF, BM25 ứng dụng | 0.55 | 0.591 | 0.75 | 0.667 |
| Hybrid và reranking, BM25 ứng dụng | 0.75 | 0.794 | 0.75 | 0.794 |
| pg_search | 0.50 | 0.465 | 0.55 | 0.484 |
| Hybrid RRF, pg_search | 0.55 | 0.568 | 0.75 | 0.645 |
| Hybrid và reranking, pg_search | 0.80 | 0.825 | 0.80 | 0.825 |

Kết quả từng câu và thời gian nằm trong [evaluation/retrieval_results.json](../../evaluation/retrieval_results.json).

## Thời gian quan sát

Trung bình trên 10 câu, Dense gồm tạo embedding và truy vấn mất 1,179 giây, trung vị 0,119 giây. Lượt đầu gồm tải model vào bộ nhớ. BM25 ứng dụng mất khoảng 0,010 giây. Truy vấn pg_search gồm mở kết nối mất khoảng 0,034 giây. Reranking sau pg_search mất trung bình 5,855 giây mỗi câu.

Các số đo phụ thuộc máy và kích thước tập mẫu. Đây chưa phải phép đo tải đồng thời.

## Nhận định

Dense đạt Recall cao nhất trên bộ mẫu này. Reranking cải thiện nDCG của Hybrid. Hybrid RRF không trọng số làm giảm Recall so với Dense trên bộ này. Nên giữ Dense làm baseline và thử trọng số RRF trên bộ dữ liệu rộng hơn, gồm mã số và thuật ngữ chính xác.

pg_search đã chạy trên ParadeDB riêng ở cổng 5433. Database ban đầu ở cổng 5432 được giữ nguyên. Adapter ứng dụng hỗ trợ `lexical_backend: pg_search` khi `DATABASE_URL` trỏ tới database có extension và index tương ứng. Mặc định hiện dùng `python_bm25`.

## Tái lập

```bash
docker compose up -d --wait
docker compose -f docker-compose.searchbench.yml up -d --wait
.venv/bin/python -m evaluation.copy_searchbench
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4 .venv/bin/python -m evaluation.run_retrieval --parade
```

Model BGE-M3 và BGE Reranker đã được tải và ghim revision trong cấu hình. Các số liệu được thu trên bộ mẫu hiện tại. Cần bổ sung tài liệu khác và câu hỏi được người phụ trách duyệt trước khi đặt ngưỡng nghiệm thu.

## Đánh giá hỏi đáp với Groq

Đã chạy 12 câu qua classifier, pg_search, Dense, RRF, reranking và generator Groq. Kết quả lưu tại [answer_results.json](../../evaluation/answer_results.json).

- 12/12 câu có trạng thái đúng theo nhãn có đáp án hoặc thiếu căn cứ.
- 10/10 câu có đáp án trích được ít nhất một trang nguồn mong đợi.
- 18/18 citation khớp ID, tên tài liệu, trang và đoạn trích trong database. Chi tiết ở [answer_validation.json](../../evaluation/answer_validation.json).

Các phép kiểm tra trên xác nhận nguồn và trạng thái. Chưa có bộ đánh giá tự động đủ tin cậy để kết luận từng phát biểu đều đúng. Khi đọc kết quả, câu q07 có thêm nhận xét về giảm trùng lặp và đa dạng hóa cần phân biệt với phương pháp MMR được nguồn mô tả.

Lượt chạy này trả lời tiếng Việt cho một số câu hỏi tiếng Anh. Sau lượt chạy đã bổ sung mã ngôn ngữ câu hỏi vào prompt và chọn đoạn trích theo mức khớp từ khóa. Một lượt xác minh lại q01 trả lời tiếng Anh và có citation theo trang 4. Cần đánh giá thêm các ngôn ngữ khác.

Tái lập bằng lệnh sau khi hai database đang chạy và đã sao chép dữ liệu mẫu

```bash
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4 .venv/bin/python -m evaluation.run_answers
.venv/bin/python -m evaluation.validate_answers
```

Lệnh hỏi đáp gọi Groq và có thể tiêu thụ quota. Kết quả mới có thể khác do mô hình sinh câu trả lời.

## Cập nhật ở giai đoạn 7

Các số liệu trên thuộc bộ 10 câu ban đầu. Phép đo 36 câu theo từng cặp ngôn ngữ và quyết định bật reranking nằm trong [PHASE7_REPORT.md](PHASE7_REPORT.md).
