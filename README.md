# RAG Platform

Bản triển khai đầu cho hỏi đáp tài liệu với phân quyền Admin/User, sử dụng FastAPI, Groq và PostgreSQL/pgvector.

Đặc tả, tiến độ, báo cáo và hướng dẫn vận hành nằm trong [docs/](docs/README.md).

## Chuẩn bị

Dùng Python 3.11 trở lên và Docker Compose. Chạy từ thư mục dự án

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -e '.[retrieval]'
```

Đặt `GROQ_API_KEY` trong `.env`. Có thể đặt `DATABASE_URL` nếu dùng PostgreSQL khác với cấu hình Compose. Tham khảo `.env.example`.

```bash
docker compose up -d --wait
```

Compose khởi tạo bảng và chỉ mục khi volume PostgreSQL mới được tạo. Với database đã tồn tại, áp dụng migration phù hợp trước khi nạp dữ liệu.

```bash
.venv/bin/python -m app.migrate
# Nếu dùng ParadeDB và pg_search
.venv/bin/python -m app.migrate --pg-search
```

Lệnh dùng `DATABASE_URL` trong `.env`. Chỉ dùng `--pg-search` với máy chủ có extension tương ứng.

## Tài khoản

API cần `JWT_SECRET` tối thiểu 32 ký tự. Lệnh sau thêm một giá trị ngẫu nhiên vào `.env`.

```bash
.venv/bin/python -c "import secrets; print('\nJWT_SECRET=' + secrets.token_hex(32))" >> .env
```

Tạo Admin đầu tiên. Lệnh sẽ hỏi mật khẩu, tối thiểu 12 ký tự.

```bash
.venv/bin/python -m app.auth create-user --username admin --role Admin
```

Các lệnh khác gồm `set-password`, `disable`, `enable` và `unlock`, đều nhận `--username`. Đổi mật khẩu hoặc khóa tài khoản làm token cũ mất hiệu lực ngay. Thời hạn token chỉnh tại `config/auth.yaml`.

Admin cũng quản lý tài khoản qua API `/v1/users`: liệt kê, tạo, đổi role, bật hoặc tắt, mở khóa và đặt lại mật khẩu. Hệ thống luôn giữ ít nhất một Admin đang hoạt động. Người dùng tự đổi mật khẩu qua `POST /v1/auth/change-password`.

Đăng nhập bằng `POST /v1/auth/login` với `{"username":"...","password":"..."}`, rồi gửi `Authorization: Bearer <access_token>` ở mọi API `/v1`. Muốn người chưa đăng nhập hỏi được trên tài liệu public, đặt `GUEST_QUESTIONS=true` trong `.env`; họ nhận câu trả lời không kèm nguồn.

Sai mật khẩu 5 lần liên tiếp vẫn được thử tiếp, lần sai thứ 6 sẽ khóa đăng nhập. Đăng nhập đúng đưa số lần sai về 0. User bị khóa đến khi Admin mở qua API hoặc bằng lệnh `unlock`. Admin tự mở sau 15 phút, hoặc mở ngay bằng `unlock` trên máy chủ. Chỉnh hai giá trị này tại `config/auth.yaml`. Phiên đang đăng nhập không bị ngắt khi tài khoản bị khóa kiểu này. API trả cùng lỗi 401 cho sai mật khẩu, tài khoản không tồn tại và tài khoản bị khóa.

Giới hạn tính theo tài khoản, chưa giới hạn theo địa chỉ IP. Cần đặt thêm ở reverse proxy khi mở ra ngoài mạng nội bộ.

## Nạp PDF mẫu

Lần đầu Docling và BGE có thể tải model về máy. Cần kết nối mạng và dung lượng phù hợp. Có thể đặt `HF_HOME` trỏ tới thư mục cache của dự án.

```bash
.venv/bin/python -m app.ingest data/raw/evaluation/RAG_module.pdf
.venv/bin/python -m app.ingest data/raw/evaluation/RAG_module_vi.pdf
```

Lệnh dùng chung luồng nhập với API, lưu bản gốc và tạo Markdown theo trang khi có vị trí nguồn. Tài liệu trùng hash dùng lại ID hiện có. Markdown được lưu trong `document_pages` và `data/processed/`.

Hai PDF mẫu đã được nạp. OCR mặc định tắt với PDF có lớp văn bản. Với PDF scan, tùy chọn `--ocr` bật OCR và cần model OCR tương thích. BGE-M3 được ghim phiên bản trong `config/retrieval.yaml` và cache tại `.cache/huggingface`.

## Chạy API

```bash
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Đặt `PRELOAD_MODELS=true` trong `.env` để nạp model trước khi nhận yêu cầu. Xem [OPERATIONS.md](docs/OPERATIONS.md) về công suất, chi phí, theo dõi và sao lưu.

