# Lịch triển khai RAG Platform

Tham chiếu [SPEC.md](../specs/SPEC.md), [API_SPEC.md](../specs/API_SPEC.md) và [TESTING_SPEC.md](../specs/TESTING_SPEC.md). Trạng thái thực tế được cập nhật tại [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

## 1. Giả định lập lịch

Ước lượng cho một kỹ sư backend làm toàn thời gian, có dữ liệu mẫu và môi trường PostgreSQL sẵn sàng. Một tuần tương đương 5 ngày làm việc. Thời gian tải model, duyệt dữ liệu và cấp tài khoản có thể làm thay đổi lịch. Tổng dự kiến 8–10 tuần, gồm thời gian đánh giá và sửa lỗi.

## 2. Lịch theo thành phần

| Giai đoạn | Thời gian | Thành phần và đầu ra | Phụ thuộc |
|---|---|---|---|
| 1 | Tuần 1 | Chốt cấu hình môi trường, tài liệu mẫu, model embedding, parser, BM25 và bộ câu hỏi chuẩn ban đầu | Dữ liệu mẫu |
| 2 | Tuần 2 | Khung FastAPI, cấu hình tập trung, schema API, health, trace và tích hợp Groq | 1 |
| 3 | Tuần 3 | Schema PostgreSQL, lưu bản gốc, metadata, trạng thái ingest và chuyển Markdown cho PDF, DOCX, MD | 2 |
| 4 | Tuần 4 | OCR và mô tả ảnh khi cần, chunking giữ vị trí nguồn, embedding và lập chỉ mục pgvector/BM25 | 3 |
| 5 | Tuần 5 | Dense và BM25, RRF, metadata filters, classifier và sinh câu trả lời kèm citation | 4 |
| 6 | Tuần 6 | API hỏi đáp và SSE, quản lý vòng đời tài liệu, xác nhận xóa, hành vi theo role và chính sách retry | 2, 5 |
| 7 | Tuần 7 | Reranking đa ngôn ngữ, đánh giá các cặp ngôn ngữ, xác minh căn cứ câu trả lời | 5, 6 |
| 8 | Tuần 8 | Text-to-SQL trên dataset được duyệt, kết quả có nguồn và bộ mẫu đối chiếu | 2, dữ liệu cấu trúc |
| 9 | Tuần 9–10 | Đánh giá toàn hệ thống, sửa lỗi, đo độ trễ, chi phí, tài liệu vận hành và nghiệm thu | Các giai đoạn trước |

Tuần 8 có thể chuyển sang giai đoạn sau nếu chưa có dataset cấu trúc. Khi đó có thể nghiệm thu phần hỏi đáp tài liệu trước.

## 3. Mốc hoàn thành

### M1 — Khung chạy được

FastAPI khởi động với cấu hình môi trường, trả health và nhận diện lỗi Groq theo API_SPEC. Model và prompt thay đổi được từ cấu hình.

### M2 — Tài liệu sẵn sàng truy vấn

Upload đưa tài liệu qua các trạng thái queued, processing, ready hoặc failed. Markdown, ảnh, chunk và chỉ mục có liên kết về nguồn. Xử lý lại không tạo bản sao ngoài ý muốn.

### M3 — Hỏi đáp hoàn chỉnh

Query thường và SSE trả câu trả lời có nguồn hoặc trạng thái thiếu căn cứ. Kết quả tuân theo phạm vi tài liệu của role. Retry tool tối đa 5 lần và retry lời gọi LLM tối đa 3 lần sau lần đầu.

### M4 — Đánh giá và mở rộng

So sánh Dense, BM25, Hybrid và reranking trên cùng bộ chuẩn. Đánh giá đa ngôn ngữ và Text-to-SQL nếu có dữ liệu phù hợp. Ghi lại cấu hình và kết quả để tái lập.

## 4. Công việc xuyên suốt

- Xây bộ câu hỏi chuẩn cùng tài liệu mẫu từ tuần 1. Bổ sung mẫu sau mỗi giai đoạn.
- Ghi phiên bản model, prompt, chunking và index trong báo cáo đánh giá.
- Theo dõi Recall@K, nDCG@K, độ đúng citation, mức độ có căn cứ, độ trễ và token.
- Đo baseline trước khi chốt ngưỡng chất lượng và thông số retrieval.
- Cập nhật đặc tả khi có quyết định thay đổi.

## 5. Các quyết định có thể ảnh hưởng lịch

- Model embedding và reranker cần tài nguyên máy phù hợp. BGE-M3 và BGE Reranker v2 M3 là ứng viên đánh giá.
- BM25 phụ thuộc extension khả dụng trên PostgreSQL mục tiêu.
- PDF scan và bảng phức tạp có thể cần thêm thời gian cho OCR và đối chiếu trang.
- Text-to-SQL cần schema, mô tả nghiệp vụ và kết quả mẫu từ chủ dữ liệu.
- Quy mô tài liệu và số người dùng đồng thời ảnh hưởng thời gian đo hiệu năng.

## 6. Theo dõi tiến độ

Giai đoạn 1 đã hoàn thành khảo sát hai PDF và bộ câu hỏi ban đầu. Các lựa chọn công nghệ là ứng viên cho đến khi đo trên môi trường thực tế. Xem [PHASE1_REPORT.md](../reports/PHASE1_REPORT.md) để biết các mục còn mở.

Mỗi giai đoạn ghi trạng thái chưa bắt đầu, đang làm, hoàn thành hoặc bị chặn. Khi hoàn thành, ghi đầu ra, kết quả đánh giá và các vấn đề còn mở. Điều chỉnh ngày dự kiến theo tiến độ thực tế.

Lịch theo tuần là ước lượng ban đầu. Xem [bảng tiến độ](IMPLEMENTATION_STATUS.md) để biết phần đã chạy và phần còn thiếu.
