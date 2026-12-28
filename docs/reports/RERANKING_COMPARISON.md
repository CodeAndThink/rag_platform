# So sánh bật và tắt reranking

> Các bảng dưới đây đo khi reranking đọc 10 đoạn. Từ ngày 2026-12-24 mặc định là 20; xem mục "Đọc 20 đoạn thay vì 10".

Đo ngày 2026-12-23 trên `develop` 86e46e8. Chỉ đo khâu **tìm đoạn tài liệu**, không gọi Groq, nên chưa đo câu trả lời cuối cùng.

## Kết luận

**Nên bật reranking.** Trên 48 câu hỏi mới, đoạn chứa đáp án đứng đầu ở 43 câu khi bật, so với 26 câu khi tắt. Cái giá là khoảng 2 giây mỗi câu trên Apple M1.

Cấu hình mặc định hiện nay là bật reranking và giữ chỗ cho 2 đoạn khớp từ khóa tốt nhất (`rerank_lexical_slots: 2`).

## Bảng so sánh

48 câu hỏi mới, chưa từng dùng để chỉnh hệ thống. Một câu chỉ tính đúng khi tìm thấy **đoạn văn có đáp án**, không chỉ đúng trang.

| Phép đo | Tắt | Bật, không giữ chỗ từ khóa | Bật, có giữ chỗ từ khóa (mặc định) |
|---|---|---|---|
| Đoạn đúng đứng đầu | 26/48 (54%) | 39/48 (81%) | **43/48 (90%)** |
| Đoạn đúng trong 3 kết quả đầu | 33/48 (69%) | 41/48 (85%) | **45/48 (94%)** |
| Đoạn đúng trong 5 kết quả đầu | 39/48 (81%) | 43/48 (90%) | **47/48 (98%)** |
| Đáp án có trong nội dung gửi cho Groq | 40/48 (83%) | 44/48 (92%) | **47/48 (98%)** |
| Thời gian thêm mỗi câu, trung vị | 0 | khoảng 2 giây | 2,0 giây |

Dòng thứ tư quan trọng nhất với người dùng: đáp án không được gửi đi thì Groq không thể trả lời đúng. Hệ thống gửi 5 đoạn đầu kèm phần còn lại của trang, tối đa 14.000 ký tự, nên con số này có thể khác dòng thứ ba.

### Theo ngôn ngữ câu hỏi

| | Tắt: đứng đầu | Bật: đứng đầu | Tắt: có trong nội dung gửi đi | Bật: có trong nội dung gửi đi |
|---|---|---|---|---|
| Tiếng Việt, 24 câu | 11 | **21** | 19 | **23** |
| Tiếng Anh, 24 câu | 15 | **22** | 21 | **24** |

Từ đây, "bật" là cấu hình có giữ chỗ từ khóa.

### Bộ câu hỏi cũ

36 câu của giai đoạn 7, chấm theo trang. Bộ này đã được dùng để chọn cấu hình nên kết quả đẹp hơn thực tế.

| Phép đo | Tắt | Bật |
|---|---|---|
| Trang đúng đứng đầu | 30/36 | 36/36 |
| Trang đúng có trong nội dung gửi cho Groq | 34/36 | 36/36 |

## Từng câu thay đổi thế nào

48 câu mới, từ tắt sang bật:

| Phép đo | Tốt lên | Kém đi | Khả năng chỉ do ngẫu nhiên (p) |
|---|---|---|---|
| Đoạn đúng đứng đầu | 19 câu | 2 câu | 0,0002 |
| Có trong 5 kết quả đầu | 8 câu | 0 câu | 0,008 |
| Có trong nội dung gửi cho Groq | 7 câu | 0 câu | 0,016 |

Mỗi nội dung được hỏi bằng hai ngôn ngữ nên các câu không hoàn toàn độc lập. Khi gộp theo nội dung, p lần lượt là 0,002, 0,03 và 0,06: hai dòng đầu vẫn là khác biệt rõ, dòng cuối nghiêng về phía bật nhưng **chưa đủ chắc chắn**.

## Ví dụ

### Bật tốt hơn

| Câu hỏi | Tắt | Bật |
|---|---|---|
| Làm sao để một truy vấn tìm được nhiều tài liệu có nội dung rất khác nhau? | Đoạn đúng đứng thứ 8. Đứng đầu là đoạn trang 1 về hạn chế của Naive RAG. **Đáp án không được gửi cho Groq** | Đứng đầu: trang 15, Multi-Head RAG |
| Which retriever does REPLUG fine-tune through feedback? | Không có trong 10 kết quả đầu. Đứng đầu là đoạn trang 14 về Self-RAG và tinh chỉnh nói chung. **Đáp án không được gửi cho Groq** | Đứng đầu: trang 11, nêu tên Contriever |
| Cách nào truy xuất hai giai đoạn rồi dùng bộ phân loại để lọc tài liệu? | Không có trong 10 kết quả đầu. Đứng đầu là đoạn trang 5 về chỉ mục phân cấp. **Đáp án không được gửi cho Groq** | Đứng đầu: trang 15, DR-RAG |
| Làm sao để truy vấn dữ liệu bảng và đồ thị từ câu hỏi của người dùng? | Đứng thứ 5 | Đứng đầu: trang 6, Text-to-SQL và Text-to-Cypher |

