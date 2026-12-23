"""Held-out questions for comparing retrieval with and without reranking.

Written from the two sample PDFs before looking at any search result, and not used to tune the system. None repeats a
fact of phase7_questions. The pattern matches the statement that answers the question, so a passage counts only when it
contains the answer, not when it is merely on the right page. The domain owner has not reviewed these questions.
"""
import re

# key, English question, Vietnamese question, pattern in the English PDF, pattern in the Vietnamese PDF
HELD_OUT = [
    ("few_shot", "Which model combined retrieval with few-shot fine-tuning?",
     "Mô hình nào kết hợp truy xuất với tinh chỉnh trên ít ví dụ?", r"Atlas \[22\]", r"Atlas \[22\]"),
    ("six_modules", "Into which main modules does the paper divide a RAG system?",
     "Bài báo chia hệ thống RAG thành những mô-đun chính nào?", r"six main modules", r"sáu mô-đun chính"),
    ("window", "What are the drawbacks of using overlapping chunks?",
     "Dùng các đoạn chồng lấn có những hạn chế gì?", r"Sliding Window using", r"\(Sliding Window\)"),
    ("metadata", "What information can be attached to chunks to narrow the search?",
     "Có thể gắn thêm thông tin gì vào từng đoạn để thu hẹp phạm vi tìm kiếm?", r"author, timestamp", r"dấu thời gian"),
    ("cove", "Which method has the model validate expanded queries to reduce hallucinations?",
     "Phương pháp nào để mô hình kiểm chứng các truy vấn mở rộng nhằm giảm ảo giác?", r"\(CoVe\)", r"CoVe\)"),
    ("step_back", "How is the original question used after being abstracted into a higher-level one?",
     "Sau khi khái quát câu hỏi gốc thành câu hỏi cấp cao hơn, hệ thống dùng hai câu hỏi đó thế nào?",
     r"both the step-back question", r"\(step-back question"),
    ("text2sql", "How can a system query tables and graph databases from a user's question?",
     "Làm sao để truy vấn dữ liệu bảng và đồ thị từ câu hỏi của người dùng?", r"Text-to-Cypher", r"Text-to-Cypher"),
    ("dense", "Which models are examples of dense retrievers?",
     "Những mô hình nào là ví dụ của bộ truy xuất đặc?", r"like ColBERT", r"như ColBERT"),
    ("contrastive", "How is a retriever trained on labeled domain data?",
     "Bộ truy xuất được huấn luyện trên dữ liệu chuyên ngành có nhãn như thế nào?",
     r"using contrastive learning", r"học tương phản"),
    ("adapter", "What can be done when fine-tuning a large retriever is too expensive?",
     "Nên làm gì khi tinh chỉnh một bộ truy xuất lớn quá tốn kém?", r"like gte-Qwen", r"gte-Qwen"),
    ("mmr", "Which criterion balances query relevance with the novelty of information?",
     "Tiêu chí nào cân bằng giữa mức độ liên quan đến truy vấn và tính mới của thông tin?",
     r"MMR selects phrases", r"MMR chọn các cụm từ"),
    ("chatlaw", "How does a legal assistant check whether the cited provisions are relevant?",
     "Trợ lý pháp luật đánh giá mức độ liên quan của các điều khoản được viện dẫn bằng cách nào?",
     r"Chatlaw \[49\]", r"Chatlaw \[49\]"),
    ("hybrid_routing", "How can keyword-based and meaning-based routing be combined?",
     "Kết hợp định tuyến theo từ khóa với định tuyến theo ngữ nghĩa bằng cách nào?",
     r"Hybrid Routing can", r"\(Hybrid Routing\)"),
    ("summarise_branches", "What should be done when answers from many branches exceed the context window?",
     "Phải làm gì khi câu trả lời từ nhiều nhánh vượt quá cửa sổ ngữ cảnh?",
     r"first summarize each branch", r"tóm tắt câu trả lời của từng nhánh"),
    ("replug", "Which retriever does REPLUG fine-tune through feedback?",
     "REPLUG dùng phản hồi để tinh chỉnh bộ truy xuất nào?", r"known as Contriever", r"có tên Contriever"),
    ("iter", "How does ITER-RETGEN use the output of the previous iteration?",
     "ITER-RETGEN dùng đầu ra của vòng lặp trước để làm gì?",
     r"ITER-RETGEN leverages", r"ITER-RETGEN dùng đầu ra"),
    ("toc", "When does the exploration of the clarification tree stop?",
     "Khi nào việc mở rộng cây làm rõ câu hỏi dừng lại?",
     r"maximum number of valid nodes", r"số nút hợp lệ tối đa"),
    ("self_rag", "What do the critique tokens evaluate in Self-RAG?",
     "Trong Self-RAG, các token phê bình dùng để đánh giá điều gì?",
     r"critique token (to evaluate|evaluates)", r"\(critique token\)"),
    ("distillation", "How can an open-source model deployed on-premise be improved using a stronger model?",
     "Làm sao dùng một mô hình mạnh hơn để cải thiện mô hình mã nguồn mở triển khai tại chỗ?",
     r"use GPT-4 to batch", r"GPT-4 tạo hàng loạt"),
    ("ra_dit", "Which method fine-tunes both the language model and the retriever?",
     "Phương pháp nào tinh chỉnh cả mô hình ngôn ngữ lẫn bộ truy xuất?", r"RA-DIT \[27\]", r"RA-DIT \[27\]"),
    ("dr_rag", "Which approach retrieves in two stages and then filters documents with a classifier?",
     "Cách nào truy xuất hai giai đoạn rồi dùng bộ phân loại để lọc tài liệu?",
     r"DR-RAG \[59\]", r"DR-RAG \[59\]"),
    ("plan", "What happens before retrieval in PlanRAG?",
     "PlanRAG thực hiện bước gì trước khi truy xuất?", r"preliminary planning stage", r"lập kế hoạch sơ bộ"),
    ("multi_head", "How can one query retrieve documents whose contents are very different from each other?",
     "Làm sao để một truy vấn tìm được nhiều tài liệu có nội dung rất khác nhau?",
     r"activations of the multi-head attention", r"Multi-Head RAG"),
    ("kl", "What aligns the scoring functions of the retriever and the generator?",
     "Hàm chấm điểm của bộ truy xuất và bộ sinh được căn chỉnh bằng gì?",
     r"KL[ -][Dd]ivergence", r"độ phân kỳ KL"),
]


def normal(text: str) -> str:
    """The PDFs write hyphens in several ways and break lines inside sentences."""
    return " ".join(re.sub("[\xad\u2010\u2011]", "-", text).split())


def held_out() -> list[dict]:
    return [{"id": f"{key}_{language}", "key": key, "language": language, "question": text,
             "patterns": {"en": in_english, "vi": in_vietnamese}}
            for key, english, vietnamese, in_english, in_vietnamese in HELD_OUT
            for language, text in (("en", english), ("vi", vietnamese))]