Mở [Swagger UI](http://127.0.0.1:8000/docs). Các đầu API hiện có là `GET /health/live`, `GET /health/ready`, `POST /v1/query` và `POST /v1/query/stream`. Gửi JSON `{"question":"Một hệ thống RAG gồm những thành phần nào?"}` tới endpoint query.

User đọc được tài liệu public. Tải lên, xử lý lại và xóa chỉ dành cho Admin. Tài liệu private trả 404 với User.

| Phương thức | Đường dẫn | Chức năng |
|---|---|---|
| POST | `/v1/documents` | Tải PDF, DOCX, MD hoặc TXT qua form `file` và `visibility` (`public` hoặc `private`), tối đa 50 MiB |
| PATCH | `/v1/documents/{id}` | Chuyển sang private ngay với `{"visibility":"private"}` |
| POST | `/v1/documents/{id}/publish-requests` | Tạo yêu cầu chuyển sang public |
| POST | `/v1/documents/{id}/publish-confirmations` | Xác nhận chuyển sang public với `confirmation_id` |
| GET | `/v1/documents` | Liệt kê theo quyền, hỗ trợ `limit`, `offset` và `visibility` |
| GET | `/v1/documents/{id}` | Xem trạng thái xử lý |
| GET | `/v1/documents/{id}/pages` | Đọc Markdown theo trang, có `limit` và `offset` |
| GET | `/v1/documents/{id}/original` | Tải bản gốc |
| POST | `/v1/documents/{id}/retry` | Xử lý lại tài liệu ở trạng thái `failed` |
| POST | `/v1/documents/{id}/delete-requests` | Tạo yêu cầu xác nhận xóa |
| POST | `/v1/documents/{id}/delete-confirmations` | Xóa với JSON `{"confirmation_id":"..."}` |

Ví dụ tải PDF scan với EasyOCR sau khi cài thư viện và chuẩn bị model trong `.cache/easyocr`.

```bash
curl -H "Authorization: Bearer $TOKEN" -F 'visibility=public' -F 'file=@sample.pdf' -F 'ocr=true' -F 'language=vi' -F 'engine=easy' http://127.0.0.1:8000/v1/documents
```

Có thể gửi thêm form `metadata` dưới dạng JSON object, ví dụ `{"category":"manual","language":"vi"}`. Khi nạp trùng nội dung, metadata của bản hiện có được giữ nguyên. Nếu trùng nội dung nhưng khác `visibility`, API trả 409. Với PDF, `page_count` là số trang nguồn. `markdown_page_count` là số phần Markdown đã lưu.

Yêu cầu xóa có hạn theo `config/documents.yaml`. API xóa trực tiếp trả 409. Chỉ Admin đã tạo yêu cầu mới xác nhận được. Upload, xóa và truy cập bị từ chối được ghi vào bảng `audit_log`.

Tài liệu đi qua `queued`, `processing`, `ready` hoặc `failed`. Bản trùng nội dung dùng lại ID. Bản gốc được lưu trong `data/originals/`. Xử lý nền hiện chạy trong tiến trình API. Sau khi dừng tất cả tiến trình API, có thể đánh dấu lượt đang xử lý bị gián đoạn bằng `.venv/bin/python -m app.documents mark-interrupted`, rồi dùng API retry cho từng tài liệu. Dùng `.venv/bin/python -m app.documents resume-queued` để xử lý hàng đợi còn lại.

## Lỗi trả về

Mọi API trả lỗi dạng `{"error":{"code","message","trace_id"}}`. Client dùng `code` để xử lý và map nội dung, dùng `message` khi chưa map. Danh sách mã ở [API_SPEC.md](docs/specs/API_SPEC.md).

## Cấu hình

- `CONFIG_DIR` trong `.env` trỏ tới một thư mục ngoài repo, chứa phần khác mặc định của riêng bản đang chạy. Xem [Cấu hình riêng cho từng bản](#cấu-hình-riêng-cho-từng-bản).
- `config/models.yaml` và `config/prompts/` quản lý model Groq, model dự phòng, prompt và retry. Khi `gpt-oss-120b` hết hạn mức, câu trả lời do `qwen3.8-27b` viết; xem [OPERATIONS.md](docs/OPERATIONS.md#khi-groq-hết-hạn-mức).
- `config/retrieval.yaml` quản lý embedding, chunking, RRF và reranking. Reranking bật mặc định với 20 ứng viên, cần model BGE Reranker (khoảng 2,3 GB). Câu hỏi không phải tiếng Anh được dịch sang tiếng Anh để tìm bằng cả hai câu; đặt `translate_question: false` để tắt. Đặt `rerank_enabled: false` nếu cần giảm bộ nhớ hoặc độ trễ. `RERANK_ENABLED` trong `.env` thay giá trị này cho riêng một máy. Xem [báo cáo giai đoạn 7](docs/reports/PHASE7_REPORT.md).
- `config/verification.yaml` quản lý bước đối chiếu câu trả lời với nguồn. `enabled: false` tắt bước này và cho SSE phát chữ ngay khi mô hình sinh ra.
- `chunk_strategy` chọn `page` hoặc `heading`. Mặc định `page` và trọng số RRF 8:1 được chọn từ phép thử hai PDF mẫu. Xem [báo cáo giai đoạn 4–5](docs/reports/PHASE45_REPORT.md).
- Đổi embedding cần tạo lại vector tương ứng và cập nhật chiều vector trong migration nếu chiều thay đổi.

Để mô tả ảnh tùy chọn, tải mô hình đã cấu hình bằng `.venv/bin/python -m app.prepare_vision`. Sau đó gửi `caption_images=true` khi tải tài liệu hoặc dùng `--caption-images` với CLI. API `GET /v1/documents/{id}/assets` trả mô tả và trang nguồn, còn `GET /v1/documents/{id}/assets/{asset_id}` trả ảnh. Mô tả có thể sai và hiện được lưu riêng khỏi căn cứ hỏi đáp.

API query nhận thêm `filters` với `document_ids` và `metadata` để thu hẹp tìm kiếm. Ví dụ `{"question":"RAG là gì?","filters":{"metadata":{"category":"manual"}}}`.

### Cấu hình riêng cho từng bản

Không sửa `config/` trên máy chủ, vì lần cập nhật sau sẽ xung đột. Tạo thư mục riêng, chỉ ghi phần cần đổi, rồi đặt `CONFIG_DIR` là đường dẫn tuyệt đối của nó:

```text
my-config/
├── retrieval.yaml          context_top_k: 4
└── prompts/rag_answer.md   thay cả prompt cùng tên
```

- Mục không ghi thì giữ mặc định. Danh sách được thay cả, không nối thêm. `RERANK_ENABLED` trong `.env` vẫn được ưu tiên hơn.
- Chỉ thêm mục mới, hoặc xóa bằng `null`, trong `datasets` của `datasets.yaml`, và `prices`, `groq.model_options` của `models.yaml`. Ví dụ bỏ dữ liệu mẫu: `datasets: {sales_demo: null}`.
- Sai tên file, tên mục hoặc kiểu dữ liệu thì API không khởi động. Kiểm tra trước, rồi khởi động lại API để áp dụng:

```bash
.venv/bin/python -m app.config
```

Chạy hai bản trên một máy: xem [MAC.md](deploy/MAC.md#chạy-thêm-một-bản).

## Hỏi dữ liệu dạng bảng

`POST /v1/structured-query` trả lời câu hỏi từ các view được khai báo trong `config/datasets.yaml`. Mặc định chỉ Admin được hỏi. Nạp dữ liệu bán hàng giả lập để dùng thử:

```bash
.venv/bin/python -m app.migrate
.venv/bin/python -m app.load_sample
```

Để dùng dữ liệu thật:

1. Tạo view trong schema `analytics`, chỉ gồm các cột được phép xem.
2. Cấp quyền: `GRANT SELECT ON analytics.<view> TO rag_structured_reader`.
3. Khai báo view, mô tả cột, ghi chú cách tính và `roles` trong `config/datasets.yaml`.

Mô tả cột và kết quả truy vấn được gửi tới Groq. Xem [báo cáo giai đoạn 8](docs/reports/PHASE8_REPORT.md).

## Phạm vi hiện tại

CLI nạp tài liệu public theo mặc định, dùng `--visibility private` cho tài liệu chỉ Admin được đọc. Nội dung private được gửi tới Groq khi Admin hỏi đáp. pgvector dùng HNSW. Mặc định BM25 tính trong ứng dụng trên tập chunk nhỏ.

Để dùng pg_search với bản sao dữ liệu mẫu đã đo, khởi động `docker compose -f docker-compose.searchbench.yml up -d --wait`, đặt `DATABASE_URL=postgresql://rag:rag@localhost:5433/rag` trong `.env` và đổi `lexical_backend` thành `pg_search` trong `config/retrieval.yaml`. Xem [RETRIEVAL_EVALUATION.md](docs/reports/RETRIEVAL_EVALUATION.md) để đọc kết quả so sánh.

Mặc định, mỗi câu trả lời được một mô hình đối chiếu với các đoạn đã trích dẫn trước khi gửi. Phát biểu thiếu căn cứ khiến câu trả lời được viết lại một lần. Nếu vẫn thiếu, API trả `insufficient_evidence`. Vì vậy SSE gửi cả câu trong một `delta` sau khi kiểm tra. Bộ kiểm tra cũng là mô hình ngôn ngữ nên vẫn có thể sai.

Text-to-SQL mới chạy trên dữ liệu mẫu, và bộ câu hỏi đánh giá chưa được người phụ trách duyệt. Cần hoàn thiện và đánh giá trước khi sử dụng như hệ thống đầy đủ theo SPEC.md. Xem [IMPLEMENTATION_STATUS.md](docs/planning/IMPLEMENTATION_STATUS.md) để theo dõi từng giai đoạn.
