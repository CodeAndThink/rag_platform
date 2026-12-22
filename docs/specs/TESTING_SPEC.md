# Phương thức đánh giá RAG Platform

Tài liệu thiết kế đánh giá cho hệ thống FastAPI, PostgreSQL, pgvector, BM25 và Groq. Kết quả thực hiện nằm trong [các báo cáo](../README.md).

## 1. Mục tiêu

Đo khả năng tìm đúng nguồn, trả lời có căn cứ, trích dẫn chính xác và từ chối khi thiếu dữ liệu. Theo dõi độ trễ và chi phí theo từng phiên bản cấu hình.

## 2. Bộ dữ liệu chuẩn

Chuẩn bị tài liệu mẫu và bộ câu hỏi có đáp án, nguồn và trang do người phụ trách xác nhận. Có thể dùng LLM soạn bản nháp rồi rà soát thủ công trước khi đưa vào bộ chuẩn. Tách tập dùng tinh chỉnh và tập đánh giá cuối.

Ví dụ một mẫu

```json
{
  "id": "eval_001",
  "question": "Thời hạn phê duyệt là bao lâu?",
  "expected_answer": "30 ngày",
  "expected_sources": [{"document_id": "doc_001", "page": 12}],
  "answerable": true,
  "role": "User"
}
```

Các nhóm cần có gồm câu hỏi trực tiếp, diễn đạt khác, mã số chính xác, tổng hợp nhiều nguồn, thiếu đáp án, bảng biểu, ảnh và dữ liệu cấu trúc. Với Text-to-SQL, lưu kết quả chuẩn và phiên bản dữ liệu dùng để đối chiếu. Ghi rõ trường hợp cần từ chối theo phạm vi dữ liệu được phép.

## 3. Đánh giá từng bước

### Đánh giá đa ngôn ngữ

| Ngôn ngữ câu hỏi | Ngôn ngữ nguồn | Mục tiêu |
|---|---|---|
| Việt | Việt | Tìm đúng nguồn cùng ngôn ngữ |
| Anh | Anh | Tìm đúng nguồn cùng ngôn ngữ |
| Việt | Anh | Tìm xuyên ngôn ngữ |
| Anh | Việt | Tìm xuyên ngôn ngữ |
| Việt | Nhật hoặc ngôn ngữ khác | Đo theo từng ngôn ngữ dự kiến hỗ trợ |
| Việt và Anh xen kẽ | Việt và Anh xen kẽ | Tìm thuật ngữ và nội dung hỗn hợp |

Ghi ngôn ngữ câu hỏi và nguồn trong bộ chuẩn. Đo Recall@K, nDCG@K, độ đúng câu trả lời và citation theo từng cặp ngôn ngữ. Kiểm tra câu trả lời dùng ngôn ngữ câu hỏi và đoạn trích giữ nguyên văn bản gốc. So sánh Dense, BM25 và Hybrid trên cùng bộ mẫu. Nếu bật dịch câu hỏi, đo thêm ảnh hưởng đến thuật ngữ và mã số.

### Các thành phần

| Thành phần | Phương thức |
|---|---|
| Parse và OCR | So sánh văn bản, bảng, trang và mô tả ảnh với bản gốc trên mẫu đã chọn |
| Chunking | Kiểm tra đoạn còn liên kết với tài liệu và vị trí nguồn |
| Dense và BM25 | Đo Recall@K và nDCG@K trên nguồn được gán nhãn |
| Hybrid và reranking | So sánh cùng bộ câu hỏi với Dense và BM25 riêng, đo chất lượng và độ trễ |
| Sinh câu trả lời | So sánh đáp án chuẩn và mức độ được context hỗ trợ |
| Citation | Đối chiếu document ID, chunk ID, trang và đoạn trích với nguồn truy xuất |
| Text-to-SQL | So sánh kết quả truy vấn với kết quả chuẩn trên dữ liệu cố định |
| API và SSE | Đối chiếu nội dung, citation và trạng thái sau khi ghép event với kết quả API thường |

## 4. Xác minh tự động

Backend đối chiếu source ID với tập nguồn đã truy xuất, kiểm tra trang và đoạn trích có trong nguồn. Kết quả kiểm tra này xác nhận nguồn trích dẫn tồn tại.

Để đánh giá căn cứ của phát biểu, tách câu trả lời thành các phát biểu và đối chiếu từng phát biểu với context. Có thể dùng LLM làm bộ đánh giá sơ bộ, trả nhãn được hỗ trợ, thiếu căn cứ hoặc chưa rõ cùng source ID. So sánh nhãn với đánh giá của người phụ trách để đo sai lệch của bộ đánh giá.

Nếu thiếu căn cứ, hệ thống có thể tạo lại câu trả lời trong giới hạn retry hoặc trả trạng thái thiếu căn cứ. Với SSE, chỉ phát đơn vị nội dung sau khi kiểm tra. Mô hình đánh giá có thể mắc lỗi, vì vậy cần lấy mẫu kiểm tra thủ công định kỳ.

## 5. Chỉ số và tiêu chí

- Recall@K đo tỷ lệ nguồn liên quan được tìm thấy trong K kết quả đầu.
- nDCG@K đo chất lượng thứ hạng theo mức liên quan đã gán nhãn.
- Faithfulness đo mức độ phát biểu được context hỗ trợ.
- Citation accuracy đo tỷ lệ trích dẫn khớp nguồn.
- Answer correctness đối chiếu câu trả lời với đáp án chuẩn.
- Abstention accuracy đo khả năng từ chối đúng khi thiếu căn cứ.
- Latency và token usage theo dõi thời gian và chi phí mỗi câu hỏi.

Đề xuất yêu cầu 100% citation trong bộ nghiệm thu khớp nguồn. Ngưỡng chất lượng retrieval và câu trả lời được xác lập sau khi đo baseline trên dữ liệu thực tế. Kết quả trên bộ mẫu không bảo đảm mọi câu hỏi thực tế đều đúng.

## 6. Lịch đánh giá

1. Sau ingest, kiểm tra nguồn, Markdown và metadata của chunk.
2. Khi đổi model, prompt, embedding hoặc cấu hình retrieval, chạy lại bộ chuẩn và so sánh với baseline.
3. Trước phát hành, xem các mẫu thất bại và thay đổi chỉ số.
4. Khi vận hành, theo dõi lỗi citation, tỷ lệ thiếu căn cứ, độ trễ và token. Rà soát mẫu phù hợp chính sách lưu dữ liệu.

## 7. Báo cáo

Mỗi lần chạy lưu phiên bản bộ dữ liệu, cấu hình model, phiên bản index, chỉ số tổng hợp và kết quả từng mẫu. Ghi rõ số mẫu, ngày chạy và các trường hợp chưa được đánh giá. Tránh lưu nội dung tài liệu private trong báo cáo chia sẻ.
