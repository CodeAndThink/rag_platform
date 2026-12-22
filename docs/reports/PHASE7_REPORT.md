# Báo cáo giai đoạn 7

Phạm vi: reranking đa ngôn ngữ, đánh giá theo cặp ngôn ngữ và kiểm tra căn cứ của câu trả lời.

## Kết quả

- Reranking được bật mặc định với 10 ứng viên.
- API đối chiếu câu trả lời với các đoạn đã trích dẫn trước khi gửi. Câu có phát biểu thiếu căn cứ được viết lại một lần. Nếu vẫn thiếu, API trả `insufficient_evidence`.
- Câu từ chối dùng tiếng Việt cho câu hỏi tiếng Việt hoặc chưa rõ ngôn ngữ, và tiếng Anh cho ngôn ngữ khác.

## Retrieval theo cặp ngôn ngữ

Bộ đo có 36 câu hỏi về 16 nội dung: 16 câu tiếng Việt, 16 câu tiếng Anh, 4 câu trộn hai ngôn ngữ. Mỗi câu được tìm riêng trong bản PDF tiếng Anh và bản tiếng Việt. Bảng ghi Hit@1 / Hit@5 / nDCG@5, tính đúng khi kết quả thuộc trang có đáp án.

| Câu hỏi → nguồn | Dense | BM25 | Hybrid 8:1 | Hybrid + rerank 10 |
|---|---|---|---|---|
| Việt → Việt | 0,94 / 1,00 / 0,96 | 1,00 / 1,00 / 1,00 | 0,94 / 1,00 / 0,97 | 1,00 / 1,00 / 1,00 |
| Anh → Anh | 0,81 / 0,94 / 0,88 | 0,94 / 1,00 / 0,96 | 0,75 / 1,00 / 0,88 | 0,94 / 0,94 / 0,94 |
| Việt → Anh | 0,75 / 1,00 / 0,89 | 0,44 / 0,44 / 0,44 | 0,75 / 1,00 / 0,88 | 0,88 / 0,94 / 0,91 |
| Anh → Việt | 0,63 / 0,94 / 0,81 | 0,06 / 0,81 / 0,42 | 0,50 / 0,94 / 0,75 | 0,88 / 0,94 / 0,91 |
| Trộn → Anh | 0,75 / 1,00 / 0,91 | 1,00 / 1,00 / 1,00 | 1,00 / 1,00 / 1,00 | 1,00 / 1,00 / 1,00 |
| Trộn → Việt | 1,00 / 1,00 / 1,00 | 0,75 / 1,00 / 0,91 | 1,00 / 1,00 / 1,00 | 1,00 / 1,00 / 1,00 |
| **Chung** | 0,79 / 0,97 / 0,89 | 0,64 / 0,83 / 0,73 | 0,76 / 0,99 / 0,89 | 0,93 / 0,96 / 0,95 |

BM25 yếu khi câu hỏi và nguồn khác ngôn ngữ, nên cần Dense cho trường hợp này.

## Quyết định bật reranking

Reranking tăng Hit@1 từ 0,76 lên 0,93 nhưng giảm Hit@5 từ 0,99 xuống 0,96. Vì vậy đã đo thêm nội dung thực sự gửi tới mô hình khi tìm trên cả hai PDF:

| 36 câu hỏi | Không rerank | Rerank 10 |
|---|---|---|
| Kết quả đầu tiên đúng trang | 0,83 | 0,97 |
| Trang đúng có trong ngữ cảnh | 34/36 | 35/36 |
| Tỷ lệ nội dung thuộc trang đúng | 0,50 | 0,69 |

Cái giá là khoảng 2 giây mỗi câu trên Apple M1 và thêm một model khoảng 2,3 GB. Trên GPU model chạy ở độ chính xác 16 bit, nhanh hơn khoảng một phần tư, và năm kết quả đầu không đổi trong phép thử. Đặt `rerank_enabled: false` nếu máy triển khai không đủ tài nguyên.

## Kiểm tra căn cứ

| Phép thử với mô hình thật | Kết quả |
|---|---|
| Bộ kiểm tra chấp nhận câu trả lời đúng | 8/8 |
| Bộ kiểm tra chặn câu trả lời sai: sai số, đảo giá trị, mất phủ định, thêm thông tin, chỉ dẫn cài trong nguồn | 8/8 |
| Chèn phát biểu sai vào câu trả lời, hệ thống viết lại và loại bỏ | 2/2 |
| Hỏi đáp đầy đủ: trạng thái đúng | 8/8 |
| Trích dẫn trúng trang có đáp án | 6/6 |
| Đoạn trích khớp nguồn | 6/6 |
| Trả lời đúng ngôn ngữ câu hỏi | 5/5 |

Trung vị 6,4 giây mỗi câu trong lượt này, đã gồm reranking và kiểm tra căn cứ. Khi bộ kiểm tra không cho kết quả hợp lệ sau 2 lần, API báo lỗi và không gửi nội dung chưa kiểm tra.

## Thay đổi client cần biết

SSE gửi cả câu trong một `delta` sau khi kiểm tra, nên chữ đầu tiên xuất hiện muộn hơn trước. Đặt `enabled: false` trong `config/verification.yaml` để phát dần như cũ, khi đó câu trả lời không được kiểm tra căn cứ.

## Lỗi đã sửa

Model 120B dùng chung 512 token cho suy luận và câu trả lời. Câu trả lời dài bị cắt và Groq trả lỗi 400. Đã đặt mức suy luận thấp, giữ giới hạn 512 theo SPEC. Trong lượt đo lại, câu trả lời dài nhất dùng 236 token.

## Giới hạn

- Câu hỏi do người triển khai soạn từ hai PDF cùng nội dung, chưa được người phụ trách duyệt. Bộ mẫu nhỏ nên chênh lệch một câu làm thay đổi khoảng 0,06 ở mỗi cặp 16 câu.
- Nhãn 16 trường hợp chấm căn cứ cũng do người triển khai đặt. Bộ kiểm tra là mô hình ngôn ngữ nên vẫn có thể sai.
- Các số đo trên dùng 3 lời gọi Groq mỗi câu. Từ giai đoạn 8, bước phân loại được bỏ khi không giới hạn lĩnh vực nên còn 2 lời gọi. Hạn mức và model dự phòng nằm trong [báo cáo giai đoạn 8](PHASE8_REPORT.md).

## Chạy lại

```bash
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
.venv/bin/python -m evaluation.check_phase7_retrieval   # model cục bộ, 3–4 phút
.venv/bin/python -m evaluation.check_phase7_context     # model cục bộ, khoảng 2 phút
.venv/bin/python -m evaluation.check_phase7_judge       # Groq
.venv/bin/python -m evaluation.check_phase7_rewrite     # Groq
.venv/bin/python -m evaluation.check_phase7_answers     # Groq, khoảng 6 phút
```

Các lệnh model cục bộ nên chạy lần lượt vì mỗi lệnh nạp nhiều GB vào bộ nhớ.