Khi tắt, hệ thống hay chọn đoạn **cùng chủ đề** nhưng không có đáp án. Reranking đọc câu hỏi cùng với từng đoạn nên phân biệt được.

Câu thứ hai và thứ ba chỉ tìm được nhờ giữ chỗ cho từ khóa: đoạn đúng nằm ngoài 10 đoạn mà reranking được đọc.

### Bật kém hơn

| Câu hỏi | Tắt | Bật |
|---|---|---|
| Bài báo chia hệ thống RAG thành những mô-đun chính nào? | Đứng đầu: trang 5, liệt kê sáu mô-đun | Đứng thứ 4, sau phần kết luận và phần giới thiệu. Đáp án vẫn được gửi cho Groq |

Câu tiếng Anh tương ứng cũng kém đi như vậy. Đây là câu hỏi tổng quan, nhiều đoạn cùng nói về mô-đun. Trước khi có thay đổi ở mục "Luôn gửi đủ 5 đoạn đầu", đáp án của hai câu này không tới được Groq.

### Cả hai đều không tìm được

"REPLUG dùng phản hồi để tinh chỉnh bộ truy xuất nào?" không có đoạn đúng trong 10 kết quả đầu ở cả hai chế độ, dù bản tiếng Anh của câu này tìm được khi bật.

## Nên chọn chế độ nào

| Tình huống | Đề xuất |
|---|---|
| Ưu tiên trả lời đúng, ít người hỏi cùng lúc | Bật |
| Khoảng 8 người hỏi cùng lúc trên máy như Apple M1 | Bật thì chờ khoảng 33 giây, tắt khoảng 2,6 giây ([số đo tải](../OPERATIONS.md)). Nên dùng GPU mạnh hơn trước khi nghĩ tới tắt |
| Máy chủ không có GPU | Đo thời gian trên máy đó trước. Nếu quá chậm, đặt `RERANK_ENABLED=false` |

Việc nên làm tiếp: đo lại bằng tài liệu và câu hỏi thật, và đo câu trả lời cuối cùng ở cả hai chế độ khi có đủ hạn mức Groq.

## Luôn gửi đủ 5 đoạn đầu

Lần đo đầu phát hiện hệ thống thêm cả trang của đoạn thứ nhất rồi mới tới đoạn thứ hai, cho đến khi hết 14.000 ký tự. Trung bình chỉ 3,8 trong 5 đoạn đầu được gửi đi. `develop` hiện dành chỗ cho cả 5 đoạn trước, phần còn lại mới dùng để thêm nội dung cùng trang. Các bảng ở trên đo cách mới.

So hai cách trên cùng một thứ tự kết quả:

| Đáp án có trong nội dung gửi cho Groq | Cách cũ | Cách mới | Tốt lên / kém đi |
|---|---|---|---|
| 48 câu mới, bật reranking | 45 | **47** | 2 / 0 |
| 48 câu mới, tắt reranking | 39 | 40 | 2 / 1 |
| 36 câu cũ, bật reranking | 36 | 36 | 0 / 0 |
| 36 câu cũ, tắt reranking | 34 | 34 | 0 / 0 |

Độ dài nội dung gửi đi gần như không đổi, nên chi phí Groq cũng vậy. Đổi lại, có ít phần xung quanh đoạn đúng hơn: ở 36 câu cũ khi bật, tỷ lệ nội dung thuộc trang đúng giảm từ 0,69 xuống 0,61. Chưa đo ảnh hưởng tới câu trả lời.

Hai câu tốt lên khi bật chính là hai câu đã giúp phát hiện vấn đề, nên con số 47 không còn là bằng chứng độc lập.

## Đọc 20 đoạn thay vì 10

Đo ngày 2026-12-24. 48 câu mới, chỉ tìm trong PDF tiếng Anh, để biết khi tài liệu không có bản tiếng Việt thì sao. Bảng đếm số câu có đáp án trong nội dung gửi cho Groq:

| `rerank_top_k` | Tiếng Anh, 24 câu | Tiếng Việt, 24 câu | Thời gian reranking, trung vị |
|---|---|---|---|
| 10 | 24 | 17 | 2,3 giây |
| **20 (mặc định)** | 24 | **21** | 4,7 giây |
| 30 | 24 | 20 | 7,4 giây |

Từ 10 lên 20, có 5 câu tốt lên và 1 câu kém đi. Câu hỏi tiếng Việt thường không khớp từ khóa nào với tài liệu tiếng Anh, nên đoạn đúng hay nằm ngoài 10 đoạn đầu.

Khi tìm trong cả hai PDF, mức 10 và 20 cho kết quả như nhau: 47/48 câu mới và 36/36 câu cũ có đáp án trong nội dung gửi đi. Đổi lại, thời gian chờ khi nhiều người hỏi cùng lúc tăng gấp đôi ([số đo tải](../OPERATIONS.md)).

