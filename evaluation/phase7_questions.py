"""Phase 7 questions: the same facts asked in Vietnamese, English and mixed wording.

Drafted from the two sample PDFs. The pages are where the paper states the fact; both PDFs share page numbers
except where VI_PAGES says otherwise.
`keys` must appear on at least one listed page of each PDF, which check_phase7_retrieval verifies.
The domain owner has not reviewed these questions yet.
"""
FACTS = [
    ("levels", [3, 5], ["operator"], "What are the three levels of the Modular RAG architecture?",
     "Kiến trúc Modular RAG được chia thành ba cấp độ nào?"),
    ("training", [4], ["Ding"], "Which four training methods for retrieval-augmented language models do Ding et al. discuss?",
     "Ding và cộng sự thảo luận bốn phương pháp huấn luyện RALM nào?"),
    ("indexing", [5], ["chunk"], "What are the main challenges when documents are split into chunks for indexing?",
     "Việc chia tài liệu thành các đoạn để lập chỉ mục gặp những thách thức chính nào?"),
    ("small_to_big", [5], ["Small-to-Big"], "Why use small chunks for retrieval but larger ones for synthesis?",
     "Vì sao dùng đoạn nhỏ để truy xuất nhưng dùng đoạn lớn hơn để tổng hợp?"),
    ("kg_index", [5], ["KG"], "How does organising documents with a knowledge graph reduce mismatch errors?",
     "Tổ chức tài liệu bằng đồ thị tri thức giúp giảm lỗi không khớp như thế nào?"),
    ("hyde", [6], ["HyDE"], "Which technique searches with a hypothetical answer instead of the question itself?",
     "Kỹ thuật nào tìm kiếm bằng một câu trả lời giả định thay vì chính câu hỏi?"),
    ("taobao", [6], ["Taobao"], "What effect did query rewriting have at Taobao?",
     "Việc viết lại truy vấn đã mang lại hiệu quả gì tại Taobao?"),
    ("sparse", [6], ["TF-IDF"], "What is the weakness of sparse retrievers compared with dense vectors?",
     "Bộ truy xuất thưa có điểm yếu gì so với vector dày đặc?"),
    ("middle", [7], ["LLM"], "Which part of a long text do language models tend to forget?",
     "Mô hình ngôn ngữ có xu hướng quên phần nào của một văn bản dài?"),
    ("lingua", [7], ["LLMLingua"], "How does LLMLingua shorten a prompt?",
     "LLMLingua rút gọn prompt bằng cách nào?"),
    ("verify", [8], ["Wikipedia"], "How does knowledge-base verification check a generated response?",
     "Phương pháp xác minh dựa trên cơ sở tri thức kiểm tra câu trả lời được sinh ra như thế nào?"),
    ("rrf", [9], ["RRF"], "Which method combines several retrieval rankings into one list?",
     "Phương pháp nào kết hợp nhiều bảng xếp hạng truy xuất thành một danh sách duy nhất?"),
    ("rrr", [10], ["T5"], "Which base model is fine-tuned to rewrite queries in Rewrite-Retrieve-Read?",
     "Mô-đun viết lại truy vấn trong Rewrite-Retrieve-Read được tinh chỉnh từ mô hình nào?"),
    ("branch", [11], ["Mmerge"], "What distinguishes pre-retrieval branching from post-retrieval branching?",
     "Phân nhánh trước truy xuất khác phân nhánh sau truy xuất ở điểm nào?"),
    ("judge", [12], ["Judge"], "What decides whether the flow goes back to an earlier module in a loop?",
     "Trong mẫu vòng lặp, thành phần nào quyết định luồng có quay lại mô-đun trước đó hay không?"),
    ("flare", [14], ["FLARE"], "When does FLARE trigger another retrieval?",
     "Khi nào FLARE kích hoạt truy xuất lại?"),
]
# The Vietnamese layout starts the FLARE passage one page earlier.
VI_PAGES = {"flare": [13, 14]}
MIXED = [
    ("hyde", "HyDE giải quyết semantic gap giữa question và answer thế nào?"),
    ("flare", "FLARE dùng low-probability tokens để trigger retrieval ra sao?"),
    ("judge", "Judge module trong loop pattern có vai trò gì?"),
    ("lingua", "LLMLingua dùng small language model để compress prompt thế nào?"),
]


def pages_for(key: str, source: str) -> list[int]:
    if source == "vi" and key in VI_PAGES:
        return VI_PAGES[key]
    return next(fact[1] for fact in FACTS if fact[0] == key)


def questions() -> list[dict]:
    rows = [{"id": f"{key}_{language}", "key": key, "language": language, "question": text}
            for key, _, _, english, vietnamese in FACTS for language, text in (("en", english), ("vi", vietnamese))]
    return rows + [{"id": f"{key}_mixed", "key": key, "language": "mixed", "question": text}
                   for key, text in MIXED]
