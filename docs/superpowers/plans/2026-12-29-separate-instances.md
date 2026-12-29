# Kế hoạch: một repo, nhiều bản chạy với cấu hình riêng

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Mỗi bản chạy có cấu hình, prompt và database riêng mà không sửa file trong Git.

**Architecture:** `app/config.py` ghép `CONFIG_DIR` lên `config/`, kiểm tra và tìm prompt. Cổng PostgreSQL lấy từ `.env`. nginx có thêm một file mẫu cho bản chỉ có khách.

**Tech Stack:** Python 3.11+, pydantic-settings, PyYAML, unittest, Docker Compose, nginx.

**Spec:** [2026-12-29-separate-instances-design.md](../specs/2026-12-29-separate-instances-design.md)

## Global Constraints

- Không đặt `CONFIG_DIR` và `POSTGRES_PORT` thì mọi thứ như bản 0.7.0.
- Repo công khai: không ghi tên miền thật, đường dẫn cá nhân hay secret.
- Nhánh `feature/config-dir` từ `origin/develop`; comment và commit bằng tiếng Anh, tài liệu bằng tiếng Việt; tối đa 5 file mỗi commit.
- Không gọi Groq, không đụng máy chủ đang chạy.

## Review Focus

1. File đặt sai chỗ, ví dụ `rag_answer.md` ngoài `prompts/`: từ chối, không lặng lẽ bỏ qua (Task 1).
2. `models.yaml` riêng trỏ tới prompt không có: báo khi khởi động, không đợi tới câu hỏi đầu tiên (Task 1).
3. File YAML chỉ có comment: coi như không đổi gì (Task 1).
4. Danh sách sai kiểu phần tử, ví dụ `rrf_weights: [a, b]`: từ chối (Task 1).
5. File phụ như `.DS_Store`, `retrieval.yaml.bak`, `README.md`: bỏ qua (Task 1).

### Task 1: `CONFIG_DIR`

**Files:** Modify `app/config.py`, `app/pipeline.py`, `app/structured_query.py`, `app/main.py`, `evaluation/judge_answers.py`, `.env.example`. Test `tests/test_config.py`.

**Interfaces (Produces):**

- `class ConfigError(ValueError)`; thông báo gồm tên file và mục có dấu chấm, ví dụ `retrieval.yaml: context_top is not a known setting`.
- `Settings.config_dir: str = ""`
- `load_config(name: str) -> dict`: đã ghép và kiểm tra.
- `load_prompt(path: str) -> str`: `path` như trong `models.yaml`.
- `check_config() -> list[str]`: kiểm tra toàn bộ, trả tên các file đang ghi đè, đã sắp xếp.

- [ ] Viết test cho từng quy tắc ghép, từng trường hợp từ chối trong thiết kế và năm mục Review Focus; test prompt qua `Pipeline.prompt` và `StructuredQuery.prompt`; test `lifespan` dừng khi `check_config` báo lỗi. Chạy, thấy fail.
- [ ] Cài đặt. `lifespan` gọi `check_config` sau khi cấu hình log, trước khi nạp model, rồi ghi tên file. `python -m app.config` in kết quả, thoát mã 1 khi sai.
- [ ] `.venv/bin/python -m unittest discover -s tests -q` pass. Commit hai lần: phần đọc cấu hình, rồi phần gọi nó.

### Task 2: Cổng PostgreSQL

**Files:** Modify `docker-compose.yml`, `.env.example`.

- [ ] Đổi cổng thành `127.0.0.1:${POSTGRES_PORT:-5432}:5432`.
- [ ] `docker compose config` cho 5432 khi không đặt, và 5434 với tên project riêng khi đặt trong `.env`. Commit.

### Task 3: nginx cho bản chỉ có khách

**Files:** Create `deploy/nginx.guest.conf`. Modify `deploy/nginx.conf`.

- [ ] Viết file theo mục 3 của thiết kế, chuyển `limit_req_status` vào `server`.
- [ ] Chạy nginx tạm trên cổng khác với cả hai file và hai API giả. Kiểm tra: đúng API theo tên miền; `/v1/auth/login`, `/v1/documents`, `/docs`, `GET /v1/query` trả 404 ở bản khách; `Authorization` không tới API; quá mức thì 429 kèm CORS; giới hạn của bản này không ăn vào bản kia. Commit.

### Task 4: Tài liệu

**Files:** Modify `README.md`, `deploy/MAC.md`, `docs/OPERATIONS.md`, `CHANGELOG.md`.

- [ ] Viết theo mục 4 của thiết kế. Commit.

### Task 5: Hoàn tất

- [ ] Một người review mới đọc toàn nhánh; sửa điểm đúng.
- [ ] Đưa `origin/develop` vào nhánh, chạy toàn bộ test, push. Không tạo PR, không phát hành.

Phần "Triển khai" của thiết kế bắt đầu sau khi mã được phát hành và chủ dự án yêu cầu.
