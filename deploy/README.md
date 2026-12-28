# Cài trên máy chủ riêng

Ubuntu 24.04. PostgreSQL chạy bằng Docker Compose, API chạy bằng systemd, nginx lo HTTPS và giới hạn tần suất. Chạy trên máy Mac xem [MAC.md](MAC.md).

```text
Trình duyệt ── HTTPS ── nginx :443 ── 127.0.0.1:8000 API ── 127.0.0.1:5432 PostgreSQL
```

## 1. Cần có

| Mục | Mức |
|---|---|
| RAM | 16 GB. Riêng model chiếm khoảng 4,6 GB |
| Ổ đĩa trống | 40 GB. Riêng model khoảng 6 GB |
| GPU | Nên có. Không có thì reranking chậm; xem mục 7 |
| Domain | Ví dụ `api.example.com`, bản ghi A trỏ về máy chủ |
| Cổng mở ra ngoài | 80, 443 và SSH. Không mở 5432, 8000 |

Trong các lệnh dưới, thay `api.example.com` bằng domain của API và `https://rag.example.com` bằng địa chỉ web trên Vercel.

## 2. Phần mềm và mã nguồn

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-v2 nginx certbot python3-certbot-nginx python3-venv git libgl1 libglib2.0-0
```
```bash
sudo useradd --system --create-home --shell /bin/bash rag
```
```bash
sudo git clone <địa chỉ repo rag_platform> /opt/rag_platform && sudo chown -R rag:rag /opt/rag_platform
```

Các lệnh bắt đầu bằng `sudo -u rag` chạy trong `/opt/rag_platform`.

```bash
cd /opt/rag_platform && sudo -u rag python3 -m venv .venv
```

Chỉ khi máy chủ không có GPU, cài trước bản PyTorch nhẹ:

```bash
sudo -u rag .venv/bin/pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
```
```bash
sudo -u rag .venv/bin/pip install -e '.[retrieval,ocr-easy]'
```

## 3. Cấu hình

Lệnh sau tạo `.env` với mật khẩu ngẫu nhiên. Chỉ chạy một lần, vì nó ghi đè tệp cũ:

```bash
sudo -u rag sh -c 'umask 077; p=$(openssl rand -hex 24); printf "GROQ_API_KEY=\nJWT_SECRET=%s\nPOSTGRES_PASSWORD=%s\nDATABASE_URL=postgresql://rag:%s@127.0.0.1:5432/rag\nPRELOAD_MODELS=true\nLOG_LEVEL=INFO\nCORS_ORIGINS=\n" "$(openssl rand -hex 32)" "$p" "$p" > .env'
```

Mở `.env` bằng `sudo -u rag nano .env`, điền `GROQ_API_KEY` và `CORS_ORIGINS=https://rag.example.com`. Địa chỉ web không có `/` ở cuối.

## 4. Database, model và tài khoản

```bash
sudo docker compose -f docker-compose.yml -f deploy/compose.server.yml up -d --wait
```
```bash
sudo -u rag .venv/bin/python -m app.migrate
```

Tải toàn bộ model, khoảng 6 GB. Sau bước này dịch vụ không cần tải gì thêm:

```bash
sudo -u rag .venv/bin/python deploy/warm_models.py
```

Tạo hai Admin, phòng khi một tài khoản bị khóa. Lệnh sẽ hỏi mật khẩu:

```bash
sudo -u rag .venv/bin/python -m app.auth create-user --username admin --role Admin
```

## 5. Dịch vụ và HTTPS

```bash
sudo -u rag mkdir -p data .cache && sudo cp deploy/rag-platform.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now rag-platform
```
```bash
sudo sed -e 's|https://rag.example.com|https://DIA-CHI-WEB|' -e 's|api.example.com|DOMAIN-API|' deploy/nginx.conf | sudo tee /etc/nginx/conf.d/rag.conf >/dev/null && sudo nginx -t && sudo systemctl reload nginx
```
```bash
sudo certbot --nginx -d DOMAIN-API --redirect
```

certbot tự gia hạn chứng chỉ. Mở tường lửa:

```bash
sudo ufw allow OpenSSH && sudo ufw allow 'Nginx Full' && sudo ufw enable
```

## 6. Kiểm tra

```bash
curl -i https://DOMAIN-API/health/ready
```

Kết quả đúng là `200` và `{"status":"ready"}`. Sau đó đặt `VITE_API_BASE_URL=https://DOMAIN-API` trên Vercel, deploy lại web và làm theo mục "Kiểm tra sau deploy" trong tài liệu triển khai của web.

| Triệu chứng | Xem |
|---|---|
| Dịch vụ không lên | `journalctl -u rag-platform -n 50` |
| Web báo không kết nối được, `curl` vẫn chạy | `CORS_ORIGINS` trong `.env` và địa chỉ web trong `/etc/nginx/conf.d/rag.conf` phải trùng địa chỉ web, gồm cả `https://` |
| Web báo thao tác quá nhanh | Giới hạn tần suất, mục 7 |
| Tài liệu đứng ở "Đang chờ" sau khi khởi động lại | `sudo -u rag env HF_HUB_OFFLINE=1 .venv/bin/python -m app.documents resume-queued` |

## 7. Điều chỉnh

- **Giới hạn mỗi địa chỉ IP:** 10 lượt đăng nhập và 30 câu hỏi mỗi phút, chung là 10 yêu cầu mỗi giây. Cả văn phòng dùng chung một IP thì tính chung; khi đông người cần tăng `rate` trong `nginx.conf`.
- **Giới hạn tổng của khách:** khi bật `GUEST_QUESTIONS`, mọi người chưa đăng nhập dùng chung 5 câu hỏi mỗi phút, cho phép dồn thêm 5 câu một lúc. Đổi ở zone `rag_guests` trong `nginx.conf`. Người đã đăng nhập không bị tính vào đây. Một khách hỏi liên tục có thể dùng hết phần của các khách khác. nginx không giới hạn được theo ngày: mức này vẫn cho tới khoảng 7.200 câu mỗi ngày, nên phải so với hạn mức Groq trước khi mở.
- **Không có GPU:** nếu trả lời quá chậm, đặt `RERANK_ENABLED=false` trong `.env` rồi chạy `sudo systemctl restart rag-platform`. Nhanh hơn nhưng tìm đúng trang ít hơn một chút; số đo ở [OPERATIONS.md](../docs/OPERATIONS.md).

## 8. Cập nhật

Sao lưu trước theo [OPERATIONS.md](../docs/OPERATIONS.md), rồi:

```bash
sudo -u rag git pull && sudo -u rag .venv/bin/pip install -e '.[retrieval,ocr-easy]' && sudo -u rag .venv/bin/python -m app.migrate && sudo systemctl restart rag-platform
```

## Đã thử tới đâu

| Phần | Ngày 2026-12-23 |
|---|---|
| `nginx.conf` | Đạt với nginx 1.24 và API giả: CORS cho cả lỗi do nginx tạo, stream đến từng phần, tệp 51 MiB qua được, 60 MiB bị chặn, giới hạn đăng nhập. Ngày 2026-12-28: giới hạn tổng của khách, không ảnh hưởng người đã đăng nhập |
| `warm_models.py` | Đạt trên máy Mac với model đã có sẵn, không dùng mạng |
| `compose.server.yml` | Cú pháp đúng, dừng khi thiếu mật khẩu |
| `rag-platform.service`, certbot, tường lửa, tải model từ đầu | Chưa thử, cần máy chủ thật |
