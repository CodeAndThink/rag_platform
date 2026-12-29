# Vận hành RAG Platform

Cài đặt lần đầu xem [README.md](../README.md). Mã lỗi API xem [API_SPEC.md](specs/API_SPEC.md).

## Trước khi mở cho người dùng

- [ ] `.env` có `GROQ_API_KEY` và `JWT_SECRET`, chỉ tài khoản chạy dịch vụ đọc được.
- [ ] Đặt `PRELOAD_MODELS=true`. Nếu không, câu hỏi đầu tiên phải chờ nạp model.
- [ ] Đổi mật khẩu PostgreSQL mặc định `rag` trong Compose và `DATABASE_URL`.
- [ ] Tạo ít nhất hai Admin, phòng khi một tài khoản bị khóa.
- [ ] Đặt reverse proxy có HTTPS và giới hạn tần suất theo IP. Tắt buffering cho `/v1/query/stream`.
- [ ] Đặt `CORS_ORIGINS` là địa chỉ chính xác của web, nếu dùng web.
- [ ] Chỉ đặt `GUEST_QUESTIONS=true` khi mọi tài liệu public đều được phép cho người ngoài biết. Khách dùng chung hạn mức Groq với người đã đăng nhập, bị giới hạn chung 5 câu mỗi phút bởi `deploy/nginx.conf` và `GUEST_DAILY_LIMIT` câu mỗi ngày, mặc định 50. Chọn mức này theo hạn mức ngày của Groq. Xem số đã dùng: `SELECT * FROM guest_usage ORDER BY day DESC LIMIT 7`. Đặt thêm `GUEST_ADDRESS_DAILY_LIMIT` để một người không dùng hết phần của mọi người. Mức này cần nginx gửi đúng địa chỉ khách trong `X-Forwarded-For` như cấu hình mẫu; nếu không, mọi khách bị tính là một. Database chỉ giữ mã HMAC của địa chỉ, tạo bằng `JWT_SECRET`, và xóa mã của ngày cũ khi có câu hỏi đầu tiên của ngày mới; bản sao lưu vẫn giữ mã của ngày sao lưu.
- [ ] Nâng gói Groq. Gói hiện tại chỉ đủ khoảng 100 câu hỏi tài liệu mỗi ngày với hai model chính.
- [ ] Đồng ý với chủ dữ liệu về việc gửi nội dung tài liệu và kết quả truy vấn tới Groq.

## Khởi động

