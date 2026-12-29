# Chạy API trên máy Mac

Dành cho chạy thử hoặc nhóm nhỏ. Web nằm trên Vercel, API chạy trên máy Mac và ra Internet qua Cloudflare Tunnel, không mở cổng trên router. Máy chủ Ubuntu xem [README.md](README.md).

```text
Trình duyệt ─┬─ rag.example.com ── Vercel (web)
             └─ api.example.com ── Cloudflare Tunnel ── nginx :8081 ── API :8000
```

Khi máy Mac tắt hoặc mất mạng, web vẫn mở được nhưng không đăng nhập và hỏi đáp được. Công suất đo trên Apple M1 16 GB ở [OPERATIONS.md](../docs/OPERATIONS.md).

## 1. Cần có

- Các bước cài đặt trong [README chính](../README.md) đã xong, Docker đang chạy.
- Domain dùng nameserver của Cloudflare. Dùng tên một cấp như `api.example.com`, vì chứng chỉ miễn phí không gồm `api.rag.example.com`.
- Được chủ dữ liệu đồng ý: nội dung đi qua Cloudflare, ngoài phần gửi tới Groq.

Không dùng tunnel tạm `trycloudflare.com`: nó không hỗ trợ SSE, là cách web nhận câu trả lời.

Các lệnh chạy trong thư mục `rag_platform`. Thay `rag.example.com` bằng địa chỉ web và `api.example.com` bằng domain của API.

## 2. Cấu hình API

Thêm vào `.env`. Chỉ chạy một lần; nếu `.env` đã có các dòng này thì sửa trực tiếp:

```bash
printf '\nJWT_SECRET=%s\nPRELOAD_MODELS=true\nCORS_ORIGINS=https://rag.example.com\n' "$(openssl rand -hex 32)" >> .env
```

Đổi mật khẩu PostgreSQL mặc định, rồi đặt `DATABASE_URL=postgresql://rag:MAT-KHAU-MOI@127.0.0.1:5432/rag` trong `.env`. Mật khẩu chỉ nên gồm chữ và số:

```bash
docker compose exec postgres psql -U rag -d rag -c '\password rag'
```

Tạo hai Admin. Trang đăng nhập mở công khai nên tránh tên dễ đoán, vì người lạ có thể cố tình nhập sai để khóa tài khoản:

```bash
.venv/bin/python -m app.auth create-user --username TEN-ADMIN --role Admin
```

Chạy API. `caffeinate` giữ máy không ngủ khi API còn chạy:

```bash
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 caffeinate -is .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 3. nginx

nginx giới hạn tần suất theo IP. Sau tunnel, mọi yêu cầu đều đến từ `127.0.0.1`, nên bản cho máy Mac phải lấy IP thật từ header `CF-Connecting-IP`. Nếu không, tất cả người dùng chung một hạn mức.

```bash
brew install nginx cloudflared
```

Điền hai địa chỉ ở dòng đầu:

```bash
WEB=rag.example.com API=api.example.com; sed -e "s|https://rag.example.com|https://$WEB|" -e "s|api.example.com|$API|" -e 's|listen 80;|listen 127.0.0.1:8081;|' -e '/listen \[::\]:80;/d' -e 's|server_tokens off;|server_tokens off; set_real_ip_from 127.0.0.1; real_ip_header CF-Connecting-IP;|' deploy/nginx.conf > "$(brew --prefix)/etc/nginx/servers/rag.conf"
```
```bash
nginx -t && brew services start nginx
```

## 4. Cloudflare Tunnel

```bash
cloudflared tunnel login
```
```bash
cloudflared tunnel create rag
```

Tạo `~/.cloudflared/config.yml`, thay `<UUID>` bằng mã vừa in ra và `<user>` bằng tên người dùng trên máy:

```yaml
tunnel: <UUID>
credentials-file: /Users/<user>/.cloudflared/<UUID>.json
ingress:
  - hostname: api.example.com
    service: http://127.0.0.1:8081
  - service: http_status:404
```
```bash
cloudflared tunnel ingress validate
```
```bash
cloudflared tunnel route dns rag api.example.com
```
```bash
cloudflared tunnel run rag
```

Không đặt Cloudflare Access trước API. Web ở địa chỉ khác và không gửi cookie của Access, nên lời gọi API sẽ bị chặn.

## 5. Web trên Vercel

1. Đặt `VITE_API_BASE_URL=https://api.example.com` cho Production rồi deploy. Đổi giá trị này thì phải deploy lại.
2. Thêm `rag.example.com` ở **Settings → Domains**. Vercel hiện một bản ghi CNAME.
3. Trong Cloudflare DNS, tạo bản ghi đó với chế độ **DNS only**. Bản ghi của API giữ **Proxied**.

Gói Hobby của Vercel chỉ dành cho mục đích cá nhân, phi thương mại.

## 6. Kiểm tra

```bash
curl https://api.example.com/health/ready
```

Kết quả đúng là `{"status":"ready"}`. Sau đó làm theo mục "Kiểm tra sau deploy" trong tài liệu triển khai của web.

| Triệu chứng | Xem |
|---|---|
| Lỗi 502 | API ở cổng 8000 hoặc nginx ở cổng 8081 chưa chạy |
| Web báo không kết nối được, `curl` vẫn chạy | `CORS_ORIGINS` và địa chỉ web trong `rag.conf` phải là `https://rag.example.com`, không có `/` ở cuối |
| Lỗi 524 | Cloudflare ngắt sau 125 giây. Câu trả lời dạng stream có tín hiệu giữ kết nối mỗi 15 giây |

