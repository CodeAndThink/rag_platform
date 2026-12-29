# RAG Platform API — Endpoint Specification

**Trạng thái:** thiết kế mục tiêu. Phần đã chạy nằm ở cuối tài liệu, gồm các điểm khác với thiết kế.  
**Base path:** `/v1` · **Content-Type:** `application/json` (upload dùng `multipart/form-data`).  
**Auth:** Bearer token; role lấy từ identity đã xác thực, không nhận role từ request body.  
**Hội thoại:** stateless; không nhận hoặc lưu chat history.

## Quy ước chung

- Mọi request có thể gửi `X-Request-ID`; server tạo `trace_id` nếu thiếu và trả trong response/header.
- Mọi lỗi dùng cùng một khung, kể cả sự kiện `error` của SSE. `code` là hợp đồng để client rẽ nhánh và map nội dung hiển thị. `message` là câu dự phòng, có thể thay đổi nên client không so chuỗi. `retry_after_seconds` và `fields` chỉ có khi phù hợp:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Dữ liệu gửi lên không hợp lệ.",
    "trace_id": "...",
    "fields": [{"field": "question", "code": "missing", "message": "Field required"}]
  }
}
```

- Lỗi `VALIDATION_ERROR` không trả lại giá trị client đã gửi.
- Không trả upstream body thô, API key, prompt nội bộ, SQL chi tiết hay sự tồn tại của tài liệu private cho User.
- `question` tối đa 512 token theo tokenizer đã chọn; vượt mức trả `413 QUESTION_TOO_LONG` trước khi gọi LLM.
- LLM dùng output tối đa 512 token và temperature `0.2` theo cấu hình.
- Metadata filters do server kiểm tra allowlist. User không thể nâng quyền bằng `document_ids`, metadata hay tham số gửi lên.
- Nội dung private được phép gửi tới Groq khi tạo câu trả lời cho Admin. User chỉ nhận kết quả dựa trên tài liệu public.
- Markdown là định dạng trung gian cho tài liệu phi cấu trúc. Citation giữ tên tài liệu, trang nếu có và đoạn trích từ nguồn. Ảnh được lưu với asset ID và mô tả gắn nguồn gốc.
- Retry phía server: lời gọi LLM tối đa **3 lần thử lại** sau lần gọi đầu; tool do LLM gọi tối đa **5 lần thử lại** sau lần thực thi đầu. Chỉ retry lỗi tạm thời, dùng backoff tăng dần + jitter và tôn trọng `Retry-After`; mọi retry chịu giới hạn tổng thời gian.

## Endpoint

| Method | Path | Role | Mục đích |
|---|---|---|---|
| GET | `/health/live` | Public/infra | Liveness |
| GET | `/health/ready` | Public/infra | Readiness DB/config |
| POST | `/v1/query` | User, Admin, khách khi bật `GUEST_QUESTIONS` | Hỏi đáp RAG; hybrid dense + BM25, rerank và kiểm tra căn cứ |
| POST | `/v1/query/stream` | User, Admin, khách khi bật `GUEST_QUESTIONS` | Hỏi đáp SSE |
| GET | `/v1/datasets` | User, Admin | Liệt kê bộ dữ liệu được hỏi theo role |
| POST | `/v1/structured-query` | User, Admin* | Hỏi dữ liệu cấu trúc qua Text-to-SQL có kiểm soát |
| POST | `/v1/documents` | Admin | Upload và ingest tài liệu |
| GET | `/v1/documents` | User, Admin | Liệt kê tài liệu theo quyền |
| GET | `/v1/documents/{document_id}` | User, Admin | Xem metadata tài liệu theo quyền |
| POST | `/v1/documents/{document_id}/delete-requests` | Admin | Tạo yêu cầu xác nhận xóa |
| POST | `/v1/documents/{document_id}/delete-confirmations` | Admin | Xác nhận xóa một lần |

`*` Quyền trên dữ liệu cấu trúc phải được xác định độc lập theo dataset/schema/row policy; không mặc định User được xem mọi dữ liệu cấu trúc.

### `GET /health/live`

Trả `200 {"status":"alive"}` nếu tiến trình hoạt động. Không phụ thuộc Groq hoặc DB.

### `GET /health/ready`

Trả `200 {"status":"ready","dependencies":{"postgres":"ok","groq_config":"present"}}`; nếu dependency bắt buộc chưa sẵn sàng trả `503 SERVICE_NOT_READY`. Không hiển thị secret hoặc chi tiết hệ thống nhạy cảm.

### `POST /v1/query`

Request:

```json
{
  "question": "Theo quy định, thời hạn là bao lâu?",
  "filters": {
    "document_ids": [],
    "document_types": [],
    "metadata": {}
  }
}
```

`filters` tùy chọn. Server áp dụng RBAC/visibility trước Dense + BM25, RRF và reranking. Filter không hợp lệ trả `422 VALIDATION_ERROR`.

Response `200`:

```json
{
  "status": "answered",
  "answer": "...",
  "citations": [
    {
      "document_id": "doc_123",
      "document_name": "Quy định.pdf",
      "page": 12,
      "excerpt": "Đoạn được trích...",
      "chunk_id": "chunk_456"
    }
  ],
  "trace_id": "..."
}
```

Khi nguồn không đủ, vẫn trả `200` với `status: "insufficient_evidence"`, lời xin lỗi/nguyên nhân chung (tiếng Việt cho câu hỏi tiếng Việt hoặc chưa rõ ngôn ngữ, tiếng Anh cho ngôn ngữ khác) và `citations: []`. Câu trả lời vẫn có phát biểu thiếu căn cứ sau một lần viết lại cũng trả trạng thái này. Không tiết lộ private document có tồn tại hay không.

### `POST /v1/query/stream`

Cùng request với `/query`, response `Content-Type: text/event-stream`. Event của bản hiện tại:

```text
event: meta
data: {"trace_id":"..."}

