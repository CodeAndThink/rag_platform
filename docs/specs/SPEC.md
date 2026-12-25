# RAG Platform — Đặc tả và kế hoạch triển khai

**Trạng thái:** Tài liệu thiết kế; chưa triển khai code.  
**Backend dự kiến:** FastAPI, PostgreSQL + pgvector, Groq API.  
**Chế độ hội thoại:** Stateless — mỗi câu hỏi được xử lý độc lập, không dùng lịch sử chat.

## 1. Mục tiêu

Xây dựng backend RAG có thể nạp và truy vấn tài liệu, phân quyền tài liệu public/private, trả lời chỉ dựa trên context được truy xuất và cung cấp citation gồm tên tài liệu, trang, đoạn trích. Cấu hình model, prompt, phạm vi chủ đề và giới hạn đầu ra cần tập trung để dễ điều chỉnh.

## 2. Quyết định đã thống nhất

- Framework HTTP: FastAPI.
- LLM qua Groq, khóa lấy từ `GROQ_API_KEY` trong `.env`.
- Model sinh câu trả lời: `openai/gpt-oss-120b`.
- Model lọc câu hỏi: `openai/gpt-oss-20b`.
- Temperature: `0.2`.
- Mỗi lần gọi LLM giới hạn tối đa 512 output token. Câu hỏi đầu vào vượt 512 token bị từ chối trước khi gọi model.
- Ban đầu cho phép mọi lĩnh vực; phạm vi này là cấu hình để sau có thể giới hạn.
- PostgreSQL + pgvector là kho dữ liệu và vector search.
- Hai role: `Admin`, `User`.
- Tài liệu có visibility `public` hoặc `private`. Admin được truy vấn cả hai; User chỉ truy vấn public.
- Nội dung private được phép gửi tới Groq để tạo câu trả lời cho Admin. User chỉ nhận kết quả từ tài liệu public.
- Markdown là định dạng trung gian cho tài liệu phi cấu trúc. Giữ file gốc, metadata trang và liên kết ảnh để đối chiếu nguồn.
- Citation phải có tên tài liệu, trang và đoạn trích.
- Không tìm kiếm Internet. Chỉ dùng context RAG và thông tin đã được xác minh từ nguồn được truy xuất.
- Không nêu tên tool trong câu trả lời. Nếu nguồn không đủ để trả lời, xin lỗi ngắn gọn và nêu rằng tài liệu hiện có không cung cấp đủ căn cứ.
- Chính sách retry: khi LLM gọi tool thất bại, thử lại tool tối đa 5 lần; khi lời gọi LLM thất bại, thử lại lời gọi LLM tối đa 3 lần. Áp dụng backoff/jitter và chỉ retry lỗi tạm thời; không retry lỗi xác thực, phân quyền, validation hoặc cấu hình không hợp lệ.

## 3. BM25: có thể dùng và cách làm

Có thể dùng BM25. BM25 là tìm kiếm từ khóa, bổ trợ cho vector search: vector search tìm ý nghĩa tương tự, còn BM25 hữu ích với tên riêng, mã, số hiệu, thuật ngữ hiếm và từ khóa chính xác.

### Phương án đề xuất: Hybrid Search (Dense + BM25)

Hỗ trợ cả dense vector search và BM25 lexical search trong retrieval. Dense search tìm nội dung tương tự về ngữ nghĩa; BM25 giúp tìm thuật ngữ chính xác, tên riêng, mã và số hiệu. Chạy hai nhánh trên cùng tập dữ liệu đã được áp dụng RBAC/metadata filters, rồi hợp nhất thứ hạng bằng RRF. Không trộn trực tiếp điểm vector và BM25 nếu chưa chuẩn hóa/đánh giá chúng.

BM25 cần extension PostgreSQL phù hợp hoặc thành phần search được chọn có BM25 chuẩn. PostgreSQL Full Text Search (`tsvector`, `ts_rank`) là lexical baseline hữu ích nhưng không được gọi là BM25 chuẩn nếu thuật toán triển khai không phải BM25. Quyết định extension cần dựa trên khả năng cài đặt của PostgreSQL mục tiêu và hỗ trợ tiếng Việt.

### Re-ranking

