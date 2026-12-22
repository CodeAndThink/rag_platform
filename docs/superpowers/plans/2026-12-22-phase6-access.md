# Kế hoạch triển khai phân quyền giai đoạn 6

**Spec:** `docs/superpowers/specs/2026-12-22-phase6-access-design.md`

1. **Danh tính** — `migrations/008_access_control.sql`, `app/auth.py`, `config/auth.yaml`, `tests/test_auth.py`. Kiểm tra token hết hạn, sai chữ ký, bị khóa, sai phiên bản, thiếu secret.
2. **API tài liệu** — `app/document_api.py`, `app/documents.py`, `tests/test_documents_api.py`. Kiểm tra 401, 403, 404 cho private, 409 khi khác visibility, xóa theo người yêu cầu.
3. **Hỏi đáp** — `app/storage.py`, `app/pipeline.py`, `app/main.py`. `include_private=False` mặc định; query và SSE cùng truyền quyền.
4. **Tích hợp** — `evaluation/check_phase6_access.py` chạy trên PostgreSQL thật, ghi lại context gửi tới LLM để chứng minh User không nhận nội dung private.
5. **Tài liệu** — README, API_SPEC, SPEC, PHASE6_REPORT, IMPLEMENTATION_STATUS.
