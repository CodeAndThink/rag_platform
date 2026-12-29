# Nhật ký thay đổi

Ghi các thay đổi ảnh hưởng tới người dùng API hoặc người vận hành. Cách ghi và cách tăng version nằm trong [CLAUDE.md](CLAUDE.md).

## [Unreleased]

## [0.9.0] - 2026-12-29

### Added

- `GUEST_ADDRESS_DAILY_LIMIT` trong `.env` giới hạn số câu hỏi mỗi ngày của từng địa chỉ mạng, nằm trong tổng `GUEST_DAILY_LIMIT`. Hết lượt thì API trả mã lỗi mới `GUEST_ADDRESS_LIMIT_REACHED`. Database chỉ lưu mã của địa chỉ, không lưu địa chỉ. Mặc định không đặt. Cần chạy `python -m app.migrate` khi cập nhật.

## [0.8.0] - 2026-12-29

### Added

- `CONFIG_DIR` trong `.env` trỏ tới thư mục ngoài repo chứa cấu hình và prompt riêng của bản đang chạy, nên không cần sửa `config/` trên máy chủ. Cấu hình sai thì API không khởi động; kiểm tra trước bằng `python -m app.config`. Không đặt thì không có gì đổi.
- `POSTGRES_PORT` trong `.env` và `deploy/nginx.guest.conf` để chạy thêm một bản chỉ trả lời khách trên cùng máy. Máy chủ đang chạy cần chuyển `limit_req_status` trong cấu hình nginx vào khối `server` trước khi thêm bản thứ hai.

## [0.7.0] - 2026-12-28

### Changed

- Khi `gpt-oss-20b` hết hạn mức, câu hỏi được dịch bằng `gpt-oss-safeguard-20b` trước rồi mới tới `qwen3.8-27b`, để dành lượt của `qwen3.8-27b` cho câu trả lời.

## [0.6.0] - 2026-12-28

### Added

- `GUEST_QUESTIONS=true` trong `.env` cho người chưa đăng nhập hỏi qua `/v1/query` và `/v1/query/stream`. Họ chỉ nhận câu trả lời từ tài liệu public, không có trích dẫn và không chọn được tài liệu. Mặc định tắt.
- `deploy/nginx.conf` giới hạn tổng số câu hỏi của khách ở 5 câu mỗi phút. Máy chủ đang chạy cần thêm `map ... $guest` và hai dòng `rag_guests` vào cấu hình hiện có rồi nạp lại nginx; không chép đè, vì sẽ mất phần HTTPS do certbot thêm.
- `GUEST_DAILY_LIMIT` trong `.env` giới hạn tổng số câu hỏi mỗi ngày của khách, mặc định 50, tính theo giờ Việt Nam. Hết lượt thì API trả mã lỗi mới `GUEST_LIMIT_REACHED`. Cần chạy `python -m app.migrate` khi cập nhật.

## [0.5.0] - 2026-12-25

### Changed

- Tài liệu được chia ở cuối đoạn văn, câu hoặc hàng của bảng thay vì đúng số ký tự, nên đoạn trích không còn bị cắt giữa từ. `chunk_chars` và `parent_chars` giờ là độ dài tối đa. Chỉ áp dụng cho tài liệu nạp từ bản này; tài liệu cũ giữ cách chia cũ cho đến khi xóa và nạp lại.

## [0.4.1] - 2026-12-25

### Fixed

- Câu trả lời không còn hiện ký tự `\n` ở chỗ xuống dòng khi mô hình ghi sai ký tự này.

## [0.4.0] - 2026-12-25

### Added

- Câu hỏi không phải tiếng Anh được tìm bằng cả câu gốc và bản dịch tiếng Anh, để ít bỏ sót tài liệu tiếng Anh hơn. Mỗi câu như vậy thêm một lần gọi Groq, khoảng 0,6 giây. Có model dịch dự phòng; cả hai model đều lỗi thì tìm như trước. Tắt bằng `translate_question` trong `config/retrieval.yaml`.

## [0.3.0] - 2026-12-25

### Changed

- Reranking đọc 20 đoạn thay vì 10, để câu hỏi tiếng Việt trên tài liệu tiếng Anh ít bị bỏ sót hơn. Trên Apple M1, mỗi câu chậm thêm khoảng 2 giây, và khi 8 người hỏi cùng lúc thì chờ khoảng 33 giây thay vì 16 giây. Chỉnh bằng `rerank_top_k` trong `config/retrieval.yaml`.

## [0.2.0] - 2026-12-23

### Added

- `CORS_ORIGINS` trong `.env` khai báo các địa chỉ web được gọi API từ trình duyệt. Để trống thì không cho địa chỉ nào.
- API danh sách tài liệu và tài khoản trả tổng số trong header `X-Total-Count`.
- `GET /v1/auth/me` trả thông tin tài khoản đang đăng nhập.
- `RERANK_ENABLED` trong `.env` bật hoặc tắt reranking cho riêng một máy.
- Cấu hình nginx, systemd và hướng dẫn cài đặt máy chủ trong `deploy/`.

### Changed

- Reranking dành 2 suất cho đoạn khớp từ khóa tốt nhất, để câu hỏi có tên riêng không bị bỏ sót. Chỉnh bằng `rerank_lexical_slots` trong `config/retrieval.yaml`.
- Tài liệu OpenAPI lấy số version từ `pyproject.toml`.

### Fixed

- Các đoạn xếp hạng cao không còn bị phần còn lại của trang đẩy ra khỏi ngữ cảnh gửi cho mô hình.
- Câu trả lời không còn lẫn ID nguồn.
- Câu trả lời từ dữ liệu bảng viết số theo kiểu của ngôn ngữ trả lời.
- Text-to-SQL cho phép ghép chữ để tạo nhãn, tối đa 4 cột.

## [0.1.0] - 2026-12-22

Bản đầu tiên: nạp và hỏi đáp tài liệu có trích dẫn nguồn, tài khoản với quyền Admin/User, hỏi dữ liệu dạng bảng.
