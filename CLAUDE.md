# RAG Platform

Backend FastAPI hỏi đáp trên tài liệu, dùng PostgreSQL với pgvector, model cục bộ để tìm kiếm và Groq để viết câu trả lời. Web nằm ở repo `rag_web`, thư mục cạnh repo này.

## Git: bắt buộc

- `main` là bản máy chủ chạy, chỉ nhận PR từ `develop`. `develop` nhận PR từ nhánh làm việc. Không commit hoặc push trực tiếp lên hai nhánh này, không force-push.
- Mỗi việc một nhánh, tách từ `origin/develop` mới nhất, đặt tên `<loại>/<tên-ngắn>` với loại là `feature`, `fix`, `refactor`, `test`, `docs` hoặc `chore`.
- Mỗi commit một thay đổi logic, thường 1–3 file, tối đa 5. Stage theo tên file, không dùng `git add .`. Tiêu đề theo Conventional Commits, viết bằng tiếng Anh.

### Claude tự làm và phải hỏi

| Việc | Claude |
|---|---|
| Tạo nhánh làm việc từ `origin/develop`, commit, push nhánh đó | Tự làm, không cần hỏi |
| Tạo PR, merge PR, xóa nhánh trên GitHub, đưa lên `main` | Chỉ khi người dùng yêu cầu |
| Push trực tiếp lên `main` hoặc `develop`, force-push | Không làm |

Trước khi tự push, Claude phải:

- Đưa `origin/develop` mới nhất vào nhánh, rồi chạy toàn bộ kiểm thử và thấy pass. Fail hoặc không chạy được thì không push và báo lý do.
- Xem lại toàn bộ thay đổi so với `origin/develop`. Có secret, mật khẩu, dữ liệu cá nhân hoặc tài liệu chưa chắc được công khai thì dừng và hỏi.
- Chỉ đưa vào thay đổi của việc đang làm. Thay đổi chưa commit của người khác hoặc phiên khác để nguyên; nếu thư mục đang có những thay đổi đó thì làm trong `git worktree` riêng.

Push xong, Claude báo tên nhánh, kết quả kiểm thử và link tạo PR vào `develop`.

## Kiểm thử

```bash
.venv/bin/python -m unittest discover -s tests -q
```

Không gọi Groq và không cần database.
