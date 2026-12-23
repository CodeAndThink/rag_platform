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
| Tăng version, gắn tag, tạo GitHub Release | Chỉ khi người dùng yêu cầu |
| Push trực tiếp lên `main` hoặc `develop`, force-push | Không làm |

Trước khi tự push, Claude phải:

- Đưa `origin/develop` mới nhất vào nhánh, rồi chạy toàn bộ kiểm thử và thấy pass. Fail hoặc không chạy được thì không push và báo lý do.
- Xem lại toàn bộ thay đổi so với `origin/develop`. Có secret, mật khẩu, dữ liệu cá nhân hoặc tài liệu chưa chắc được công khai thì dừng và hỏi.
- Chỉ đưa vào thay đổi của việc đang làm. Thay đổi chưa commit của người khác hoặc phiên khác để nguyên; nếu thư mục đang có những thay đổi đó thì làm trong `git worktree` riêng.

Push xong, Claude báo tên nhánh, kết quả kiểm thử và link tạo PR vào `develop`.

## Version và changelog

- Số version chỉ ghi ở `pyproject.toml`, theo SemVer. `fix` tăng số cuối, `feat` tăng số giữa. Khi còn ở `0.x`, thay đổi phá vỡ API hoặc cấu hình cũng tăng số giữa.
- PR thay đổi điều người dùng API hoặc người vận hành nhận thấy thì thêm một dòng vào `Unreleased` trong `CHANGELOG.md`, viết bằng tiếng Việt, dưới `Added`, `Changed`, `Fixed` hoặc `Removed`. PR chỉ có `docs`, `test`, `refactor` hoặc `chore` thì không cần.
- PR thường không tăng version. Khi phát hành:
  1. Tạo nhánh `chore/release-X.Y.Z` từ `origin/develop`. Tăng version, đổi `Unreleased` thành `[X.Y.Z] - YYYY-MM-DD` và thêm mục `Unreleased` trống phía trên. PR vào `develop`.
  2. PR từ `develop` vào `main`.
  3. Merge xong thì gắn tag `vX.Y.Z` lên commit merge trên `main`.

## Kiểm thử

```bash
.venv/bin/python -m unittest discover -s tests -q
```

Không gọi Groq và không cần database.