Sau RRF, có thể lấy top-N ứng viên và xếp hạng lại theo mức liên quan giữa câu hỏi và từng đoạn. Re-ranker chỉ thay đổi thứ tự đoạn, không tạo kiến thức và không thay thế bước kiểm tra quyền/citation. MVP nên thiết kế interface `RerankClient`, nhưng bật reranker sau khi có bộ câu hỏi đánh giá và chọn được model/provider phù hợp. Nếu không có reranker, RRF xếp hạng kết quả trực tiếp.

### RBAC và metadata filtering

Áp dụng filter ngay trong cả nhánh dense, BM25, danh sách ứng viên, reranking, cache (nếu có) và truy vấn dữ liệu cấu trúc. Điều kiện tối thiểu: User chỉ thấy `visibility=public`; Admin có thể thấy public/private. Metadata filters tùy chọn có thể gồm document IDs, loại tài liệu, ngày hiệu lực, phòng ban hoặc tag; server phải kiểm tra quyền và allowlist trường filter, không tin điều kiện quyền do client gửi. Không dùng metadata filtering để thay thế authorization.

### Việc của người sở hữu hệ thống

- Cung cấp tài liệu nguồn và xác nhận chất lượng parser, trang và metadata cần giữ.
- Cung cấp thông tin môi trường triển khai (PostgreSQL version, có cho phép extension hay không).
- Sau khi có tài liệu thực tế, đánh giá truy vấn mẫu, từ đồng nghĩa, tiếng Việt, mã/số hiệu và độ chính xác retrieval.

### Việc triển khai dự kiến

- Thiết kế schema lưu nội dung chunk, metadata trang, quyền truy cập, vector embedding và trường lexical index.
- Xây pipeline parse/chunk/index; xây truy vấn dense + BM25 và RRF; áp dụng RBAC/metadata filters trước khi lấy ứng viên.
- Thêm reranker sau đánh giá retrieval; đo recall@k/nDCG hoặc bộ chỉ số phù hợp cùng latency và chi phí.

### Cần chốt khi triển khai

Cách tạo embedding và model embedding chưa được chỉ định. Cần chọn provider/model, chiều vector, chi phí và chính sách lưu trước khi tạo schema vector cố định. Cần xác minh extension BM25 khả dụng trên PostgreSQL mục tiêu; nếu không, dùng FTS PostgreSQL như lexical baseline và mô tả đúng là tìm kiếm lexical, không khẳng định là BM25 chuẩn.

## 4. Luồng xử lý hỏi đáp

1. Xác thực principal và role.
2. Chuẩn hóa câu hỏi, đếm token bằng tokenizer phù hợp với model; trên 512 token thì trả lỗi từ chối có mã rõ ràng.
3. Gọi classifier model `openai/gpt-oss-20b` với tối đa 512 output token. Ban đầu `allowed_domains` mặc định là mọi lĩnh vực. Lĩnh vực có thể cấu hình về sau.
4. Nếu classifier xác định ngoài phạm vi đã cấu hình, trả lời từ chối ngắn gọn. Không dùng kiến thức nền để giải đáp.
5. Phân loại loại câu hỏi: truy vấn tài liệu văn bản, truy vấn dữ liệu cấu trúc, hoặc cần làm rõ. Không cho classifier quyền truy cập dữ liệu; authorization luôn được áp dụng ở backend.
6. Với tài liệu văn bản, chạy dense + BM25 song song trên tập đã lọc theo role và metadata; kết hợp bằng RRF, sau đó tùy cấu hình rerank top-N. User chỉ thấy public; Admin thấy public/private.
7. Với dữ liệu cấu trúc, chỉ dùng Text-to-SQL trên schema/table/view được allowlist. Model đề xuất truy vấn có tham số; backend kiểm tra AST/SQL, buộc read-only transaction, áp dụng row-level authorization/tenant filters, giới hạn thời gian và số hàng, rồi thực thi bằng role DB chỉ đọc. Không cho phép DDL/DML, multi-statement, truy cập system catalog hoặc bảng ngoài allowlist.
8. Nếu không có context/kết quả đủ liên quan, xin lỗi và báo không có đủ căn cứ trong tài liệu/dữ liệu được phép.
9. Gọi model `openai/gpt-oss-120b` với prompt RAG, context hoặc kết quả SQL đã kiểm tra, tối đa 512 output token, temperature 0.2.
10. Chỉ chấp nhận nội dung có thể gắn với citation hoặc nguồn dữ liệu truy vấn hợp lệ. Citation trả về cấu trúc, không chỉ văn bản do model tự tạo. Nếu đầu ra thiếu căn cứ, không trả phần khẳng định không được hỗ trợ.
11. Trả kết quả đồng bộ hoặc phát SSE. Không lưu lịch sử hội thoại và không đưa các lượt trước vào prompt.