event: delta
data: {"text":"Theo tài liệu..."}

event: answer
data: {"text":"Toàn bộ câu trả lời"}

event: citations
data: {"items":[...]}

event: done
data: {"status":"answered"}
```

Mặc định (`enabled: true` trong `config/verification.yaml`), câu trả lời được đối chiếu với nguồn trước, rồi gửi trong một `delta`. Khi tắt xác minh, `delta` được phát dần theo mô hình và có thể không xuất hiện nếu mô hình trả JSON theo thứ tự khác. Dùng `answer` làm kết quả cuối để tránh lặp nội dung. Nếu bộ kiểm tra không cho kết quả hợp lệ, API trả `UPSTREAM_BAD_RESPONSE` và không gửi nội dung chưa kiểm tra. Lỗi sau khi bắt đầu stream phát `event: error` rồi đóng stream. ID nguồn được đối chiếu với context trước khi phát `delta`; trích dẫn được trả cuối luồng. Client ngắt kết nối sẽ hủy tác vụ đang chạy.

### `GET /v1/datasets`

Liệt kê bộ dữ liệu mà role hiện tại được hỏi: `[{"name":"sales_demo","description":"...","as_of":"2025-12-31"}]`.

### `POST /v1/structured-query`

Hỏi dữ liệu trong các view khai báo ở `config/datasets.yaml`. Backend không nhận SQL từ client và không trả SQL về.

```json
{"question": "Doanh thu theo từng quý trong năm 2025 là bao nhiêu?", "dataset": "sales_demo"}
```

Response `200`:

```json
{
  "status": "answered",
  "answer": "...",
  "sources": [
    {
      "dataset": "sales_demo",
      "description": "Bán hàng (dữ liệu mẫu giả lập)",
      "as_of": "2025-12-31",
      "queried_at": "2026-12-22T03:00:00+00:00",
      "conditions": ["Trạng thái = completed", "Ngày đặt >= 2025-01-01"],
      "result_excerpt": "quarter: 2025-01-01; revenue: 7859900000\n...",
      "row_count": 4,
      "truncated": false
    }
  ],
  "trace_id": "..."
}
```

- `status` là `answered`, `insufficient_evidence` hoặc `needs_clarification`. Với `needs_clarification`, `answer` là câu hỏi cần người dùng trả lời, client gửi lại câu hỏi đầy đủ hơn.
- `result_excerpt` có tối đa 10 dòng. `truncated` là `true` khi còn dòng không hiển thị.
- Dataset không tồn tại và dataset không được phép đọc đều trả `404 RESOURCE_NOT_FOUND` với cùng nội dung.
- View chưa được tạo trên máy chủ trả `503 SERVICE_NOT_READY`. Truy vấn quá thời gian trả `504 UPSTREAM_TIMEOUT`.

SQL do model đề xuất được kiểm tra trên cây cú pháp, so với câu hỏi, rồi chạy bằng role chỉ đọc trong transaction chỉ đọc, có giới hạn thời gian và số dòng.

### `POST /v1/documents`

Multipart fields: `file` (bắt buộc), `document_name` (tùy chọn), `visibility` (`public|private`, bắt buộc), `metadata` (JSON tùy chọn). Admin-only.

Trả `202`:

```json
{"document_id":"doc_123","status":"queued","trace_id":"..."}
```

Tệp không hỗ trợ trả `415 UNSUPPORTED_MEDIA_TYPE`; kích thước vượt cấu hình trả `413 UPLOAD_TOO_LARGE`.

### `GET /v1/documents`

Query params: `page`, `page_size`, `visibility`, `document_type`. User chỉ nhận public; Admin có thể lọc public/private. Trả danh sách phân trang; filter không được làm lộ tài liệu ngoài quyền.

### `GET /v1/documents/{document_id}`

Trả metadata tài liệu. User yêu cầu private nhận `404 RESOURCE_NOT_FOUND` để không làm lộ sự tồn tại; Admin không bị hạn chế theo visibility.

### Xóa tài liệu có xác nhận

`POST /v1/documents/{document_id}/delete-requests` tạo yêu cầu xóa, trả `202`:

```json
{"confirmation_id":"...","document_id":"doc_123","expires_at":"...","trace_id":"..."}
```

`POST /v1/documents/{document_id}/delete-confirmations` body:

```json
{"confirmation_id":"..."}
```

Xác nhận phải thuộc Admin hiện tại, đúng document, chưa hết hạn và chưa dùng. Thành công `200 {"status":"deleted","document_id":"doc_123","trace_id":"..."}`. Ghi audit log. Yêu cầu sai/hết hạn/đã dùng trả `409 DELETE_CONFIRMATION_INVALID`.

## Mã lỗi API

Danh sách này khớp với `app/errors.py`, có kiểm thử tự động đối chiếu.

| HTTP | `code` | Nội dung mặc định |
|---:|---|---|
| 400 | `BAD_REQUEST` | Yêu cầu không đúng cú pháp. |
| 401 | `UNAUTHENTICATED` | Vui lòng đăng nhập để tiếp tục. |
| 401 | `INVALID_CREDENTIALS` | Sai thông tin đăng nhập hoặc tài khoản đang bị khóa. |
| 403 | `FORBIDDEN` | Bạn không có quyền thực hiện thao tác này. |
| 404 | `RESOURCE_NOT_FOUND` | Không tìm thấy nội dung yêu cầu. |
| 405 | `METHOD_NOT_ALLOWED` | Phương thức không được hỗ trợ. |
| 409 | `DOCUMENT_PROCESSING` | Tài liệu đang được xử lý, vui lòng thử lại sau. |
| 409 | `DOCUMENT_NOT_RETRYABLE` | Chỉ xử lý lại được tài liệu đã thất bại và còn bản gốc. |
| 409 | `USERNAME_TAKEN` | Tên đăng nhập đã tồn tại. |
| 409 | `LAST_ADMIN` | Hệ thống cần ít nhất một Admin đang hoạt động. |
| 409 | `PUBLISH_CONFIRMATION_REQUIRED` | Chuyển tài liệu sang public cần tạo yêu cầu rồi xác nhận. |
| 409 | `PUBLISH_CONFIRMATION_INVALID` | Xác nhận chuyển sang public không hợp lệ, đã hết hạn hoặc đã dùng. |
| 409 | `DOCUMENT_ALREADY_PUBLIC` | Tài liệu đã ở chế độ public. |
| 409 | `DELETE_CONFIRMATION_REQUIRED` | Cần tạo yêu cầu xóa rồi xác nhận. |
| 409 | `DELETE_CONFIRMATION_INVALID` | Xác nhận xóa không hợp lệ, đã hết hạn hoặc đã dùng. |
| 409 | `VISIBILITY_CONFLICT` | Nội dung này đã tồn tại với chế độ hiển thị khác. |
| 413 | `QUESTION_TOO_LONG` | Câu hỏi vượt giới hạn 512 token. |
| 413 | `UPLOAD_TOO_LARGE` | Tệp vượt giới hạn 50 MiB. |
| 413 | `MODEL_INPUT_TOO_LARGE` | Nội dung gửi tới mô hình quá lớn, vui lòng thu hẹp câu hỏi. |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | Chỉ hỗ trợ PDF, DOCX, MD và TXT. |
| 422 | `VALIDATION_ERROR` | Dữ liệu gửi lên không hợp lệ. |
| 429 | `RATE_LIMITED` | Yêu cầu đang vượt giới hạn, vui lòng thử lại sau. |
| 429 | `GUEST_LIMIT_REACHED` | Hôm nay đã hết lượt hỏi cho khách. Vui lòng đăng nhập để hỏi tiếp. |
| 429 | `GUEST_ADDRESS_LIMIT_REACHED` | Hôm nay mạng của bạn đã hết lượt hỏi cho khách. Vui lòng đăng nhập để hỏi tiếp. |
| 500 | `INTERNAL_ERROR` | Hệ thống gặp lỗi, vui lòng thử lại sau. |
| 502 | `UPSTREAM_BAD_RESPONSE` | Mô hình trả về kết quả không hợp lệ, vui lòng thử lại. |
| 502 | `UPSTREAM_ERROR` | Dịch vụ mô hình gặp lỗi, vui lòng thử lại sau. |
| 503 | `MODEL_UNAVAILABLE` | Mô hình tạm thời không sẵn sàng, vui lòng thử lại sau. |
| 503 | `MODEL_CAPACITY_EXCEEDED` | Mô hình đang quá tải, vui lòng thử lại sau. |
| 503 | `MODEL_CONFIGURATION_ERROR` | Mô hình chưa được cấu hình đúng, vui lòng báo quản trị viên. |
| 503 | `AUTH_NOT_CONFIGURED` | Đăng nhập chưa được cấu hình, vui lòng báo quản trị viên. |
| 503 | `SERVICE_NOT_READY` | Hệ thống chưa sẵn sàng, vui lòng thử lại sau. |
| 504 | `UPSTREAM_TIMEOUT` | Hệ thống phản hồi quá lâu, vui lòng thử lại. |

## Ánh xạ lỗi Groq → lỗi API RAG

Giữ `upstream_status`, `upstream_code` và `trace_id` trong log nội bộ; client nhận mã ổn định của RAG. Không trả message thô từ provider vì có thể chứa chi tiết triển khai. Lỗi model từ cấu hình sai được log/alert; không retry vô hạn.

| Groq HTTP / mã upstream | Cách xử lý phía RAG | HTTP / mã API đề xuất |
|---|---|---|
| `400` / `invalid_request_error` | Lỗi payload/model params do cấu hình hoặc adapter; không retry tự động; báo lỗi chung | `502 UPSTREAM_BAD_RESPONSE` (triển khai), log chi tiết |
| `401` | API key Groq thiếu/không hợp lệ; không retry; alert vận hành | `503 MODEL_CONFIGURATION_ERROR` |
| `403` | Quyền project/organization/model bị chặn hoặc thiếu quyền; không retry | `503 MODEL_CONFIGURATION_ERROR` |
| `404` / `model_not_found`, `model_decommissioned` | Model ID sai/ngừng hoạt động; không retry cùng cấu hình | `503 MODEL_CONFIGURATION_ERROR` |
| `413` | Request upstream quá lớn; rút context hoặc cấu hình giới hạn; không retry nguyên request | `413 MODEL_INPUT_TOO_LARGE` |
| `422` | Payload đúng cú pháp nhưng không xử lý được; kiểm tra request/params; không retry nguyên request | `502 UPSTREAM_BAD_RESPONSE` |
| `429` | Rate limit: dùng `Retry-After` nếu có, exponential backoff + jitter; tối đa 3 lần thử lại tổng cộng cho API call. Nếu hết ngân sách thì trả lỗi có thể retry | `429 RATE_LIMITED`, kèm `retry_after_seconds` nếu xác định được |
| `498` | Flex tier capacity exhausted; thử lại với backoff và tối đa 3 lần thử lại | `503 MODEL_CAPACITY_EXCEEDED`, `Retry-After` nếu có |
| `499` | Request bị caller hủy; hủy xử lý phía server, không biến thành lỗi nghiệp vụ nếu client đã ngắt | Không trả response; ghi metric/log cancellation |
| `500`, `502`, `503` | Lỗi upstream tạm thời; tối đa 3 lần thử lại với backoff/jitter; sau đó có thể dùng fallback nếu được cấu hình | `503 MODEL_UNAVAILABLE` |
| timeout/kết nối lỗi | Tối đa 3 lần thử lại nếu request chưa tạo output stream; nếu stream đã bắt đầu thì phát SSE error và đóng | `504 UPSTREAM_TIMEOUT` |
| lỗi không nhận diện | Fail closed, ghi status/code upstream; không để lộ body | `502 UPSTREAM_ERROR` |

Với SSE, nếu upstream lỗi trước event đầu tiên có thể trả HTTP tương ứng; sau khi headers/event đã gửi thì phát `event: error` chứa mã API RAG và đóng stream. Không thể đổi HTTP status sau khi stream bắt đầu.

### Ngữ nghĩa số lần retry

“Tối đa 3 lần” và “tối đa 5 lần” là số lần thử lại **sau lần gọi đầu tiên**: tối đa 4 lần gọi LLM và 6 lần thực thi tool do LLM gọi. Giới hạn 3 áp dụng cho lời gọi LLM, không mặc định cho mọi API. Một lời gọi LLM không được nhân retry lồng nhau giữa gateway và adapter; phải có retry budget chung. Không retry lỗi 400/401/403/404/413/422 do request/quyền/cấu hình. Với tool có thao tác ghi/xóa, chỉ retry khi có idempotency key hoặc bảo đảm idempotent.

### Xử lý giới hạn Groq

Groq rate limits gắn theo organization và có thể được tùy chỉnh theo project. Không mã hóa các con số trong bảng giới hạn tài khoản vào API contract; cấu hình thực tế có thể thay đổi. Tôn trọng response headers như `retry-after`, `x-ratelimit-remaining-requests`, `x-ratelimit-remaining-tokens`, reset headers. Có thể giới hạn concurrency và xếp hàng ở backend để tránh dồn request. `429` không đồng nghĩa tất cả quota giống nhau: giới hạn RPM/RPD/TPM/TPD hoặc ITPM/OTPM có thể là nguyên nhân.

## Tham chiếu Groq

- [Organization Limits](https://console.groq.com/settings/limits) — trang giới hạn tổ chức; một số giá trị chỉ tải khi đăng nhập, nên cần kiểm tra trong Console của tổ chức triển khai.
- [Groq API Error Codes and Responses](https://console.groq.com/docs/errors) — HTTP errors, custom `498`/`499` và cấu trúc lỗi.
- [Groq Rate Limits](https://console.groq.com/docs/rate-limits) — loại giới hạn, headers và xử lý `429`.
- [Groq Projects](https://console.groq.com/docs/projects) — giới hạn project và quan hệ với giới hạn organization.

Các bảng giới hạn thay đổi theo tổ chức, project, model và gói dịch vụ; API không cam kết một RPM/TPM cố định. Trước deploy cần đối chiếu giá trị đang hiển thị trong Groq Console của project dùng thực tế.
# Trạng thái triển khai API hiện tại

Các hợp đồng trong tài liệu mô tả thiết kế mục tiêu. Bản chạy hiện có `GET /health/live`, `GET /health/ready`, `POST /v1/query`, `POST /v1/query/stream` `POST /v1/auth/login` và nhóm `/v1/documents`. Mọi API `/v1` trừ đăng nhập cần Bearer token; hai API `/v1/query` có ngoại lệ ở mục Hỏi khi chưa đăng nhập. User gọi thao tác quản trị nhận 403, đọc tài liệu private nhận 404.

| Phương thức | Đường dẫn | Kết quả hiện tại |
|---|---|---|
| POST | `/v1/auth/login` | Nhận `username`, `password`; trả `access_token`, `token_type`, `expires_in`, `role` |
| POST | `/v1/auth/change-password` | Nhận `current_password`, `new_password`; token cũ mất hiệu lực, trả token mới |
| GET | `/v1/auth/me` | Trả `id`, `username`, `role` hiện tại của người đang đăng nhập |
| GET | `/v1/users` | Admin. Danh sách tài khoản, có `limit`, `offset`; header `X-Total-Count` là tổng số |
| POST | `/v1/users` | Admin. Nhận `username`, `password`, `role`; trả 201 |
| PATCH | `/v1/users/{id}` | Admin. Nhận `role` hoặc `active`; không cho bỏ Admin đang hoạt động cuối cùng |
| POST | `/v1/users/{id}/unlock` | Admin. Mở khóa sau nhiều lần nhập sai |
| POST | `/v1/users/{id}/reset-password` | Admin. Nhận `password`; mở khóa và thu hồi token cũ |
| POST | `/v1/documents` | Admin. Nhận form `file`, `visibility` (bắt buộc), `ocr`, `language`, `engine`, `metadata`, `caption_images`; trả 202 và thông tin tài liệu |
| GET | `/v1/documents` | Danh sách theo quyền, có `limit`, `offset`, `visibility`; header `X-Total-Count` là tổng số trong phạm vi được đọc |
| GET | `/v1/documents/{id}` | Thông tin và trạng thái xử lý |
| GET | `/v1/documents/{id}/pages` | Markdown theo trang, hỗ trợ `limit` và `offset` |
| GET | `/v1/documents/{id}/original` | Bản gốc đã lưu |
| GET | `/v1/documents/{id}/assets` | Danh sách ảnh và mô tả tự động |
| GET | `/v1/documents/{id}/assets/{asset_id}` | Ảnh PNG đã trích |
| POST | `/v1/documents/{id}/retry` | Admin. Trả 202 khi tài liệu ở trạng thái failed |
| PATCH | `/v1/documents/{id}` | Admin. Nhận `visibility`; chuyển sang private có hiệu lực ngay |
| POST | `/v1/documents/{id}/publish-requests` | Admin. Tạo yêu cầu chuyển private sang public |
| POST | `/v1/documents/{id}/publish-confirmations` | Admin đã tạo yêu cầu. Xác nhận bằng `confirmation_id` |
| POST | `/v1/documents/{id}/delete-requests` | Admin. Tạo yêu cầu xác nhận có hạn dùng |
| POST | `/v1/documents/{id}/delete-confirmations` | Admin đã tạo yêu cầu. Xác nhận bằng `confirmation_id` và xóa tài liệu |

Trạng thái gồm `queued`, `processing`, `ready`, `failed`. Định dạng hỗ trợ là PDF, DOCX, MD và TXT. `engine` nhận `rapid` hoặc `easy`. Form `metadata` nhận JSON object tùy chọn. Xem [IMPLEMENTATION_STATUS.md](../planning/IMPLEMENTATION_STATUS.md) để biết các phần còn mở.

## Hỏi khi chưa đăng nhập

Tắt theo mặc định. Khi đặt `GUEST_QUESTIONS=true`, `/v1/query` và `/v1/query/stream` nhận yêu cầu không có header `Authorization`:

- Chỉ tìm trong tài liệu public.
- `citations` luôn là mảng rỗng, kể cả khi `status` là `answered`.
- Gửi `filters` thì nhận 401, vì khách không được chọn hay dò tài liệu.
- Token sai hoặc hết hạn vẫn nhận 401, không được coi là khách.
- Mọi khách dùng chung `GUEST_DAILY_LIMIT` câu mỗi ngày, mặc định 50, tính lại lúc 0 giờ Việt Nam. Hết lượt thì nhận `429 GUEST_LIMIT_REACHED`, không kèm `Retry-After`. Câu bị từ chối trước khi xử lý không bị tính; câu gặp lỗi mô hình vẫn bị tính.
- Khi đặt `GUEST_ADDRESS_DAILY_LIMIT`, mỗi địa chỉ mạng còn có mức riêng trong tổng đó. Hết lượt riêng thì nhận `429 GUEST_ADDRESS_LIMIT_REACHED` và không trừ vào tổng. Các địa chỉ IPv6 cùng dải `/64` tính là một; người dùng chung mạng tính chung. Mặc định không đặt.

Các API khác vẫn cần đăng nhập. Bỏ trích dẫn không che được nội dung: câu trả lời vẫn lấy từ tài liệu public.

## Gọi từ trình duyệt

`CORS_ORIGINS` liệt kê các địa chỉ web được gọi API, phân cách bằng dấu phẩy, khớp chính xác và không nhận `*`. Để trống thì không mở cho địa chỉ nào. Trình duyệt đọc được các header `X-Request-ID`, `X-Total-Count`, `Retry-After` và `Content-Disposition`.

## Điểm khác giữa thiết kế và bản hiện tại

- `GET /health/ready` chỉ trả `{"status":"ready"}`, không có `dependencies`.
- `GET /v1/documents` dùng `limit`, `offset`, `visibility`; chưa có `page`, `page_size`, `document_type`.
- `filters` của query chỉ có `document_ids` và `metadata`. Trường khác, gồm `document_types`, bị bỏ qua.
- Upload trả thông tin tài liệu với khóa `id`, không nhận `document_name`.
- `trace_id` của yêu cầu và xác nhận xóa chỉ có ở header `X-Request-ID`. Xác nhận xóa trả `{"status":"deleted","id":"..."}`.
