# Kết quả giai đoạn 6

## Hỏi đáp và SSE

`POST /v1/query` trả kết quả JSON. `POST /v1/query/stream` phát `meta`, các sự kiện `delta` khi có nội dung phù hợp, rồi `answer`, `citations`, `done`. `answer` chứa toàn bộ câu cuối cùng. Giao diện có thể ghép `delta` rồi dùng `answer` để đối chiếu hoặc thay thế, tránh hiển thị lặp.

Mỗi phần trả lời chỉ được phát khi đã nhận danh sách ID nguồn thuộc context. Nếu mô hình đổi thứ tự trường JSON hoặc nhà cung cấp gửi toàn bộ nội dung một lần, số `delta` có thể ít hoặc không có. Khi luồng lỗi, API phát `error` và đóng luồng. Giao diện nên bỏ phần trả lời dở trong trường hợp này.

Giới hạn câu hỏi là 512 token. `X-Request-ID` được trả trong header và dùng làm `trace_id`. Khi không có ID hợp lệ trong request, server tạo ID mới.

## Tài khoản và phân quyền

Đăng nhập qua `POST /v1/auth/login` để nhận JWT ngắn hạn. Token không chứa role. Mỗi request đọc role, trạng thái khóa và phiên bản token từ database, nên khóa tài khoản hoặc đổi mật khẩu có hiệu lực ngay.

| Hành động | Admin | User |
|---|---|---|
| Đọc và hỏi đáp tài liệu public | Có | Có |
| Đọc và hỏi đáp tài liệu private | Có | 404 khi đọc, thiếu căn cứ khi hỏi |
| Tải lên, xử lý lại, xóa | Có | 403 |

Lần sai mật khẩu liên tiếp thứ 6 khóa đăng nhập. User chờ được mở, Admin tự mở sau 15 phút. Số lần sai được cộng trước khi kiểm tra mật khẩu nên gửi song song không vượt được giới hạn. Mỗi lần khóa được ghi vào `audit_log`.

Quyền được lọc trong SQL ở Dense, BM25 và mở rộng ngữ cảnh. Dense dùng quét HNSW lặp để tài liệu private không chiếm chỗ kết quả public. `audit_log` ghi upload, yêu cầu xóa, xóa và truy cập bị từ chối.

Admin quản lý tài khoản qua `/v1/users`. Hệ thống từ chối bỏ Admin đang hoạt động cuối cùng, kể cả khi hai yêu cầu đến cùng lúc.

## Khung lỗi

Mọi API và sự kiện `error` của SSE dùng cùng khung `{"error":{"code","message","trace_id"}}`. Lỗi Groq được tách theo nguyên nhân: vượt giới hạn, sai cấu hình, quá tải, quá thời gian và phản hồi sai. Lỗi kiểm tra dữ liệu nêu tên trường, không trả lại giá trị đã gửi.

## Vòng đời tài liệu

Chuyển sang private có hiệu lực ngay. Chuyển sang public cần yêu cầu và xác nhận như khi xóa. Chuyển lại private sẽ hủy các yêu cầu public chưa dùng.


Tạo yêu cầu qua `POST /v1/documents/{id}/delete-requests`. Gửi `confirmation_id` nhận được đến `POST /v1/documents/{id}/delete-confirmations` để xác nhận. Thời hạn mặc định 300 giây, chỉnh tại `config/documents.yaml`. Xác nhận hết hạn, đã dùng hoặc do Admin khác tạo trả 409. Lệnh DELETE trực tiếp trả 409.

## Retry

Lời gọi Groq có tối đa 3 lần thử lại khi lỗi tạm thời. Luồng đã nhận nội dung từ mô hình sẽ không tự gọi lại để tránh phát trùng. Hiện mô hình không gọi tool, nên retry tool chuyển sang giai đoạn 8, khi có tool đầu tiên.

## Kết quả

- 82/82 kiểm thử tự động đạt.
- 53/53 kiểm tra phân quyền đạt trên [pgvector](../../evaluation/phase6_access_results.json) và [ParadeDB](../../evaluation/phase6_access_parade_results.json). Phép thử đăng nhập thật và ghi lại context gửi tới mô hình. Mô hình được thay bằng bản giả lập, không gọi Groq. User không nhận nội dung private qua query, SSE, bộ lọc ID hoặc API tài liệu.
- [SSE thực tế](../../evaluation/phase6_results.json) ghi nhận hai câu hỏi, trích dẫn khớp nguồn và câu quá dài trả 413. Một câu có 112 sự kiện `delta`, câu còn lại nhận một phần từ nhà cung cấp.
- [Xác nhận xóa](../../evaluation/phase6_document_results.json) trả 202 khi tạo, 409 khi hết hạn, 200 khi xác nhận và 409 khi dùng lại.
- Đã kiểm tra nhập, thử lại và dọn tài liệu thử qua quy trình xác nhận mới.

```bash
.venv/bin/python -m unittest discover -s tests -q
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4 .venv/bin/python -m evaluation.check_phase6
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4 .venv/bin/python -m evaluation.check_phase6_documents
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=4 .venv/bin/python -m evaluation.check_phase6_access
```

Lệnh kiểm tra SSE gọi Groq và có thể tiêu thụ quota. Phép thử phân quyền tự tạo rồi xóa một database tạm trên máy chủ trong `DATABASE_URL`. Thêm `--pg-search` khi dùng ParadeDB.

## Còn mở

- Giới hạn đăng nhập tính theo tài khoản, chưa giới hạn theo địa chỉ IP.
- Tên bảng `document_delete_requests` nay lưu cả yêu cầu chuyển sang public, phân biệt bằng cột `action`.