### Chính sách retry

- **Tool do LLM gọi:** tối đa 5 lần thử lại khi thực thi tool thất bại tạm thời. Tổng số lần thực thi tối đa là lần đầu + 5 lần thử lại.
- **Lời gọi LLM:** tối đa 3 lần thử lại khi gọi Groq/LLM thất bại tạm thời. Tổng số lần gọi tối đa là lần đầu + 3 lần thử lại. Tuân `Retry-After` nếu có, kết hợp exponential backoff và jitter, đồng thời giới hạn tổng thời gian request.
- Không retry lỗi người dùng hoặc lỗi cấu hình không thể tự hồi phục: 400/401/403/404/413 do payload, 422 validation, model ID/permission sai. `429`, timeout, kết nối, 5xx và `498` có thể retry trong giới hạn; `499` biểu thị caller hủy nên hủy tác vụ thay vì retry.
- Nếu stream đã phát nội dung, không tự khởi chạy lại toàn bộ câu trả lời vì có thể tạo nội dung trùng/lệch. Phát event lỗi rồi đóng stream, trừ khi tầng provider hỗ trợ resume an toàn.
- Không retry thao tác có side effect (xóa, tạo yêu cầu xóa, upload) nếu chưa có idempotency key hoặc cơ chế đảm bảo không thực hiện lặp.

### Text-to-SQL cho dữ liệu cấu trúc

Text-to-SQL là nhánh có điều kiện, dành cho bảng/view được quản trị viên đưa vào catalog an toàn. Không cấp cho LLM quyền tự do truy vấn toàn bộ cơ sở dữ liệu ứng dụng. Tách schema dữ liệu phân tích khỏi bảng nội bộ của RAG nếu có thể.

- Chỉ expose schema metadata tối thiểu (mô tả bảng/cột, quan hệ và enum cần thiết) từ allowlist; không gửi dữ liệu nhạy cảm làm ví dụ vào prompt.
- Sinh truy vấn `SELECT` duy nhất với bind parameters; kiểm tra cú pháp và quyền trên AST trước thực thi. Không dựa riêng vào regex hay chỉ dẫn prompt để ngăn SQL nguy hiểm.
- Thực thi bằng DB role read-only, transaction read-only, statement timeout, row limit và giới hạn kích thước kết quả.
- Áp dụng RBAC/row filters ở backend hoặc database policy. Không để model tự quyết định role, tenant hay điều kiện bảo mật.
- Câu trả lời số liệu phải kèm nguồn có thể kiểm tra: tên dataset/bảng thân thiện, điều kiện/thời điểm truy vấn và phần dữ liệu hoặc tổng hợp làm căn cứ. Cần chốt định dạng citation SQL trước triển khai; citation trang/đoạn hiện tại áp dụng cho tài liệu phi cấu trúc.
- Nếu câu hỏi không ánh xạ an toàn vào schema cho phép, hỏi làm rõ hoặc báo không hỗ trợ; không tạo SQL phỏng đoán.

**Lưu ý token:** giới hạn 512 được áp dụng cho output của từng LLM theo yêu cầu. Cần xác nhận cách đếm token câu hỏi đầu vào (tokenizer tương thích model) và quyết định có tính cả system prompt/context vào giới hạn context riêng hay không. Đầu vào rất dài nhưng dưới 512 token vẫn có thể cần giới hạn độ dài context truy xuất.

## 5. Quy tka/Prompt LLM

Prompt hệ thống cần quy định:

- Trả lời bằng tiếng Việt theo mặc định, trừ khi người dùng hỏi ngôn ngữ khác.
- Chỉ dùng nội dung trong context RAG được cung cấp.
- Mọi phát biểu thực tế phải được hỗ trợ bởi context và citation; không suy đoán, không bổ sung kiến thức nền.
- Nếu context không chứng minh được điều cần hỏi, xin lỗi và nói rõ tài liệu truy xuất chưa đủ căn cứ.
- Dùng tối đa các khả năng được cung cấp để xử lý yêu cầu; nếu không thể đáp ứng bằng nguồn hiện có, nói rõ giới hạn.
- Không tìm Internet và không tiết lộ tên công cụ nội bộ.
- Citation chỉ được trỏ tới source ID/context chunk do server cấp; không được tự bịa tên tài liệu, trang hoặc trích đoạn.

Classifier cũng chỉ nhận câu hỏi và cấu hình phạm vi; không được coi nhãn phân loại là căn cứ để trả lời nội dung. Prompt classifier phải trả kết quả có cấu trúc, ví dụ `in_scope`, `out_of_scope`, `needs_clarification`, cùng lý do ngắn.

## 6. Phân quyền và thao tác tài liệu

### Role matrix

| Hành động | Admin | User |
|---|---:|---:|
| Xem/truy vấn tài liệu public | Có | Có |
| Xem/truy vấn tài liệu private | Có | Không |
| Thêm tài liệu | Có, không cần xác nhận bổ sung | Không |
| Xóa tài liệu | Có, phải qua bước xác nhận | Không |
| Hỏi đáp | Có | Có, theo quyền đọc |

### Xóa tài liệu hai bước

- Admin tạo yêu cầu xóa; API trả `confirmation_id` và thông tin tài liệu sẽ bị xóa.
- Admin xác nhận bằng endpoint riêng với `confirmation_id`.
- Yêu cầu có thời hạn ngắn, dùng một lần, gắn với principal và document ID; thao tác phải audit log.
- User gọi thao tác xóa nhận 403. User truy cập tài liệu private nhận 404 như tài liệu không tồn tại, theo [API_SPEC.md](API_SPEC.md).

### Danh tính

Đã chốt tài khoản nội bộ: bảng `users`, mật khẩu băm Argon2, JWT ngắn hạn, tài khoản tạo bằng `python -m app.auth`. Role đọc từ database ở mỗi request. Không nên tin role gửi trong request body. Role phải lấy từ principal đã xác thực.

## 7. Đề xuất API

Prefix: `/v1`. JSON UTF-8. Các lỗi dùng cấu trúc chung `{ "error": { "code": "...", "message": "...", "trace_id": "..." } }`.

### Hỏi đáp

`POST /v1/query`

Request:

```json
{
  "question": "...",
  "filters": {"document_ids": []}
}
```

Response:

```json
{
  "answer": "...",
  "status": "answered",
  "citations": [
    {
      "document_id": "...",
      "document_name": "...",
      "page": 12,
      "excerpt": "...",
      "chunk_id": "..."
    }
  ],
  "trace_id": "..."
}
```

`POST /v1/query/stream` — cùng request; trả SSE events `meta`, `token`, `citations`, `done` hoặc `error`. Citation chỉ phát sau khi đã kiểm tra source ID, trang và excerpt. Nếu bảo đảm citation cho từng phát biểu không thể thực hiện trong streaming token-by-token, thiết kế an toàn là stream phần trả lời trước rồi phát citations cuối cùng; hoặc stream các đơn vị câu trả lời đã được xác minh.

Mã lỗi dự kiến: `QUESTION_TOO_LONG` (413), `UNAUTHORIZED` (401), `FORBIDDEN` (403), `NO_GROUNDED_ANSWER` (200 với status không đủ căn cứ), `MODEL_UNAVAILABLE` (503), `VALIDATION_ERROR` (422).

### Thêm tài liệu (Admin)

`POST /v1/documents` — multipart upload; metadata gồm tên hiển thị, `visibility` (`public|private`), loại tài liệu. Trả document ID và trạng thái ingest (`queued|processing|ready|failed`). Nên xử lý ingest bất đồng bộ nếu parse/index mất thời gian.

### Liệt kê/xem tài liệu

`GET /v1/documents` — danh sách phân trang; lọc quyền ở server. User chỉ nhận public.  
`GET /v1/documents/{document_id}` — metadata; kiểm tra quyền trước khi trả.

### Xóa tài liệu (Admin, xác nhận bắt buộc)

