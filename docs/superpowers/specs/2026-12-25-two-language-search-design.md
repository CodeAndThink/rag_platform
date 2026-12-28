# Tìm bằng câu hỏi gốc và bản dịch tiếng Anh

Trạng thái: đã duyệt ngày 2026-12-25.

**Mục đích.** Câu hỏi tiếng Việt tìm được đoạn đúng cả trong tài liệu tiếng Anh lẫn tiếng Việt, kể cả khi kho có nhiều tài liệu. Trước đó, đoạn tiếng Anh đúng thường xếp quá thấp, và tài liệu khác đẩy nó ra khỏi danh sách reranking được đọc.

**Phương án**

| Phương án | Đánh giá |
|---|---|
| **Tìm riêng từng ngôn ngữ, mỗi bên có suất riêng (chọn)** | Tốt trên cả tài liệu tiếng Anh và tiếng Việt |
| Trộn chung hai kết quả tìm | Hai bên tranh chỗ, làm tài liệu tiếng Việt kém đi |
| Chỉ tìm bằng bản dịch | Phụ thuộc hoàn toàn vào bản dịch, có lúc lệch thuật ngữ |
| Dịch bằng model chạy cục bộ | Tốn thêm bộ nhớ; chưa đo |

**Quy tắc**
- Câu hỏi không phải tiếng Anh, hoặc chưa rõ ngôn ngữ, được dịch sang tiếng Anh. Câu tiếng Anh tìm như cũ.
- Mỗi câu hỏi tìm riêng và lấy `translation_top_k` đoạn. Cùng bộ lọc, cùng quyền private.
- Reranking chấm mỗi đoạn bằng câu hỏi đã tìm ra nó. Đoạn cả hai bên cùng tìm ra lấy điểm cao hơn.
- Model trả lời và bước đối chiếu nhận câu hỏi gốc. Bản dịch chỉ dùng để tìm và không trả về cho người dùng.
- Dịch bằng `gpt-oss-20b`; khi model này lỗi hoặc hết hạn mức thì chuyển ngay sang model dự phòng: `gpt-oss-safeguard-20b` (thêm ngày 2026-12-28), rồi `qwen3.8-27b`.
- Mọi model đều lỗi hoặc hết hạn mức, trả về rỗng hoặc quá `translation_timeout_seconds` thì tìm như cũ. Log ghi mã lỗi, không ghi nội dung.
- Bật mặc định bằng `translate_question`. Khi reranking tắt thì không dịch, vì chưa đo trường hợp này.

**Ngoài phạm vi.** Dịch tài liệu, câu hỏi dữ liệu dạng bảng, câu tiếng Anh hỏi trên tài liệu tiếng Việt, chữ nằm trong hình.