```bash
docker compose up -d --wait
```
```bash
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Chạy một tiến trình. Mỗi tiến trình nạp riêng khoảng 4,6 GB model, và danh sách model đang hết lượt nằm trong bộ nhớ của từng tiến trình.

`GET /health/live` cho biết tiến trình còn chạy. `GET /health/ready` kiểm tra PostgreSQL và cấu hình, không gọi Groq.

## Nhiều bản trên một máy

Cách dựng ở [MAC.md](../deploy/MAC.md#chạy-thêm-một-bản).

- Mỗi bản là một tiến trình nạp riêng khoảng 4,5 GB model, và các bản tranh nhau GPU. Đo thời gian trả lời khi cả hai cùng hỏi trước khi mở cho người dùng. Máy không đủ thì đặt `RERANK_ENABLED=false` cho một bản và đo lại chất lượng, hoặc chuyển bản đó sang máy khác.
- Hạn mức Groq tính theo tổ chức, nên các API key trong cùng tổ chức dùng chung lượt. `GUEST_DAILY_LIMIT` giữ lại phần cho bản có đăng nhập.
- Mỗi bản có thể ở một tag khác nhau. Ghi rõ `-p <tên>` khi chạy Docker Compose trong script, để không đụng database của bản kia.

## Công suất

Đo trên Apple M1 16 GB, hai PDF, thời gian gọi Groq được mô phỏng theo số đo thật (tổng 2,3 giây mỗi câu, thêm 0,6 giây khi cần dịch câu hỏi). Khoảng một nửa số câu là tiếng Việt và được dịch. Reranking chấm tối đa 20 lượt mỗi câu.

| Người dùng đồng thời | Có reranking: trung vị / p95 | Không reranking: trung vị / p95 |
|---|---|---|
| 1 | 7,0 s / 7,9 s | 2,5 s / 2,5 s |
| 4 | 15,9 s / 20,5 s | 2,5 s / 2,6 s |
| 8 | 35,4 s / 38,8 s | 2,6 s / 2,7 s |

Reranking chạy lần lượt trên GPU nên là điểm nghẽn: tối đa khoảng 13 câu mỗi phút. Với `rerank_top_k: 10` và không dịch, trung vị lần lượt là 4,5, 7,7 và 16,3 giây. Nó đưa đúng trang vào kết quả đầu tiên nhiều hơn (35/36 so với 30/36 câu). Tắt bằng `RERANK_ENABLED=false` trong `.env` rồi khởi động lại API khi cần phục vụ nhiều người trên máy này, hoặc dùng máy có GPU mạnh hơn.

BM25 trong ứng dụng đọc toàn bộ đoạn văn ở mỗi câu hỏi: 0,08 giây với 1.200 đoạn, 0,4 giây với 6.000 đoạn, 1,6 giây với 24.000 đoạn, chưa tính thời gian đọc từ database. Nên chuyển sang `lexical_backend: pg_search` khi có trên khoảng 5.000 đoạn.

## Chi phí

Ước tính theo giá Groq ngày 2026-12-22, dùng hai model chính:

| Loại câu hỏi | USD mỗi câu | USD cho 1.000 câu |
|---|---|---|
| Tài liệu | khoảng 0,0018 | khoảng 1,8 |
| Dữ liệu dạng bảng | khoảng 0,0014 | khoảng 1,4 |

Câu hỏi không phải tiếng Anh thêm một lần gọi `gpt-oss-20b`, khoảng 160 token, tính vào hạn mức chung với bước đối chiếu. Khi model này lỗi hoặc hết hạn mức, việc dịch chuyển sang `gpt-oss-safeguard-20b` (cùng giá), rồi tới `qwen3.8-27b`. Câu phải viết lại tốn gần gấp đôi. `qwen3.8-27b` đắt hơn khoảng 2–6 lần. Embedding và reranking chạy cục bộ. Giá lưu ở `prices` trong `config/models.yaml`.

Tính từ log thật:

```bash
.venv/bin/python -m app.usage duong-dan-toi-log
```

## Khi Groq hết hạn mức

Câu trả lời do `openai/gpt-oss-120b` viết. Khi model này hết hạn mức, `qwen/qwen3.8-27b` viết thay, theo `fallback_models` của `rag_answer` trong `config/models.yaml`. Bước đối chiếu, dịch câu hỏi và hỏi dữ liệu dạng bảng cũng dự phòng bằng model này.

- Groq yêu cầu chờ quá 20 giây: chuyển ngay, và bỏ qua model chính tới khi có lượt lại.
- Chờ ngắn hơn: thử lại model chính một lần, vẫn lỗi thì chuyển. Riêng bước dịch chuyển ngay.
- Cả hai model đều hết: API trả `RATE_LIMITED`, thường kèm `retry_after_seconds`.

`qwen3.8-27b` dùng chung cho mọi bước. Gói Groq đo ở giai đoạn 8 chỉ cho mỗi model 8.000 token mỗi phút, riêng model này 1.000 token đầu ra mỗi phút, trong khi một câu hỏi cần khoảng 3.000 token đầu vào chỉ để viết câu trả lời. Vì vậy dự phòng giúp qua lúc cao điểm ngắn, không thay được việc nâng gói. Kết quả đo của model này ở [báo cáo giai đoạn 8](reports/PHASE8_REPORT.md).

## Theo dõi

Log ghi ra stderr, mỗi dòng có `trace_id` trùng với header `X-Request-ID` và trường `trace_id` trong lỗi. Log không ghi câu hỏi, câu trả lời hay SQL. Mức log chỉnh bằng `LOG_LEVEL`.

| Dấu hiệu trong log | Ý nghĩa | Xử lý |
|---|---|---|
| `leaves model=... code=RATE_LIMITED` | Model chính hết lượt, đã sang dự phòng | Kiểm tra hạn mức, cân nhắc nâng gói. Xem [Khi Groq hết hạn mức](#khi-groq-hết-hạn-mức) |
| `leaves model=... code=MODEL_CONFIGURATION_ERROR` | Model đã bị gỡ | Đổi model trong `config/models.yaml` rồi chạy lại bộ đo |
| `verification attempt=1 unsupported=` lớn hơn 0 | Câu trả lời bị giữ lại vì thiếu căn cứ | Xem lại tài liệu hoặc prompt nếu xảy ra nhiều |
| `Dataset ... is not set up` | Thiếu view hoặc quyền | Tạo view và `GRANT SELECT` cho `rag_structured_reader` |

Bảng `audit_log` ghi đăng nhập bị khóa, thay đổi tài khoản, tài liệu và truy cập bị từ chối.

## Sao lưu và khôi phục

Cần sao lưu cả database lẫn thư mục `data/originals` và `data/assets`. Dừng nạp tài liệu trong lúc sao lưu để hai phần khớp nhau.

```bash
docker compose exec -T postgres pg_dump -U rag -Fc rag > rag.dump
```
```bash
tar czf rag-files.tgz data/originals data/assets data/processed
```

Khôi phục vào database trống. Trên máy chủ PostgreSQL mới, role phải có trước:

```bash
docker compose exec -T postgres psql -U rag -d postgres -c "CREATE ROLE rag_structured_reader NOLOGIN"
```
```bash
docker compose exec -T postgres pg_restore -U rag -d ten_database_trong --exit-on-error < rag.dump
```

Đã thử khôi phục vào một database tạm trên cùng máy chủ: số tài liệu, đoạn, đơn hàng mẫu và chỉ mục đều khớp. Chưa thử trên máy chủ mới. `.env` và thư mục `CONFIG_DIR` không nằm trong hai file trên, cần cất riêng.

## Nâng cấp

1. Sao lưu.
2. Cập nhật mã và chạy `.venv/bin/python -m app.migrate`. Lệnh chạy lại nhiều lần được.
3. Chạy nghiệm thu không cần Groq:

```bash
.venv/bin/python -m evaluation.run_acceptance
```

Nghiệm thu luôn dùng cấu hình mặc định trong `config/`. Cấu hình riêng của bản đang chạy kiểm tra bằng `.venv/bin/python -m app.config`.

Khi đổi model hoặc prompt, chạy thêm các bộ đo dùng Groq trong [PHASE7_REPORT.md](reports/PHASE7_REPORT.md) và [PHASE8_REPORT.md](reports/PHASE8_REPORT.md). Đổi model embedding cần nạp lại toàn bộ tài liệu.

## Sự cố thường gặp

| Mã lỗi | Kiểm tra |
|---|---|
| `RATE_LIMITED` | Mọi model đều hết lượt. Xem `retry_after_seconds` |
| `UPSTREAM_BAD_RESPONSE` | Mô hình trả kết quả hỏng sau khi thử lại. Người dùng hỏi lại được |
| `SERVICE_NOT_READY` | PostgreSQL không kết nối được, hoặc view của dataset chưa có |
| `AUTH_NOT_CONFIGURED` | `JWT_SECRET` thiếu hoặc ngắn hơn 32 ký tự |
| Admin bị khóa | `.venv/bin/python -m app.auth unlock --username <tên>` |