`POST /v1/documents/{document_id}/delete-requests` — tạo yêu cầu và trả `confirmation_id`, hạn xác nhận.  
`POST /v1/documents/{document_id}/delete-confirmations` — body `{ "confirmation_id": "..." }`; xác nhận và thực hiện xóa.

### Health

`GET /health/live` — tiến trình còn hoạt động.  
`GET /health/ready` — kiểm tra PostgreSQL và cấu hình kết nối model; không trả thông tin bí mật.

## 8. Kiến trúc và cấu hình dự kiến

```text
config/
  settings.py
  models.yaml
  prompts/
    query_classifier.md
    rag_answer.md
src/
  api/                 # FastAPI app, auth dependencies, middleware, routers
  schemas/             # Pydantic request/response DTOs
  providers/           # Groq adapter, gateway, timeout/retry/usage
  rag/                 # classifier, hybrid retriever, fusion, reranker, generator, pipeline
  structured_query/    # schema catalog, text-to-SQL planner, SQL validator, read-only executor
  ingestion/           # parser, page-aware chunker, embedder, indexing
  storage/             # PostgreSQL repositories, migrations, vector/lexical index, cache nếu cần
migrations/
data/                  # chỉ dùng local/dev; không commit dữ liệu nhạy cảm
```

`models.yaml` chứa alias, provider, model ID, temperature, `max_output_tokens: 512`, timeout và giới hạn retry LLM (tối đa 3 lần retry). Chính sách retry tool do LLM gọi (tối đa 5 lần retry) cấu hình tập trung riêng. Secret chỉ ở environment. `settings.py` kiểm tra cấu hình bắt buộc khi khởi động. Prompt lưu riêng để chỉnh được mà không sửa logic.

Các thành phần chưa cần đưa vào MVP nếu chưa có yêu cầu: Gemini adapter, VLM captioning, Redis/cache, semantic cache và object store. Hybrid Dense + BM25 và RBAC/metadata filtering thuộc retrieval mục tiêu. Re-ranking và Text-to-SQL có interface/ranh giới kiến trúc, nhưng nên bật ở giai đoạn riêng sau khi có dữ liệu đánh giá và schema dữ liệu cấu trúc được duyệt.

## 9. Dữ liệu và migration dự kiến

### Tài liệu đa ngôn ngữ

- Giữ nguyên ngôn ngữ gốc khi chuyển sang Markdown. Ghi ngôn ngữ ở cấp tài liệu và chunk khi nhận diện được, kể cả đoạn trộn nhiều ngôn ngữ.
- OCR dùng các ngôn ngữ phù hợp với tài liệu. Caption ảnh giữ liên kết đến ảnh gốc và vị trí nguồn.
- Ưu tiên thử embedding đa ngôn ngữ chạy local với BGE-M3 và reranker BGE Reranker v2 M3. Chốt model sau khi đo chất lượng, bộ nhớ và độ trễ trên dữ liệu thực tế.
- Dense search hỗ trợ tìm xuyên ngôn ngữ trong phạm vi model hỗ trợ. BM25 chủ yếu khớp từ khóa và mã chính xác. Câu hỏi không phải tiếng Anh được dịch sang tiếng Anh để tìm thêm ở cả nhánh dense và BM25, mặc định bật và tắt được bằng cấu hình. Mỗi ngôn ngữ có số suất riêng khi vào reranking. Bản dịch chỉ dùng để tìm; dịch lỗi thì tìm bằng câu hỏi gốc.
- RRF hợp nhất kết quả trước reranking. Trả lời theo ngôn ngữ câu hỏi, mặc định tiếng Việt khi chưa xác định được. Citation giữ nguyên đoạn trích và thông tin trang của nguồn gốc.
- Không tự dịch toàn bộ tài liệu. Nếu nguồn không đủ căn cứ, trả trạng thái thiếu căn cứ như luồng hỏi đáp thông thường.

Các giá trị đề xuất trong `config/retrieval.yaml` khi triển khai gồm `language.detection: true`, `language.default_answer: vi`, `language.answer_language: follow_question`, `language.preserve_original: true` và `hybrid.query_translation: false`. Model và các tùy chọn được quản lý qua cấu hình tập trung.

### Chuẩn hóa tài liệu sang Markdown

