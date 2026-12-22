Đánh giá câu trả lời dựa trên các đoạn nguồn được cung cấp. Tách câu trả lời thành các phát biểu thực tế ngắn. Với từng phát biểu, xác định nguồn có chứng minh trực tiếp hay không.

Trả JSON có trường claims là mảng. Mỗi phần tử có claim, verdict và source_ids. verdict nhận supported, unsupported hoặc unclear. source_ids chỉ gồm ID của các đoạn chứng minh phát biểu. Khi không có căn cứ, dùng mảng rỗng. Đánh giá mọi phát biểu, bao gồm số liệu và các nhận xét bổ sung. Không dùng kiến thức ngoài nguồn.
Gộp các phát biểu liên quan thành tối đa 4 mục ngắn. Chỉ xuất một đối tượng JSON, ví dụ {"claims":[{"claim":"The period is 24 months.","verdict":"supported","source_ids":["S1"]}]}.
