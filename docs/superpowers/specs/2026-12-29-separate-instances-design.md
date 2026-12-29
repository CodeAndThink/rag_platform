# Một repo, nhiều bản chạy với cấu hình riêng

Ngày 2026-12-29. Trạng thái: đã duyệt ngày 2026-12-29. Các bước làm nằm trong [kế hoạch](../plans/2026-12-29-separate-instances.md).

## Mục đích

Chạy hai bản hỏi đáp từ cùng một mã nguồn mà cấu hình và dữ liệu không ảnh hưởng nhau:

- **Bản nội bộ:** bản đang chạy, dùng với `rag_web`, có đăng nhập.
- **Bản cửa hàng:** cho khung chat trên web của một cửa hàng, khách không đăng nhập.

**Phải đạt**

- Đổi cấu hình, prompt, tài liệu hoặc khởi động lại một bản không đổi bản kia.
- Sửa lỗi một lần trong repo, mỗi bản tự chọn lúc cập nhật.
- Cập nhật mã không gây xung đột Git vì cấu hình riêng.
- Không đặt cấu hình riêng thì hệ thống chạy như bản 0.7.0.

**Không được xảy ra**

- Khách của cửa hàng nhận câu trả lời từ tài liệu nội bộ.
- Cấu hình riêng, tên bảng dữ liệu hoặc secret lọt vào repo, vì repo này công khai.
- Ghi sai tên một mục cấu hình mà hệ thống lặng lẽ dùng mặc định.

**Ngoài phạm vi**

- Nhiều cửa hàng trong cùng một tiến trình hoặc database.
- Nạp tài liệu cửa hàng và sửa việc RAG từ chối câu hỏi về giá, kích thước. Cả hai cần xong trước khi mở cho khách, nhưng là việc riêng.
- Chuyển bản cửa hàng sang máy chủ khác. Thiết kế này chỉ giữ cho việc đó dễ làm.

## Các hướng đã xét

| Hướng | Được | Mất |
|---|---|---|
| **A. Một repo, hai bản chạy, cấu hình ghi đè nằm ngoài repo (chọn)** | Sửa mã một lần. Dữ liệu và lỗi tách biệt | Thêm khoảng 4,5 GB RAM và một bộ dịch vụ phải vận hành |
| B. Clone thành repo riêng | Tự do sửa hẳn luồng xử lý | Mọi bản sửa làm hai lần, hai bên lệch dần |
| C. Một bản chạy phục vụ cả hai | Ít RAM nhất, ít vận hành nhất | Chung database, prompt và giới hạn. Muốn tách phải thêm khái niệm cửa hàng vào mọi truy vấn |

Chủ dự án chọn A. Xét lại B khi chat cửa hàng cần luồng khác hẳn, như đặt hàng hoặc nhớ hội thoại.

## Hiện trạng

- `.env` đã tách được theo thư mục, vì mã đọc `.env` ở gốc repo.
- `config/*.yaml` và prompt nằm trong Git. Muốn khác mặc định thì phải sửa file được Git theo dõi. Bản nội bộ đang như vậy với `config/datasets.yaml`.
- `docker-compose.yml` cố định cổng 5432, nên không chạy được hai database.
- `deploy/nginx.conf` chỉ dùng được một lần trong một nginx: tên vùng giới hạn trùng nhau và `limit_req_status` lặp lại đều làm nginx báo lỗi.

## Bố trí

```text
rag_web ──────── api.example.com ──────┐                 ┌─ API :8000 ── PostgreSQL :5432
                                       ├─ tunnel ─ nginx ┤
web cửa hàng ─── chat-api.example.com ─┘    (dùng chung) └─ API :8001 ── PostgreSQL :5434
```

| | Bản nội bộ | Bản cửa hàng |
|---|---|---|
| Thư mục mã | `rag-internal` | `rag-shop` |
| Thư mục vận hành | `rag-internal-ops` | `rag-shop-ops` |
| Tên Docker Compose | `rag-internal` | `rag-shop` |
| Cổng API / PostgreSQL | 8000 / 5432 | 8001 / 5434 |
| `GUEST_QUESTIONS` | `false` | `true` |
| `CORS_ORIGINS` | địa chỉ `rag_web` | địa chỉ cửa hàng |
| `JWT_SECRET`, mật khẩu database, Admin | riêng | riêng |

- Mỗi thư mục mã là một `git clone` của repo này, ở một tag phiên bản như `v0.8.0`, có `.venv` riêng. Không sửa file được Git theo dõi ở đó. Hai bản có thể ở hai tag khác nhau; không có nhánh riêng cho từng bản.
- Cổng 5433 đã dành cho `docker-compose.searchbench.yml`.
- Model tải sẵn: trên cùng ổ APFS, sao chép `.cache` bằng `cp -Rc` để gần như không tốn thêm chỗ mà hai bản vẫn độc lập.
- Mỗi thư mục vận hành chứa script khởi động, script sao lưu, log và thư mục `config/` nói ở dưới.