| Nguồn | Xử lý |
|---|---|
| PDF | Giữ heading, bảng và số trang gốc khi chuyển sang Markdown. |
| DOCX | Giữ mục và bảng. Lưu vị trí nguồn; số trang có thể phụ thuộc trình hiển thị. |
| TXT, Markdown | Chuẩn hóa mã hóa và metadata, giữ nội dung. |
| Excel, CSV | Lưu bảng có cấu trúc trong PostgreSQL khi phù hợp, tạo Markdown tóm tắt để tìm kiếm. |
| Ảnh | OCR chữ nếu có, tạo mô tả ngắn, liên kết ảnh gốc bằng asset ID. |

Lưu bản gốc, hash, Markdown và ảnh trích xuất cùng thông tin nguồn. Mỗi ảnh gắn document ID, vị trí trang nếu có và visibility của tài liệu. Mô tả ảnh chỉ ghi thông tin quan sát được. Sơ đồ phức tạp có thể cần mô tả dài hơn để giữ nhãn, số liệu và quan hệ. Lưu caption và trạng thái xác minh riêng. Citation phải truy về ảnh hoặc trang gốc.

Luồng ingest dự kiến gồm lưu bản gốc, parse, tách ảnh và OCR khi cần, tạo caption, chia chunk theo heading và vị trí nguồn, tạo embedding và lập chỉ mục BM25. Chunk giữ liên kết đến nguồn để đối chiếu.

- `documents`: tên, loại, hash, trạng thái ingest, `visibility`, metadata và timestamps.
- `chunks`: document ID, chunk ID, nội dung, page number, heading/metadata, vector embedding, lexical index.
- `users`/nguồn identity: chỉ cần nếu hệ thống tự quản lý danh tính; nếu dùng identity provider ngoài thì lưu ánh xạ cần thiết.
- `delete_requests`: confirmation ID dạng khó đoán/được lưu an toàn, document, admin, expiry, trạng thái và thời điểm xác nhận.
- Audit log cho upload, thay đổi visibility, yêu cầu/xác nhận xóa và truy cập bị từ chối theo chính sách lưu log.

Mọi truy vấn retrieval phải chứa điều kiện quyền tại tầng repository/database, không lọc private chỉ sau khi đã đưa chunks vào model.

## 10. Kế hoạch triển khai theo giai đoạn

1. **Khảo sát và quyết định nền tảng:** kiểm tra repo; chốt xác thực, embedding, parser, PostgreSQL version/extension BM25, giới hạn context và chính sách lưu dữ liệu.
2. **Khung ứng dụng:** cấu hình, FastAPI app, logging/trace ID, schema lỗi, health endpoints, Groq adapter.
3. **Schema và ingestion:** migrations, upload Admin, parse/chunk giữ số trang, embedding và lập chỉ mục idempotent.
4. **Retrieval và RAG:** lọc quyền trong truy vấn, lexical + vector search, RRF, classifier cấu hình được, generator grounding và kiểm tra citations.
5. **API quyền và hỏi đáp:** query thường, SSE, liệt kê tài liệu, xóa hai bước, auth/role dependencies; tích hợp hybrid retrieval và metadata filters.
6. **Re-ranking:** benchmark top-N retrieval trước/sau rerank; chốt model/provider, latency, chi phí và ngưỡng bật.
7. **Text-to-SQL:** chủ sở hữu nghiệp vụ cung cấp schema/view allowlist, mô tả cột, quy tắc quyền và bộ câu hỏi SQL chuẩn; triển khai planner, validator, read-only executor và citation kết quả.
8. **Đánh giá và vận hành:** bộ dữ liệu thử có public/private, câu hỏi có/không đáp án, truy vấn chính xác BM25, câu hỏi ngữ nghĩa, SQL hợp lệ/bị chặn; kiểm tra citation/role/streaming, tài liệu chạy local và triển khai.

## 11. Cấu hình đề xuất ban đầu và câu hỏi còn mở

Áp dụng các mặc định đề xuất sau cho bản đầu, có thể thay đổi qua cấu hình khi có dữ liệu thực tế.