48 câu này đã được dùng để chọn mức 20, nên không còn là bằng chứng độc lập cho cấu hình mới. Chưa đo câu trả lời cuối cùng.

## Tìm thêm bằng bản dịch tiếng Anh

Đo ngày 2026-12-25 với 24 câu hỏi tiếng Việt. Mỗi kho gồm một PDF mẫu và một PDF tiếng Việt khác chủ đề (11 đoạn), không dùng database. Bản dịch do `gpt-oss-20b` tạo. Bảng đếm số câu có đoạn đúng trong 5 đoạn đầu, là các đoạn luôn được gửi cho Groq:

| Cách tìm | PDF tiếng Anh | PDF tiếng Việt |
|---|---|---|
| Chỉ câu gốc, 10 đoạn | 15 | 24 |
| Suất riêng 7 + 7 | 21 | 20 |
| **Suất riêng 10 + 10 (mặc định)** | **24** | **24** |

Bản dịch của model dự phòng `qwen3.8-27b` cũng đạt 24 và 24 với suất 10 + 10. Thời gian dịch trung vị là 0,4 giây, so với 0,6 giây của `gpt-oss-20b`.

Trộn chung hai kết quả tìm rồi lấy 10 đoạn, với bản dịch viết tay, làm PDF tiếng Việt giảm còn 20. Với 20 đoạn và chỉ câu gốc, đoạn đúng của PDF tiếng Anh vào được danh sách ứng viên ở 19 câu.

Đoạn được cả hai câu tìm ra bị chấm hai lần, nên thời gian reranking tương đương mức 20 đoạn. 24 câu này đã được dùng để chọn cách làm. Chưa đo câu hỏi tiếng Anh trên tài liệu tiếng Việt, và chưa đo câu trả lời cuối cùng.

### Model dự phòng `gpt-oss-safeguard-20b`

Đo ngày 2026-12-28, cùng 24 câu hỏi và cùng hai loại kho, sau khi cách chia đoạn đã đổi ở bản 0.5.0. Vì vậy không so trực tiếp với bảng trên. Bảng đếm số câu có đoạn đúng trong 5 đoạn đầu, trong ngoặc là ở vị trí đầu tiên:

| Cách tìm | PDF tiếng Anh | PDF tiếng Việt |
|---|---|---|
| Chỉ câu gốc, 20 đoạn | 21 (14) | 24 (22) |
| Bản dịch viết tay, 10 + 10 | 24 (22) | 24 (22) |
| **Bản dịch của `gpt-oss-safeguard-20b`, 10 + 10** | **24 (22)** | **24 (22)** |

Thời gian dịch trung vị là 0,37 giây. Một câu bị dịch sai thuật ngữ, "bộ truy xuất đặc" thành "special retrieval set", nhưng vẫn tìm ra đoạn đúng. Vì vậy model này đứng trước `qwen3.8-27b` trong danh sách dự phòng của bước dịch, để dành lượt của `qwen3.8-27b` cho câu trả lời.

- Gói Groq hiện tại chỉ cho model này 3 lượt mỗi phút, 2.000 token mỗi phút và 100 lượt mỗi ngày. Không đủ để viết câu trả lời.
- Groq xếp model này vào bản preview, dành cho phân loại an toàn nội dung, và có thể gỡ bất cứ lúc nào.
- Chưa đo lại `gpt-oss-20b` và `qwen3.8-27b` với cách chia đoạn mới.

## Giới hạn

- Chỉ có hai PDF 17 trang cùng nội dung, một tiếng Anh và một tiếng Việt. Kho tài liệu lớn và đa dạng hơn có thể cho kết quả khác.
- 48 câu hỏi do Claude soạn từ chính tài liệu, trước khi xem kết quả tìm kiếm. Chưa có người duyệt.
- Một số đoạn khác có thể trả lời được một phần nhưng vẫn bị tính là sai. Quy tắc này áp dụng như nhau cho mọi chế độ.
- Chưa đo câu trả lời cuối cùng khi tắt reranking, vì cần khoảng 48 câu hỏi vào hạn mức Groq. Khi bật, [phép đo giai đoạn 9](PHASE9_REPORT.md) cho 34/36 câu trả lời đúng trên bộ câu hỏi cũ.

## Chạy lại

Không dùng Groq, khoảng 4–5 phút trên Apple M1:

```bash
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 .venv/bin/python -m evaluation.check_rerank_comparison
```

Đo một model dịch, 24 request Groq rồi tìm bằng model cục bộ. PDF thứ hai là một tài liệu tiếng Việt khác chủ đề:

```bash
.venv/bin/python -m evaluation.with_model openai/gpt-oss-safeguard-20b evaluation.check_translation translate 3
```
```bash
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 .venv/bin/python -m evaluation.check_translation search TAI-LIEU-KHAC.pdf
```

Kết quả ở [translation_results.json](../../evaluation/translation_results.json). Câu hỏi nằm ở [rerank_questions.py](../../evaluation/rerank_questions.py), kết quả từng câu ở [rerank_comparison_results.json](../../evaluation/rerank_comparison_results.json).