## Thay đổi trong mã

### 1. `CONFIG_DIR`

Biến mới trong `.env`, là đường dẫn tuyệt đối tới thư mục chứa phần khác mặc định. Để trống thì không có gì thay đổi.

```text
rag-shop-ops/config/
├── retrieval.yaml          chỉ ghi các mục cần đổi
└── prompts/rag_answer.md   thay cả file prompt cùng tên
```

Ví dụ `retrieval.yaml`:

```yaml
context_top_k: 4
```

**Quy tắc ghép YAML**

- Ghép theo từng mục, ở mọi cấp. Mục không ghi thì giữ mặc định.
- Danh sách và giá trị đơn được thay cả, không nối thêm.
- `null` xóa một mục, chỉ dùng được trong ba nhóm có tên tự đặt: `datasets` của `datasets.yaml`, `prices` và `groq.model_options` của `models.yaml`. Chỉ ba nhóm này được thêm mục mới.
- Thứ tự ưu tiên: `RERANK_ENABLED` trong `.env`, rồi `CONFIG_DIR`, rồi `config/`.

Bản nội bộ bỏ dữ liệu mẫu bằng `datasets.yaml` sau, thay cho việc sửa file trong Git:

```yaml
datasets:
  sales_demo: null
```

**Quy tắc cho prompt**

`models.yaml` vẫn ghi `config/prompts/<tên>.md`. Nếu `CONFIG_DIR/prompts/<tên>.md` tồn tại thì dùng file đó, nếu không thì dùng file trong repo.

**Từ chối khởi động**, kèm thông báo nêu tên file và mục sai, khi:

- `CONFIG_DIR` không phải đường dẫn tuyệt đối hoặc không phải thư mục.
- Có file `.yaml`, `.yml` hoặc `.md` không trùng tên và vị trí với file nào trong `config/`. Bỏ qua `README.md` và file ẩn.
- Có mục không tồn tại trong mặc định, ngoài ba nhóm trên.
- Kiểu dữ liệu khác mặc định, ví dụ chữ thay cho số. Chỗ mặc định là số nguyên không nhận số lẻ, trừ `temperature`. Danh sách số phải giữ nguyên số phần tử.
- Mục mới trong ba nhóm trên thiếu phần mà mã cần đọc, ví dụ dataset không có `as_of`.
- Có thư mục con là liên kết (symlink), vì file bên trong sẽ không được kiểm tra.
- YAML sai cú pháp, prompt rỗng hoặc không phải UTF-8, hoặc `models.yaml` trỏ tới prompt không có.

Khi khởi động, log ghi tên các file đang ghi đè, không ghi nội dung. Đổi cấu hình thì khởi động lại bản đó, vì có phần chỉ đọc một lần lúc khởi động. `python -m app.config` kiểm tra thư mục trước khi khởi động lại.

**Nơi sửa:** `app/config.py` nhận việc ghép, kiểm tra và tìm prompt. `Pipeline.prompt` và `StructuredQuery.prompt` cùng gọi một hàm ở đó. Mỗi lần đọc một file, `load_config` tự kiểm tra file đó, vì `Pipeline` được tạo ngay khi import `app.main`. Lúc khởi động, `lifespan` kiểm tra thêm toàn bộ thư mục trước khi nạp model, để bắt cả file sai tên và file chưa được đọc tới. Các lệnh như `app.ingest` dùng chung `load_config` nên tự theo `CONFIG_DIR`.

`evaluation/judge_answers.py` đang đọc thẳng `config/prompts/evidence_judge.md`; đổi sang hàm chung để kết quả chấm đúng với prompt đang chạy.

### 2. Cổng PostgreSQL

`docker-compose.yml` dùng `127.0.0.1:${POSTGRES_PORT:-5432}:5432`. Bản cửa hàng đặt trong `.env`:

```text
COMPOSE_PROJECT_NAME=rag-shop
POSTGRES_PORT=5434
```

Tên project quyết định tên volume, nên đặt sai có thể trỏ nhầm sang database khác. Script khởi động và sao lưu vì vậy ghi rõ `-p` như bản nội bộ đang làm. Cổng trong `DATABASE_URL` phải khớp `POSTGRES_PORT`.

### 3. nginx cho bản chỉ có khách

Thêm `deploy/nginx.guest.conf`, dùng cùng lúc được với `deploy/nginx.conf`:

- Mọi biến và vùng giới hạn có tiền tố riêng. `limit_req_status` chuyển vào khối `server` ở cả hai file.
- Chỉ mở `POST` và `OPTIONS /v1/query`, cùng `GET /health/ready`. Đường dẫn khác trả 404, gồm đăng nhập và quản lý tài liệu. Quản trị bản cửa hàng thực hiện ngay trên máy chủ qua cổng 8001.
- Giữ mức 30 câu mỗi phút theo IP và 5 câu mỗi phút cho mọi khách, chỉnh được riêng.
- Xóa header `Authorization` trước khi chuyển tới API, để mọi yêu cầu từ ngoài đều là khách. Mức chung của khách vì vậy tính mọi `POST`, không dựa vào header này như `deploy/nginx.conf`.