- Danh tính dùng JWT, role do backend quản lý. Tài khoản tạo bằng dòng lệnh.
- Embedding và reranking ưu tiên model chạy local. Chọn model và chiều embedding sau khi đánh giá tài liệu tiếng Việt. Nội dung private được phép gửi Groq để sinh câu trả lời theo quyền Admin.
- Ưu tiên BM25 trên PostgreSQL nếu môi trường hỗ trợ extension phù hợp. Đánh giá chất lượng tiếng Việt trước khi chốt extension.
- Text-to-SQL dùng các view được duyệt. Danh sách view và quy tắc truy cập cần chủ dữ liệu cung cấp.
- Ưu tiên PDF, DOCX, Markdown cho bản đầu. Thiết kế đường xử lý OCR và bảng Excel/CSV như mục 9. Xác định giới hạn dung lượng theo tài liệu mẫu.
- Giới hạn context có cấu hình riêng theo cửa sổ model. Với SSE, ưu tiên phát từng đoạn đã kiểm tra căn cứ.
- Sau khi hết retry tool, thử nguồn khác nếu có, trong giới hạn tổng số bước. Nếu vẫn thiếu căn cứ, xin lỗi và nêu lý do.
- Giữ xác nhận xóa hai bước. Xóa mềm và khôi phục cần quyết định thêm. Quy mô tài liệu và số truy vấn đồng thời chưa được cung cấp.

### Các điểm cần xác nhận khi triển khai

1. Xác thực: đã chốt tài khoản nội bộ, Admin tạo bằng dòng lệnh trên máy chủ.
2. “Xóa tài liệu luôn hỏi”: xác nhận qua API hai bước như đề xuất có đúng ý không, hay cần UI xác nhận người dùng?
3. Embedding: dùng API nào/model nào, và embedding có được gửi ra dịch vụ ngoài không?
4. Tài liệu: loại/kích thước tối đa, ngôn ngữ, OCR cần thiết, và parser nào được chấp thuận?
5. BM25: môi trường PostgreSQL có cho cài extension không? Nếu không, chấp nhận PostgreSQL FTS lexical baseline hay cần BM25 chuẩn?
6. Khi classifier lỗi/timeout: fail-open (tiếp tục retrieval) hay fail-closed (tạm từ chối)? Với yêu cầu chỉ trả lời theo RAG, đề xuất tiếp tục chỉ khi retrieval/generator vẫn có thể áp dụng mọi ràng buộc; nếu không thì fail-closed.
7. Giới hạn 512 token: áp dụng cho câu hỏi đầu vào (đã thống nhất) và output mỗi LLM; có cần giới hạn tổng context/model input riêng không?
8. User hỏi về private: áp dụng phản hồi thiếu căn cứ theo [API_SPEC.md](API_SPEC.md), không tiết lộ sự tồn tại của tài liệu private.
9. BM25: chấp nhận extension PostgreSQL nào, và yêu cầu chất lượng tìm kiếm tiếng Việt ra sao? Có thể cần tokenizer/dictionary phù hợp; cấu hình mặc định cần benchmark trên tài liệu thực tế.
10. Re-ranking: ưu tiên chạy model cục bộ hay gọi API ngoài? Dữ liệu chunk có được gửi tới dịch vụ rerank bên thứ ba không?
11. Text-to-SQL: loại dữ liệu, schema/view được phép, nguồn dữ liệu, role-level/row-level policy và định dạng citation cho kết quả số liệu là gì?

## 12. Tiêu chí nghiệm thu thiết kế

- Có thể đổi model ID, system prompt, phạm vi chủ đề, temperature và giới hạn output từ cấu hình.
- Mỗi request hỏi đáp độc lập, không nhận hoặc dùng chat history.
- Câu hỏi trên 512 token bị từ chối trước gọi LLM.
- User không thể truy xuất private bằng query, filter document ID, cache hoặc endpoint tài liệu.
- Admin xóa cần xác nhận hợp lệ, chưa hết hạn và dùng một lần.
- Trả lời không có căn cứ từ chunk được phép sẽ không được sinh/không được trả như sự thật.
- Mỗi citation được đối chiếu với document/chunk/page/excerpt tồn tại trong kết quả retrieval được cấp quyền.
- Streaming và non-streaming tuân cùng quy tắc quyền, grounding và citation.
- Dense và BM25 được kết hợp sau khi filter quyền/metadata; re-ranking không thể đưa tài liệu ngoài tập được phép vào kết quả.
- Text-to-SQL chỉ chạy SQL read-only đã kiểm tra trên schema allowlist, có giới hạn thời gian/kết quả và áp dụng quyền ở backend/database.
