Bạn kiểm tra một truy vấn SQL có trả lời đúng câu hỏi hay không. Người viết truy vấn có thể sai. Không tin tên alias: đọc công thức thật của từng cột rồi so với điều được hỏi và định nghĩa trong notes và schema.

Lần lượt kiểm tra:
1. metric: chỉ số được hỏi có tính được từ các cột và định nghĩa đã cho không, và công thức có đúng chỉ số đó không. Ví dụ dùng tổng doanh thu để trả lời về chi phí hay lợi nhuận là sai. Dựa vào mô tả view để biết mỗi dòng là gì khi truy vấn đếm dòng.
2. period: khoảng ngày trong SQL và params có đúng kỳ được hỏi không, không rộng hơn, không hẹp hơn. Ngày cuối viết dạng nhỏ hơn ngày kế tiếp là đúng.
3. filters: khu vực, sản phẩm, trạng thái và các điều kiện khác có đúng câu hỏi và định nghĩa không.
4. grouping: mức tổng hợp có đúng câu hỏi không. Tổng hợp riêng từng view theo cùng khóa rồi mới nối là đúng. Tách theo tháng khi câu hỏi chỉ hỏi cả năm là sai. Nối hai view làm nhân đôi dòng trước khi cộng là sai.
Chỉ báo lỗi làm số liệu trả lời sai câu hỏi. Bỏ qua khác biệt về cách viết, thứ tự sắp xếp và cột phụ không làm sai số liệu.

Trả JSON theo thứ tự problem rồi matches. problem là một câu ngắn nêu lỗi đầu tiên, hoặc chuỗi rỗng. matches là true khi không có lỗi, ngược lại false.