### 4. Tài liệu

- `.env.example`, `README.md`: `CONFIG_DIR` và `POSTGRES_PORT`.
- `deploy/MAC.md`: mục "Chạy thêm một bản".
- `docs/OPERATIONS.md`: RAM và hạn mức Groq khi chạy nhiều bản.
- `CHANGELOG.md`: một dòng `Added` trong `Unreleased`.

## Triển khai

Mỗi bước chỉ làm khi bước trước đạt. Sao lưu bản nội bộ trước bước 2.

1. **Phát hành mã** có các thay đổi trên, không đổi máy chủ nào.
2. **Chuyển bản nội bộ:** tạo thư mục `config/` trong thư mục vận hành với `datasets.yaml` ở trên. Trả file `config/datasets.yaml` về bản trong Git, cập nhật mã, đặt `CONFIG_DIR`, khởi động lại. Danh sách dữ liệu dạng bảng phải giống trước khi chuyển.
3. **Dựng bản cửa hàng** trên cổng 8001, chưa mở ra ngoài: database trống, chạy migration, tạo Admin, rồi nạp tài liệu cửa hàng.
4. **Đo khi cả hai cùng chạy:** RAM, và thời gian trả lời khi hai bên cùng hỏi.
5. **Mở tên miền:** thêm khối nginx và một dòng `ingress` trong cấu hình tunnel. Bản nội bộ gián đoạn vài giây khi tunnel khởi động lại.
6. **Bật chat trên web** bằng biến địa chỉ API của web, khi đã đủ điều kiện ghi trong tài liệu chat của web.

**Quay lại:** để trống biến địa chỉ API của web và deploy lại web để tắt chat. Bản cửa hàng có thể dừng hẳn mà không ảnh hưởng bản nội bộ. Với bản nội bộ, quay về commit cũ, đặt lại thay đổi cũ trong `config/datasets.yaml` và bỏ `CONFIG_DIR`; thay đổi này không có migration.

## Giới hạn chấp nhận

- **RAM và GPU:** mỗi bản nạp riêng khoảng 4,5 GB model. Trên máy 16 GB hai bản có thể tranh GPU, và reranking vốn là điểm nghẽn. Nếu bước 4 cho thấy máy phải dùng swap liên tục, hoặc một câu hỏi vượt 60 giây (giới hạn chờ của web), thì đặt `RERANK_ENABLED=false` cho bản cửa hàng và đo lại chất lượng, hoặc chuyển bản đó sang máy khác.
- **Groq:** hạn mức tính theo tổ chức, nên hai API key trong cùng tổ chức vẫn chung lượt. Gói hiện tại đủ khoảng 100 câu mỗi ngày cho cả hai bản. `GUEST_DAILY_LIMIT` là cách giữ phần cho bản nội bộ. Key riêng cho mỗi bản vẫn có ích để thu hồi riêng.
- **Cùng một máy, nginx và tunnel:** máy tắt thì cả hai bản dừng.
- **Đổi model embedding** cho riêng một bản cần nạp lại toàn bộ tài liệu của bản đó, và chiều vector phải khớp migration.

## Kiểm tra

**Unit test**

- Không đặt `CONFIG_DIR`: mọi file cấu hình và prompt giống hệt hiện nay.
- Ghép nhiều cấp, thay danh sách, xóa bằng `null`, thứ tự ưu tiên với `RERANK_ENABLED`.
- Prompt được thay ở cả hỏi tài liệu và hỏi dữ liệu bảng.
- Mỗi trường hợp từ chối khởi động có một test, và thông báo nêu đúng file, đúng mục.

**Trên máy**

- `nginx -t` đạt khi nạp cả hai file; các đường dẫn quản trị trả 404 qua tên miền của cửa hàng.
- Yêu cầu có header `Authorization` gửi qua tên miền cửa hàng vẫn được xử lý như khách.
- Hỏi bản cửa hàng một câu chỉ có trong tài liệu nội bộ: trả `insufficient_evidence`.
- Dừng bản cửa hàng: bản nội bộ vẫn trả lời.
- Khôi phục thử bản sao lưu của bản cửa hàng vào một database tạm.

## Quyết định đi kèm

Đề xuất của người viết, được duyệt cùng thiết kế:

1. Cấu hình riêng nằm ngoài repo, vì repo công khai. Đổi lại, thay đổi ở đó không qua PR, nên script sao lưu phải gồm cả thư mục `config/`.
2. Tên miền cửa hàng chỉ mở đường hỏi đáp; quản lý tài liệu cửa hàng làm trên máy chủ, không qua `rag_web`.
3. Ghi sai cấu hình thì bản đó không khởi động, thay vì chạy tiếp với mặc định.
