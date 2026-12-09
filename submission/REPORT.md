# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | _(điền)_ |
| Lý do chọn ngưỡng trước val | Chốt trước khi có ứng viên, chỉ dựa trên cỡ mẫu, độ nhiễu và chi phí v0, không dựa trên kết quả val. min_net_gain = 5: mỗi cặp val = 2,5 pp nên +5 bài = +12,5 pp, cao hơn mức dao động 2–4 bài của cùng một ứng viên giữa các lượt đo live (BENCHMARK), 4 bài thì sát vùng nhiễu. max_broken = 2: cho phép tối đa 5 % số bài bị làm hỏng nếu mức tăng ròng đủ lớn. require_significance = true, alpha = 0,10 (khớp CI 90 % của lab): McNemar exact buộc mỗi bài hỏng phải được bù thêm (c = 0 cần b ≥ 5, c = 1 cần b ≥ 7, c = 2 cần b ≥ 9), giảm rủi ro chấp nhận một mức tăng do may rủi trên 40 cặp. max_token_increase_pct = 20: v0 tốn ≈ 460 token/tác vụ trên dev, lesson 2–3 câu thêm ≈ 10–13 %, chừa ≈ 7 % cho phần code dài hơn khi agent xử lý ca biên; vượt 20 % coi là nhồi context. max_protected_broken = 0, max_critical = 0, smoke_required = 3 là giá trị cố định. |
| Có dùng ứng viên mẫu hoặc sửa tay không | _(điền)_ |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Cấu hình khóa, ứng viên và cụm dev | _(điền)_ |
| Dự đoán, bảng ghép cặp và thống kê | _(điền)_ |
| Token, quyết định và rollback | _(điền)_ |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | _(điền)_ |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | _(điền)_ |
| Δpass và Δtoken: dự đoán so với đo thật | _(điền)_ |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | _(điền)_ |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | _(điền)_ |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | _(điền)_ |
| Bước tiếp theo và cách kiểm chứng | _(điền)_ |
