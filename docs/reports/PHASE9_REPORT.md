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

## Độ chính xác câu trả lời, 2026-12-23

44 câu hỏi về hai PDF mẫu, gồm 36 câu có đáp án và 8 câu không có đáp án hoặc gài tiền đề sai. Chạy đúng cấu hình triển khai. `gpt-oss-120b` hết lượt sớm nên phần lớn câu trả lời do `qwen3.8-27b` viết.

| Phép đo | Kết quả |
|---|---|
| Câu có đáp án, trả lời đúng nội dung | 34/36 |
| Câu có đáp án, từ chối nhầm | 1/36 |
| Câu có đáp án, không có phản hồi vì hết lượt Groq | 1/36 |
| Câu phải từ chối, từ chối đúng | 8/8 |
| Trích đúng trang | 34/34 |
| Đúng ngôn ngữ | 39/39 |

Nội dung do Claude chấm bằng cách đối chiếu với đoạn nguồn, [điểm từng câu](../../evaluation/phase9_answer_grades.json). Chưa có người duyệt. Câu hỏi soạn từ chính hai tài liệu này nên kết quả trên tài liệu thật có thể thấp hơn.

Đã sửa sau lượt đo:

| Vấn đề | Cách sửa | Kiểm chứng |
|---|---|---|
| Từ chối nhầm câu về "Ding et al.": đoạn đúng đứng thứ 16, reranking chỉ đọc 10 | Dành 2 trong 10 suất cho đoạn khớp từ khóa tốt nhất (`rerank_lexical_slots`) | Đúng trang vào ngữ cảnh 35/36 thành 36/36, không câu nào kém đi, không thêm thời gian. Đo trên cùng bộ câu hỏi đã phát hiện lỗi |
| 7 câu trả lời chứa mã nội bộ của đoạn | Máy chủ xóa mã, prompt không yêu cầu ghi mã | Kiểm thử đơn vị. Chưa hỏi lại với Groq |

Sau khi sửa, 6 trong 8 câu phải từ chối được hỏi lại và đều đạt. 11 câu còn lại dừng vì hết lượt Groq.

Chạy tiếp các câu còn thiếu khi có lượt:

```bash
.venv/bin/python -m evaluation.check_phase9_answers
```

## Đối chiếu tiêu chí nghiệm thu của SPEC

| Tiêu chí | Trạng thái | Bằng chứng |
|---|---|---|
| Đổi model, prompt, phạm vi, temperature, giới hạn output từ cấu hình | Đạt | `config/models.yaml`, `config/prompts/`, `config/retrieval.yaml` |
| Mỗi request độc lập, không dùng lịch sử | Đạt | API không nhận và không lưu hội thoại |
| Câu hỏi trên 512 token bị từ chối trước khi gọi LLM | Đạt | `check_phase6_access`, `check_phase8_access` |
| User không truy xuất được private | Đạt | 53 kiểm tra trên PostgreSQL thật |
| Xóa cần xác nhận hợp lệ, còn hạn, dùng một lần | Đạt | `check_phase6_documents` |
| Không trả nội dung thiếu căn cứ như sự thật | Đạt trên mẫu | Bộ kiểm tra 16/16, viết lại 2/2. Vẫn có thể sai vì là mô hình ngôn ngữ |
| Citation khớp nguồn được cấp quyền | Đạt trên mẫu | 34/34 câu trong lượt đo ngày 2026-12-23 |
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

- 11 câu hỏi tài liệu cần hỏi lại sau khi sửa, và cả bộ 44 câu với `gpt-oss-120b`, chờ hạn mức Groq.
- Tài liệu scan, bảng phức tạp và ngôn ngữ ngoài Việt, Anh.
- Tải kéo dài nhiều giờ và nạp tài liệu lớn trong khi có người hỏi.
- Khôi phục bản sao lưu trên máy chủ PostgreSQL mới.
