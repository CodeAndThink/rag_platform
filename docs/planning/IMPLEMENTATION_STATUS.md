# Tiến độ triển khai

Theo thứ tự trong [lịch triển khai](IMPLEMENTATION_SCHEDULE.md). Các trạng thái dưới đây dựa trên kết quả chạy trong môi trường dự án.

| Giai đoạn | Trạng thái | Kết quả và phần còn lại |
|---|---|---|
| 1 | Hoàn thành khảo sát mẫu | Hai PDF cùng nội dung Việt/Anh và bộ 12 câu hỏi. Cần thêm dữ liệu độc lập để nghiệm thu rộng hơn. |
| 2 | Đã chạy | FastAPI, cấu hình model và prompt, health, Groq và ghi thời gian xử lý. |
| 3 | Hoàn thành | PostgreSQL lưu metadata, trạng thái và Markdown theo trang. Bản gốc được lưu riêng theo cơ sở dữ liệu. API và CLI dùng chung luồng nhập PDF, DOCX, MD, TXT. Đã kiểm tra tải lại bản gốc, đọc Markdown, nhập trùng và thử lại khi lỗi. |
| 4 | Đã chạy trên public | Đoạn cha–con, embedding, pgvector, BM25 và OCR đã chạy. Mô tả ảnh tùy chọn đã được thử, lưu riêng vì có thể sai. |
| 5 | Đã chạy trên public | Dense, BM25, RRF có trọng số, lọc metadata, phân loại và câu trả lời kèm nguồn đã được kiểm tra. Xem [báo cáo giai đoạn 4–5](../reports/PHASE45_REPORT.md). |
| 6 | Hoàn thành | Query, SSE theo từng phần, retry LLM, xóa có xác nhận, tài khoản nội bộ, khóa sau nhiều lần đăng nhập sai, phân quyền Admin/User, tài liệu private, API quản lý tài khoản, đổi chế độ hiển thị, khung lỗi thống nhất và audit log đã chạy. Retry tool có ở giai đoạn 8. Xem [báo cáo](../reports/PHASE6_REPORT.md). |
| 7 | Hoàn thành trên mẫu | Reranking bật mặc định, đo theo cặp ngôn ngữ, câu trả lời được đối chiếu với nguồn trước khi gửi. Bộ câu hỏi chờ người phụ trách duyệt. Xem [báo cáo](../reports/PHASE7_REPORT.md). |
| 8 | Hoàn thành trên dữ liệu giả lập | Text-to-SQL chỉ đọc với view được khai báo, phân quyền theo dataset, model dự phòng khi hết lượt. Chờ dataset thật. Xem [báo cáo](../reports/PHASE8_REPORT.md). |
| 9 | Đạt phần kỹ thuật, chờ nghiệm thu nghiệp vụ | Đã đo tải đồng thời, chi phí, thử khôi phục sao lưu và viết [tài liệu vận hành](../OPERATIONS.md). Xem [báo cáo](../reports/PHASE9_REPORT.md). |

## Bằng chứng chạy

- 127 kiểm thử tự động đạt bằng `.venv/bin/python -m unittest discover -s tests -q`.
- [Phân quyền](../../evaluation/phase6_access_results.json) đạt 53/53 kiểm tra trên PostgreSQL thật, gồm việc User không nhận nội dung private.
- [Vòng đời tài liệu](../../evaluation/document_lifecycle_results.json) ghi nhận PDF, MD và DOCX chuyển sang `ready`, bản gốc và metadata khớp, có Markdown, dùng lại ID khi trùng. Một lượt lỗi mô phỏng chuyển sang `failed` và xử lý lại thành công. Các tài liệu thử đã được dọn sau phép thử.
- Hai PDF public hiện có bản gốc và 17 trang Markdown mỗi bản trong cơ sở dữ liệu. Đã bổ sung dữ liệu từ các bản lưu trước đó mà không tạo lại embedding.
- [Kết quả hỏi đáp](../../evaluation/answer_results.json) và [tổng hợp](../../evaluation/run_summary.json) ghi 10 câu trả lời, 2 câu thiếu căn cứ, không có lỗi trong lượt đã lưu. Trung vị khoảng 9,39 giây, p95 khoảng 18,39 giây. Đây là lượt đo cũ, trước giai đoạn 7. Số liệu mới nằm trong báo cáo giai đoạn 7 và 9.
- [Đánh giá chi tiết](../reports/PROGRESS_VALIDATION.md) gồm OCR, tìm kiếm và đánh giá căn cứ tự động.

## Chạy lại

```bash
.venv/bin/python -m app.migrate
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4 .venv/bin/python -m evaluation.check_document_lifecycle
.venv/bin/python -m evaluation.summarize
```

Phép thử vòng đời tạo rồi xóa tài liệu thử riêng. Phép thử hỏi đáp và bộ chấm cần Groq, có thể phát sinh chi phí. Xem [README.md](../../README.md) để chuẩn bị môi trường.
