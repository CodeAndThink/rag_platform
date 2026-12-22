# Báo cáo giai đoạn 9

Phạm vi: đánh giá toàn hệ thống, sửa lỗi, độ trễ, chi phí, tài liệu vận hành và nghiệm thu.

**Kết luận:** phần kỹ thuật đạt các tiêu chí ở mục 12 của SPEC trên dữ liệu mẫu. Chưa thể nghiệm thu nghiệp vụ vì cần tài liệu thật, dữ liệu thật và người phụ trách duyệt bộ câu hỏi.

## Lỗi tìm được khi đo tải và đã sửa

| Vấn đề | Trước | Sau |
|---|---|---|
| Ba câu hỏi đầu tiên đến cùng lúc | 1 câu lỗi 500, chờ 92 giây | Không lỗi, chờ 27 giây |
| Model cục bộ bị nhiều luồng nạp và dùng chung | Có thể hỏng model | Nạp một lần, dùng lần lượt |
| Nạp tài liệu tải thêm một bản embedding 2,3 GB | Có | Dùng chung một bản |
| Log thời gian và token không hiển thị | Có | Hiển thị kèm `trace_id` |
| Mô hình sinh JSON hỏng | Báo lỗi ngay | Thử lại trong giới hạn chung |

Con số 92 giây được đo khi máy đang chạy một phép đo khác nên cao hơn thực tế. Lỗi 500 không phụ thuộc điều đó. Đặt `PRELOAD_MODELS=true` để nạp model trước khi nhận yêu cầu.

## Độ trễ và công suất

Máy chủ HTTP, PostgreSQL, embedding và reranking thật. Groq được thay bằng thời gian chờ đo được từ lời gọi thật, nên kết quả thể hiện công suất máy, không thể hiện hạn mức Groq.

| Người dùng | Có reranking: trung vị / p95 / câu mỗi phút | Không reranking |
|---|---|---|
| 1 | 4,5 s / 4,9 s / 13 | 2,5 s / 2,5 s / 24 |
| 4 | 7,7 s / 10,5 s / 27 | 2,5 s / 2,6 s / 95 |
| 8 | 16,3 s / 18,0 s / 27 | 2,6 s / 2,7 s / 179 |

Mỗi mức chỉ có 8–16 yêu cầu nên p95 là giá trị gần đúng. Lựa chọn cấu hình và chi phí nằm trong [OPERATIONS.md](../OPERATIONS.md).

## Đối chiếu tiêu chí nghiệm thu của SPEC

| Tiêu chí | Trạng thái | Bằng chứng |
|---|---|---|
| Đổi model, prompt, phạm vi, temperature, giới hạn output từ cấu hình | Đạt | `config/models.yaml`, `config/prompts/`, `config/retrieval.yaml` |
| Mỗi request độc lập, không dùng lịch sử | Đạt | API không nhận và không lưu hội thoại |
| Câu hỏi trên 512 token bị từ chối trước khi gọi LLM | Đạt | `check_phase6_access`, `check_phase8_access` |
| User không truy xuất được private | Đạt | 53 kiểm tra trên PostgreSQL thật |
| Xóa cần xác nhận hợp lệ, còn hạn, dùng một lần | Đạt | `check_phase6_documents` |
| Không trả nội dung thiếu căn cứ như sự thật | Đạt trên mẫu | Bộ kiểm tra 16/16, viết lại 2/2. Vẫn có thể sai vì là mô hình ngôn ngữ |
| Citation khớp nguồn được cấp quyền | Đạt trên mẫu | 6/6 câu trong lượt đo trọn luồng |
| Stream và không stream cùng quy tắc | Đạt | `check_phase6_access` chạy cả hai đường |
| Lọc quyền trước khi kết hợp và reranking | Đạt | Điều kiện quyền nằm trong SQL của từng nhánh |
| Text-to-SQL chỉ đọc, allowlist, giới hạn, phân quyền | Đạt trên dữ liệu mẫu | `check_phase8_access`, [báo cáo giai đoạn 8](PHASE8_REPORT.md) |

Lệnh `evaluation.run_acceptance` chạy lại toàn bộ kiểm tra không cần Groq. Kết quả lưu tại [acceptance_results.json](../../evaluation/acceptance_results.json).

## Việc còn lại

Cần người phụ trách:

1. Cung cấp tài liệu nghiệp vụ và 30–50 câu hỏi có đáp án, trang nguồn đã duyệt. Tách riêng tập dùng để chỉnh và tập nghiệm thu.
2. Đọc và chấm một mẫu câu trả lời để biết bộ kiểm tra căn cứ sai lệch bao nhiêu.
3. Chọn dataset thật cho Text-to-SQL, duyệt view, mô tả cột và quyền.
4. Chốt ngưỡng chất lượng và số người dùng đồng thời, từ đó quyết định gói Groq và máy chủ.

Chưa đo hoặc chưa làm:

- Trọn luồng 18 câu hỏi dữ liệu với hai model chính, chờ hạn mức Groq.
- Tài liệu scan, bảng phức tạp và ngôn ngữ ngoài Việt, Anh.
- Tải kéo dài nhiều giờ và nạp tài liệu lớn trong khi có người hỏi.
- Khôi phục bản sao lưu trên máy chủ PostgreSQL mới.
