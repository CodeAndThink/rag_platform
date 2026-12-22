# Giai đoạn 6: tài khoản nội bộ, phân quyền và tài liệu private

Trạng thái: đã duyệt ngày 2026-12-22.

**Mục đích.** Chỉ Admin được thêm, xóa và đọc tài liệu private. User chỉ thấy tài liệu public.

**Phương án.** Đã cân nhắc tài khoản nội bộ và SSO (OIDC). Chọn tài khoản nội bộ vì triển khai và kiểm thử được ngay. Đổi lại phải tự quản lý mật khẩu. Phân quyền chỉ phụ thuộc `Principal`, nên có thể thay nguồn danh tính sau.

**Quy tắc**
- Tài khoản tạo bằng CLI. Mật khẩu băm Argon2. `POST /v1/auth/login` trả JWT HS256 ngắn hạn.
- Token không chứa role. Role, trạng thái khóa và phiên bản token đọc từ database ở mỗi request. Đổi mật khẩu làm token cũ mất hiệu lực.
- `JWT_SECRET` bắt buộc, tối thiểu 32 ký tự, không có giá trị mặc định.
- Mọi API trừ health và login cần token (401). User gọi thao tác quản trị nhận 403.
- User mở tài liệu private nhận 404 giống tài liệu không tồn tại, theo API_SPEC.
- Upload qua API bắt buộc có `visibility`. Trùng nội dung nhưng khác visibility trả 409, không tự đổi quyền.
- Quyền lọc trong SQL ở Dense, BM25 và mở rộng ngữ cảnh. Mặc định của các hàm là chỉ public.
- Xác nhận xóa phải do chính Admin đã tạo yêu cầu.
- Audit log ghi upload, yêu cầu xóa, xác nhận xóa và truy cập bị từ chối. Thao tác ghi và audit nằm trong cùng transaction.

- Lần sai mật khẩu liên tiếp thứ 6 khóa đăng nhập. User khóa đến khi được mở, Admin tự mở sau 15 phút. Bổ sung ngày 2026-12-22.
- Mọi lỗi dùng khung `error` với `code` cố định và `message` dự phòng.
- Admin quản lý tài khoản qua `/v1/users`, luôn còn ít nhất một Admin hoạt động.
- Private sang public cần xác nhận hai bước. Public sang private có hiệu lực ngay.

**Ngoài phạm vi.** giới hạn đăng nhập theo IP, retry tool (chưa có tool do mô hình gọi, chuyển sang giai đoạn 8).
