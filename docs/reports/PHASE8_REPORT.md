# Báo cáo giai đoạn 8

Phạm vi: hỏi dữ liệu dạng bảng bằng ngôn ngữ tự nhiên (Text-to-SQL), giảm số lần gọi mô hình và model dự phòng.

Dataset hiện tại là **dữ liệu bán hàng giả lập** gồm 2.400 đơn trong năm 2024–2025. Chưa nghiệm thu được trên nghiệp vụ thật.

## Luồng xử lý

1. Kiểm tra role được đọc dataset. Mặc định chỉ Admin.
2. Mô hình viết một câu `SELECT` từ mô tả view và cột.
3. Máy chủ kiểm tra cây cú pháp: chỉ các loại nút, hàm, view và cột đã khai báo. Giá trị lọc được đưa thành tham số.
4. Mô hình thứ hai so truy vấn với câu hỏi: chỉ số, kỳ, điều kiện và mức tổng hợp. Sai thì viết lại một lần.
5. Chạy bằng role chỉ đọc, transaction chỉ đọc, tối đa 3 giây và 50 dòng.
6. Mô hình viết câu trả lời. Máy chủ đối chiếu các số từ 3 chữ số trở lên với kết quả, rồi bộ kiểm tra căn cứ đọc lại.

Lỗi kết nối database được thử lại tối đa 5 lần. Truy vấn quá thời gian hoặc bị từ chối không được thử lại.

## Kết quả

| Phép thử | Kết quả |
|---|---|
| API, role và giới hạn trên PostgreSQL thật, cổng 5432 và 5433 | Đạt toàn bộ |
| Phát hiện truy vấn cố ý sai, gpt-oss-120b | 11/11 |
| Phát hiện truy vấn cố ý sai, qwen3.8-27b | 11/11 |
| 18 câu hỏi trọn luồng, hai model chính, 2026-12-23 | 17/18 đúng nội dung, không câu nào trả số sai |
| 8 câu hỏi trọn luồng, qwen3.8-27b | 7/8, câu còn lại hỏi thêm khi không cần |

Lượt đo đầu tiên đạt 11/13 và lộ hai câu có số liệu sai: lợi nhuận gộp được trả bằng doanh thu, và phần trăm chỉ tiêu bị tách theo tháng. Bước 4 được thêm vào vì lý do này. Sau đó:

- 17 câu được đo lại với gpt-oss-120b tới bước 4. Mọi truy vấn được chạy đều cho số khớp đáp án chuẩn, trừ một câu không ra dòng nào vì phân biệt chữ hoa và chữ thường. Đã sửa ở máy chủ, kiểm chứng trên PostgreSQL.
- Các câu không có dữ liệu hoặc ngoài phạm vi đều bị từ chối hoặc hỏi lại.

### Lượt đo ngày 2026-12-23

18 câu trọn luồng, `gpt-oss-120b` và `gpt-oss-20b`, không dùng dự phòng:

- 12 câu có đáp án: 11 câu đúng số. Câu doanh thu theo quý bị từ chối nhầm vì mô hình ghép nhãn "Q1" bằng `CONCAT`, chưa có trong danh sách cho phép.
- 6 câu phải từ chối: 6/6.
- Script chấm 16/18 vì không nhận ra tiếng Việt trong một câu trả lời chỉ gồm tên vùng và số.

Đã sửa: cho phép ghép chuỗi `||` và `CONCAT`, tối đa 4 cột trong một truy vấn để không thể nhân đôi văn bản tới hết bộ nhớ. Câu trả lời tiếng Việt thống nhất dùng dấu chấm cho hàng nghìn và dấu phẩy cho phần thập phân. Đo lại 4 câu liên quan: 4/4. Chưa đo lại cả 18 câu sau khi sửa.

## Số lần gọi và model dự phòng

Gói Groq hiện tại cho mỗi model 100 request mỗi ngày và 8.000 token mỗi phút. `qwen3.8-27b` còn bị giới hạn 1.000 token đầu ra mỗi phút.

- Bước phân loại câu hỏi chỉ chạy khi `allowed_domains` có giá trị. Ngôn ngữ do máy chủ nhận diện, đúng 54/54 câu trong bộ đo. Mỗi câu hỏi tài liệu cần tối thiểu 2 lần gọi thay vì 3, câu hỏi dữ liệu cần 4.
- Khi Groq yêu cầu chờ quá 20 giây, model quá tải hoặc không còn tồn tại, lời gọi chuyển sang `fallback_models`. Model hết lượt được bỏ qua tới khi có lượt lại. Tổng số lần thử vẫn tối đa 4.
- Đã thử khi cả hai model chính hết lượt thật: 5/5 câu hỏi có phản hồi hợp lệ nhờ model dự phòng.

| Vai trò của qwen3.8-27b | Kết quả đo |
|---|---|
| Kiểm tra căn cứ | 16/16 |
| Phát hiện truy vấn sai | 11/11 |
| Hỏi đáp tài liệu | 7/8, một câu lỗi JSON. Lỗi loại này nay được thử lại |
| Hỏi dữ liệu dạng bảng | 7/8 |

`qwen3.8-27b` là bản preview, Groq có thể gỡ bất cứ lúc nào. Chỉ thêm model dự phòng sau khi đo bằng `evaluation.with_model`.

## Giới hạn

- Câu hỏi và đáp án chuẩn do người triển khai soạn. Khi dùng dữ liệu thật, chủ dữ liệu cần duyệt view, mô tả cột và bộ câu hỏi.
- Bước 4 là mô hình ngôn ngữ nên vẫn có thể bỏ sót. Người đọc nên đối chiếu `conditions` trong nguồn trả về.
- `/v1/query` chưa tự chuyển sang dữ liệu dạng bảng. Client gọi `/v1/structured-query`.

## Chạy lại

```bash
.venv/bin/python -m evaluation.check_phase8_access
.venv/bin/python -m evaluation.check_phase8_reviewer      # Groq, 23 request
.venv/bin/python -m evaluation.check_phase8_answers       # Groq, khoảng 60 request
.venv/bin/python -m evaluation.with_model qwen/qwen3.8-27b evaluation.check_phase7_judge
```