Nhấn `Ctrl+C` ở lệnh `cloudflared tunnel run rag` là ngắt truy cập từ ngoài.

## Chạy thêm một bản

Mỗi bản có thư mục mã, `.env`, database và cấu hình riêng, dùng chung nginx và tunnel. Ví dụ dưới đây là bản chỉ trả lời khách cho web `https://shop.example.com`, qua `chat-api.example.com`. Mỗi bản nạp riêng khoảng 4,5 GB model; xem [OPERATIONS.md](../docs/OPERATIONS.md#nhiều-bản-trên-một-máy) trước khi làm.

1. Clone repo vào thư mục mới, chuyển tới tag muốn chạy (`git checkout vX.Y.Z`), rồi chỉ tạo `.venv` và cài thư viện bằng hai lệnh đầu của [README chính](../README.md#chuẩn-bị). **Chưa chạy `docker compose` hay `app.migrate`**: khi chưa có `.env`, hai lệnh này có thể trỏ vào database của bản đang chạy. Chép model đã tải từ bản cũ bằng `cp -Rc <bản-cũ>/.cache .cache`; trên ổ APFS cách này gần như không tốn thêm chỗ.
2. Tạo `.env` riêng. Không dùng lại `JWT_SECRET` hay mật khẩu database của bản kia:

   ```text
   COMPOSE_PROJECT_NAME=rag-shop
   POSTGRES_PORT=5434
   POSTGRES_PASSWORD=MAT-KHAU-MOI
   DATABASE_URL=postgresql://rag:MAT-KHAU-MOI@127.0.0.1:5434/rag
   CONFIG_DIR=/duong-dan-tuyet-doi/toi/rag-shop-config
   GUEST_QUESTIONS=true
   GUEST_DAILY_LIMIT=50
   GUEST_ADDRESS_DAILY_LIMIT=10
   CORS_ORIGINS=https://shop.example.com
   PRELOAD_MODELS=true
   ```

   Thêm `GROQ_API_KEY` và `JWT_SECRET`.
3. Khởi động database, rồi kiểm tra tên trước khi đi tiếp. Tên phải là `rag-shop-postgres-1`, cổng 5434:

   ```bash
   docker compose -f docker-compose.yml -f deploy/compose.server.yml up -d --wait
   ```
   ```bash
   docker compose ps
   ```
4. Chạy `.venv/bin/python -m app.migrate`, tạo Admin, nạp tài liệu. **Mọi tài liệu public đều có thể lọt vào câu trả lời cho khách.**
5. Chạy API như mục 2, đổi thành `--port 8001`.
6. Thêm nginx cho bản này:

   ```bash
   WEB=shop.example.com API=chat-api.example.com; sed -e "s|https://shop.example.com|https://$WEB|" -e "s|chat-api.example.com|$API|" -e 's|listen 80;|listen 127.0.0.1:8081;|' -e '/listen \[::\]:80;/d' -e 's|server_tokens off;|server_tokens off; set_real_ip_from 127.0.0.1; real_ip_header CF-Connecting-IP;|' deploy/nginx.guest.conf > "$(brew --prefix)/etc/nginx/servers/rag-guest.conf"
   ```

   nginx báo `limit_req_status` bị trùng thì `rag.conf` được tạo từ bản cũ: chuyển dòng `limit_req_status 429;` vào trong khối `server`. Phải nạp lại nginx trước bước 7; nếu không, tên miền mới sẽ đi vào bản nội bộ:

   ```bash
   nginx -t && nginx -s reload
   ```

   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: chat-api.example.com' http://127.0.0.1:8081/v1/documents
   ```

   Lệnh sau phải in `404`. In `401` nghĩa là yêu cầu đang đi vào bản nội bộ.
7. Thêm `chat-api.example.com` vào `ingress` trong `~/.cloudflared/config.yml`, phía trên dòng `http_status:404`, chạy `cloudflared tunnel route dns rag chat-api.example.com` rồi khởi động lại tunnel. Bản đang chạy bị ngắt vài giây.

Tên miền này chỉ mở `/v1/query` và `/health/ready`. Đăng nhập và quản lý tài liệu làm trên máy chủ, qua `http://127.0.0.1:8001`. Sao lưu gồm database, `data/` và thư mục `CONFIG_DIR` của từng bản.

## Hạn chế

- API và tunnel chạy trong terminal, khởi động lại máy là dừng. Chưa có cấu hình `launchd`.
- Tránh EasyOCR trên máy 16 GB: một trang scan đã dùng 9–14 GB bộ nhớ trong phép thử.
- Sao lưu sang máy khác theo [OPERATIONS.md](../docs/OPERATIONS.md).

## Đã thử tới đâu

| Phần | Ngày 2026-12-23 |
|---|---|
| Cấu hình nginx ở mục 3 | Đạt với nginx 1.24 trong Docker và API giả: giới hạn đăng nhập tính riêng từng IP, lỗi 429 có header CORS, `/docs` bị chặn |
| nginx cài bằng Homebrew, Cloudflare Tunnel, Vercel, domain | Chưa thử |
