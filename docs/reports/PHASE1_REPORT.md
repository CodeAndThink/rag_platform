# Giai đoạn 1 — Khảo sát và lựa chọn nền tảng

## Cập nhật sau khi nạp mẫu

PostgreSQL 16 với pgvector đã khởi động qua Docker Compose. Hai PDF đã được chuyển sang Markdown và tạo embedding BGE-M3 để lưu vào PostgreSQL. Bản tiếng Anh đã ghi dữ liệu trước khi dừng tiến trình ở bước kết thúc. Bản tiếng Việt kết thúc thành công.

OCR mặc định tắt cho PDF có lớp văn bản do lần nạp đầu gặp lỗi checkpoint OCR. Phiên bản BGE-M3 được ghim để dùng lại model trong cache và tránh tải thêm bản khác khi dung lượng đĩa thấp.

Chưa đo Recall@K, nDCG, độ đúng câu trả lời hoặc reranking. Chưa tích hợp chỉ mục pg_search. BM25 hiện tính trong ứng dụng cho tập public nhỏ.

## 1. Kết quả

Đã thu thập hai PDF public vào `data/raw/evaluation/` và lập 12 câu hỏi ban đầu tại [evaluation/phase1_questions.json](../../evaluation/phase1_questions.json). Có 10 câu có đáp án và 2 câu thiếu căn cứ. Đáp án được diễn đạt lại từ các trang được ghi. Người phụ trách nghiệp vụ cần duyệt trước khi dùng làm bộ nghiệm thu.

Hai PDF có 17 trang mỗi bản, có lớp văn bản trích xuất được. Bản tiếng Anh là bài Modular RAG của Gao và cộng sự, bản tiếng Việt có nội dung tương ứng. Trang 4 trình bày indexing, retrieval và generation. Trang 5 giới thiệu sáu mô đun. Trang 6 đề cập BM25 và TF-IDF. Trang 7 mô tả rerank. Trang 10 và 12 trình bày luồng tuyến tính và vòng lặp.

Cả hai bản thuộc cùng một bài nên không đại diện cho hai nguồn kiến thức độc lập. Bộ câu hỏi hiện chủ yếu kiểm tra văn bản và tìm kiếm Việt/Anh. Cần thêm tài liệu khác, bảng, ảnh và PDF scan để đánh giá các trường hợp đó.

| Tệp | SHA-256 |
|---|---|
| RAG_module.pdf | a9e0dbaa7ae4384c0f9213c2515f2a7a06d9ec4f5f5ca5f71b2629ddffce592b |
| RAG_module_vi.pdf | c143ea28e10da58fb51a9cd5cefd6370bd7d72ad9b4fb6a5b324e8ba27e93af0 |

Trang trong bộ câu hỏi là số thứ tự trang PDF bắt đầu từ 1. Mỗi nguồn được liệt kê là một vị trí có thể hỗ trợ đáp án. Khi chấm, chấp nhận một trong hai bản phù hợp và báo riêng kết quả theo ngôn ngữ.

## 2. Môi trường quan sát

Máy có macOS 27.0.1, Python 3.9.6, PostgreSQL client 18.4 và Docker CLI 29.10.1. Có Swift PDFKit để đọc lớp văn bản. Chưa xác nhận PostgreSQL server, Docker daemon, dung lượng RAM khả dụng, GPU hoặc các extension. Chưa gọi Groq và chưa đọc giá trị trong `.env`.

Đề xuất dùng Python 3.11 trở lên trong môi trường dự án riêng. Chọn phiên bản PostgreSQL và image triển khai sau khi xác nhận tương thích pgvector và pg_search.

## 3. Lựa chọn kỹ thuật dự kiến

| Thành phần | Lựa chọn | Trạng thái |
|---|---|---|
| Parser | Docling, xuất Markdown và lưu metadata vị trí, ảnh | Ứng viên cần đo trên hai PDF |
| Embedding | BAAI/bge-m3, dense 1024 chiều, chạy local | Ứng viên cần đo bộ nhớ và chất lượng |
| Reranker | BAAI/bge-reranker-v2-m3 | Ứng viên cần so sánh với RRF |
| Vector | pgvector, thử HNSW và cosine | Chưa chạy trên server |
| BM25 | pg_search của ParadeDB | Cần xác nhận phiên bản và khả năng cài extension |
| Dự phòng lexical | PostgreSQL FTS | Chỉ dùng khi chấp nhận khác biệt thuật toán |
| LLM | Groq 20B cho phân loại, 120B cho trả lời | Kiểm tra khả dụng khi tích hợp |
| Context | Markdown gắn vị trí nguồn, giữ file gốc | Thiết kế đã chốt |

Docling cần được đánh giá khả năng giữ thứ tự đọc của PDF hai cột, bảng, công thức và số trang. Với bản tiếng Việt, kiểm tra dấu và chữ bị ngắt do bố cục. Nếu kết quả parser không giữ đúng vị trí, ghi nhận và chọn cách xử lý theo trang.

BGE-M3 có đầu ra dense 1024 chiều theo model card. Chưa tải hoặc benchmark model. Chỉ chốt kích thước cột vector sau khi chọn model và phiên bản cụ thể.

## 4. Cách đánh giá trong giai đoạn tiếp theo

So sánh Dense, BM25, Hybrid và Hybrid có reranking trên cùng bộ câu hỏi. Ghi Recall@K, nDCG@K, độ đúng citation, độ trễ và kết quả từ chối khi thiếu nguồn. Tách kết quả câu hỏi Việt/Anh và nguồn Việt/Anh. Vì hai bản dịch gần tương đương, theo dõi thêm nhóm nguồn tương đương để tránh đếm trùng.

Bộ câu hỏi hiện là bản nháp nhỏ. Không dùng kết quả của bộ này để kết luận chất lượng tổng thể. Bổ sung câu hỏi diễn đạt khác, bảng, hình và tài liệu nghiệp vụ trước khi chốt ngưỡng.

## 5. Đầu việc còn mở

- Xác nhận tài nguyên máy và môi trường PostgreSQL có extension cần thiết.
- Chạy thử parser, đo embedding và reranker trên tài liệu mẫu ở giai đoạn triển khai.
- Xác nhận cơ chế đăng nhập, giới hạn upload và chính sách lưu dữ liệu.
- Cung cấp schema dữ liệu cấu trúc khi triển khai Text-to-SQL.

Giai đoạn khảo sát tài liệu và lập bộ mẫu đã hoàn thành. Việc chốt hiệu năng và khả năng tương thích vẫn chờ chạy thử trên môi trường thực tế.

## 6. Tham khảo

- [Docling](https://docling-project.github.io/docling/)
- [BGE-M3](https://huggingface.co/BAAI/bge-m3)
- [BGE Reranker v2 M3](https://huggingface.co/BAAI/bge-reranker-v2-m3)
- [pg_search](https://pgxn.org/dist/pg_search/)
