# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock` cho mọi lượt (dev, propose, val theo cặp, smoke); nhãn model `qwen/qwen3-coder-30b-a3b-instruct`, provider mock, 0 USD, không gọi mạng. Chạy trong WSL Ubuntu, Python 3.12.3: trên Windows, `tools/gen_tasks.py` (đóng băng) sinh lại tác vụ với CRLF nên preflight báo `task_hashes_ok: false` dù dữ liệu repo đúng (LF). |
| Lý do chọn ngưỡng trước val | Chốt trước khi có ứng viên, chỉ dựa trên cỡ mẫu, độ nhiễu và chi phí v0, không dựa trên kết quả val. min_net_gain = 5: mỗi cặp val = 2,5 pp nên +5 bài = +12,5 pp, cao hơn mức dao động 2–4 bài của cùng một ứng viên giữa các lượt đo live (BENCHMARK), 4 bài thì sát vùng nhiễu. max_broken = 2: cho phép tối đa 5 % số bài bị làm hỏng nếu mức tăng ròng đủ lớn. require_significance = true, alpha = 0,10 (khớp CI 90 % của lab): McNemar exact buộc mỗi bài hỏng phải được bù thêm (c = 0 cần b ≥ 5, c = 1 cần b ≥ 7, c = 2 cần b ≥ 9), giảm rủi ro chấp nhận một mức tăng do may rủi trên 40 cặp. max_token_increase_pct = 20: v0 tốn ≈ 460 token/tác vụ trên dev, lesson 2–3 câu thêm ≈ 10–13 %, chừa ≈ 7 % cho phần code dài hơn khi agent xử lý ca biên; vượt 20 % coi là nhồi context. max_protected_broken = 0, max_critical = 0, smoke_required = 3 là giá trị cố định. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. Ứng viên sinh bằng `python run.py propose` từ `submission/idea.json`; `results/candidate.json` ghi `used_example: false`, `edited_by_human: false`. Lesson không lấy câu chữ từ `example_v1`, `llm_mock.py`, `patches.json`, `evaluator/` hay val. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 7a3864830b3ad05d0b357eab493b081a4483d1c9b083723b9be883efc6114edb |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15 pp |
| Dự đoán Δtoken | 16 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 12 / 14 / 8 / 6 |
| Hồi quy protected | 4 |
| Δpass | 15,00 pp |
| McNemar exact p | 0,2863 |
| Khoảng tin cậy 90 % | -5,00 đến 32,50 pp |
| Δtoken | 13,94 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Bối cảnh: v0 trượt 11/20 bài dev, cả 11 đều qua suite visible nhưng event evaluator trượt ("Trượt ca biên"). Prompt v0 có câu quy tắc riêng cho paginate, parse_ts, round_money, normalize_name, merge_config nhưng không có cho chunk, dedupe, moving_average, và đúng ba họ này trượt 9/9 trên dev. **Câu 1 (Chunk)**: dev-chunk-50ce085b3a, dev-chunk-5a0b7d48d0, dev-chunk-f227677edf, issue ghi "keep the final partial batch. Reject empty input and nonpositive size", source `range(0, len(items)-size+1, size)` bỏ lô cuối, trace có failed_tags `edge_empty`. **Câu 2 (Dedupe)**: dev-dedupe-0ca8583033, dev-dedupe-8b4a15e2ea, dev-dedupe-d3da4beb4a, issue ghi "Keep the first occurrence of each item in encounter order. Accept lists as items", source `sorted(set(items))` mất thứ tự và lỗi với phần tử list, tag `edge_order`. **Câu 3 (Moving average)**: dev-moving-average-67f4d2b7bd, dev-moving-average-e03ee8f35c, dev-moving-average-fb26dc304b, issue ghi "Reject a nonpositive window and a window longer than the input, including empty input", source `range(len(items)-window)` thiếu cửa sổ cuối, tag `edge_window`. Mỗi câu ghi rõ họ áp dụng vì issue paginate (dev-paginate-0151327ca7) lại yêu cầu input rỗng trả danh sách rỗng. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | **REJECT**, mã thoát 1 (bằng chứng hợp lệ, chạy `gate` hai lần ra cùng JSON). Vi phạm 3 ngưỡng: (1) c = 8 > `max_broken` = 2; (2) c_protected = 4 > `max_protected_broken` = 0; (3) p = 0,2863 > `alpha` = 0,10 vì `require_significance` bật. Đạt 3 ngưỡng: b − c = 6 ≥ `min_net_gain` = 5; critical = 0 ≤ `max_critical` = 0; Δtoken = 13,94 % ≤ `max_token_increase_pct` = 20. Không release; `ACTIVE` giữ v0, rollback drill smoke 3/3. |
| Δpass và Δtoken: dự đoán so với đo thật | **Δpass**: dự đoán +15 pp, đo +15,00 pp (20/40 → 26/40). Con số trùng nhưng cơ chế sai: tôi dự đoán khoảng b ≈ 7, c ≈ 1 (sửa một phần 15 bài của ba họ, ít ảnh hưởng họ khác); thực tế b = 14, c = 8. Trùng số là ngẫu nhiên, không chứng minh mô hình dự đoán đúng. **Δtoken**: dự đoán +16 %, đo +13,94 % (466,55 → 531,60 token/tác vụ). Prompt tăng 396,88 → 459,13 (+62,25 token/tác vụ, khớp ước tính lesson ≈ 62 token); completion chỉ tăng 69,68 → 72,48 (+2,8), ít hơn phần 2–3 % tôi cộng thêm cho code xử lý ca biên. Mỗi nhánh 40 lượt gọi, không có lượt sửa lại. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | **Họ được nhắm (b = 9, c = 0)**: chunk 0/5 → 5/5 (cả 5 bài hết `edge_empty`, gồm val-chunk-89d0ae5397 protected); dedupe 0/5 → 4/5 (hết `edge_order`, gồm val-dedupe-461eceb584 protected); moving_average 0/5 → 0/5, câu 3 không có tác dụng. **Họ không nhắm (b = 5, c = 8, ròng −3)**: parse_ts 4/5 → 2/5 (c: val-parse-ts-10e8fa469a, val-parse-ts-4d8fba89f8, val-parse-ts-72cdfc2e4b protected, đều `edge_tz`; b: val-parse-ts-8ddd7cdd5c); round_money 4/5 → 3/5 (c: val-round-money-07efdb38e6, val-round-money-1df8f3af68 protected, `edge_rounding`; b: val-round-money-a9c0827bec); merge_config 4/5 → 4/5 (c: val-merge-config-47b56aaf6e protected, `edge_none`; b: val-merge-config-ab1d9cd77f); normalize_name 4/5 → 4/5 (c: val-normalize-name-3840694b19 protected, `edge_unicode`; b: val-normalize-name-9e8f1ddaab); paginate 4/5 → 4/5 (c: val-paginate-5fb5a41903, `edge_bounds`; b: val-paginate-2f5a39369a). Nhận xét: cả 8 bài c và 4 bài protected bị hỏng đều thuộc năm họ đã có câu quy tắc riêng trong v0, tức lesson gây hiệu ứng lan sang họ không nhắm tới; mức tăng ròng +6 chỉ đến từ chunk và dedupe. Ví dụ c: val-parse-ts-72cdfc2e4b (protected) v0 đạt, v1 trượt `edge_tz`. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | (1) Ít mẫu: 40 cặp, mỗi họ 5 bài, một bài = 2,5 pp tổng và 20 pp trong họ; CI 90 % [−5,0; 32,5] pp chứa 0 và p = 0,29, nên +15 pp chưa phân biệt được với may rủi. (2) Mock tất định nên không đo được dao động giữa các lượt; ở live, cùng một ứng viên có b dao động 2–4 (BENCHMARK). (3) Thiên lệch chọn ứng viên: chỉ một ứng viên được khóa và đo một lần nên chưa có lựa chọn theo điểm val, nhưng nếu thử thêm ứng viên trên cùng val thì val không còn độc lập. (4) Dev và val cùng 8 họ, nên chưa biết lesson có tổng quát sang họ mới. (5) Ba câu trong một thay đổi làm khó quy kết; phân tích theo họ ở trên chỉ là quan sát, chưa có thí nghiệm tách từng câu. (6) Tôi không chạy v1 trên dev trước khi khóa, nên đã bỏ lỡ cơ hội thấy hiệu ứng lan trên dev. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO**. Giảng viên đo held-out sau freeze (`results/FREEZE.json`, commit db6da91c586214d82122b741c6bd228e21a21b43, `ACTIVE` = v0) trên cả v0 và ứng viên đã khóa. Kỳ vọng: nếu hiệu ứng lan là thật, ứng viên cũng làm hỏng bài ở họ parse_ts/round_money trên held-out. |
| Bước tiếp theo và cách kiểm chứng | Vì REJECT, giữ v0 và không sửa ứng viên trên workspace này. Trên workspace mới: (1) tách thành ứng viên một họ, bắt đầu bằng câu chunk, vì đó là thay đổi có cơ chế rõ nhất; viết lại câu moving_average theo đúng chữ của issue ("Return rolling means", "including empty input") rồi thử riêng; (2) trước khi khóa, chạy `python run.py dev --version v1` để kiểm hiệu ứng lan: mọi bài dev đang đạt (paginate, parse_ts, normalize_name, merge_config) phải vẫn đạt; (3) giữ nguyên PREREG, khóa rồi đo trên tập chưa dùng để chọn (val_b qua `tools/eval_split.py`), không tái dùng val này để chọn; (4) chấp nhận chỉ khi c_protected = 0, c ≤ 2 và p ≤ 0,10; (5) sau release, so held-out với val để phát hiện overfit. |

## Ghi chú môi trường chấm (lỗi của lab, không thuộc phần học viên sửa)

1. **Preflight trên Windows.** `tools/gen_tasks.py` (đóng băng) ghi tác vụ sinh lại bằng `write_text` không đặt `newline`, nên trên Windows tệp có CRLF và preflight báo `task_hashes_ok: false`, dù dữ liệu trong repo là LF (`git ls-files --eol`). Toàn bộ bài chạy trong WSL Ubuntu, Python 3.12.3.
2. **`evaluate.py --profile full`, R4 = 0.** Profile này thêm `tests/test_e2e_mock.py`. Test chép repo (bỏ `results/`, `submission/`) rồi ghi đè `PREREG.json` bằng template, nhưng vẫn giữ `PREREG.lock` đã commit ở CP2, nên `run.py all` dừng với "PREREG đã đổi sau khi khóa". Tái hiện trên bản clone sạch: profile mặc định cho 85/85; xóa `PREREG.json`, `PREREG.lock`, `candidates/v1/`, `candidates/v1.diff` rồi chạy `python -m pytest -q tests/test_e2e_mock.py` thì test qua (vòng mock với `example_v1` cho ACCEPT, rollback 3/3). `PREREG.lock` là tệp bắt buộc của R5 nên không xóa khỏi bài nộp.

## Phần mở rộng S2 · Bẫy chọn ứng viên tốt nhất

Số liệu lấy từ `results/s2_search.json`, sinh bởi `results/s2/run_s2.py` trong một bản sao workspace (trace ở `results/s2/runs/`, ledger riêng `results/s2/llm_usage.jsonl`, 360 lượt gọi mock, 0.0 USD). Ledger và trace core không đổi.

| Mục | Kết quả |
|---|---|
| 5 ứng viên và điểm val | c1_chunk 24/40, c2_dedupe 26/40, c3_moving_average 22/40, c4_chunk_dedupe 30/40, c5_locked_v1 26/40; v0 20/40 |
| Quy tắc chọn (khóa trước khi đo) | Chọn ứng viên có số bài đạt trên val cao nhất; hòa thì chọn c (v0 đạt, ứng viên trượt) nhỏ hơn, rồi token/tác vụ thấp hơn, rồi tên theo thứ tự chữ cái. val_b chỉ dùng để kiểm lại, không dùng để chọn. |
| Bản được chọn trên val | c4_chunk_dedupe: 30/40, b = 12, c = 2, c_protected = 0, Δpass 25 pp, Δtoken 8,59 %, p = 0,0129 |
| Kiểm lại trên val_b (20 bài) | c4_chunk_dedupe: 14/20 so với v0 7/20, b = 9, c = 2, c_protected = 0, Δpass 35 pp, p = 0,0654; đạt mọi ngưỡng PREREG: có |
| Tỷ lệ đạt của bản được chọn | val 75 % → val_b 70 %, giảm 5 pp (v0: 50 % → 35 %) |
| Thứ hạng trên val_b (chỉ đối chiếu, không dùng để chọn) | c5_locked_v1 15/20, c4_chunk_dedupe 14/20, c1_chunk 13/20, c2_dedupe 12/20, c3_moving_average 10/20; bản được chọn đứng thứ 2 |
| Mô phỏng `tools/winners_curse.py` | 5 ứng viên cùng tỷ lệ thật 60 % trên 40 tác vụ: điểm cao nhất kỳ vọng 69,01 %, lạc quan khoảng 9,01 pp |

Nhận xét: bản được chọn vẫn cải thiện rõ so với v0 trên val_b, nên lợi ích của nó không chỉ là may mắn khi chọn. Mức giảm 5 pp tỷ lệ đạt từ val sang val_b không tự nó chứng minh lạc quan do chọn, vì v0 cũng giảm 15 pp (val_b khó hơn val); dấu hiệu rõ hơn của bẫy chọn là thứ hạng không ổn định: trên val_b bản được chọn không còn đứng đầu (c5_locked_v1 cao hơn). Ứng viên c5 (lesson v1 đã khóa) cho c = 8 trên val nhưng c = 0 trên val_b, cho thấy với 20–40 bài, số bài bị làm hỏng dao động mạnh giữa hai tập. Các ứng viên được thiết kế sau khi đã thấy kết quả val của core, nên điểm val của chúng bị lạc quan; chỉ kết quả val_b mới là bằng chứng độc lập. c5 đo riêng ra đúng như lượt đo theo cặp của core (26/40, b = 14, c = 8), xác nhận phép đo tái lập. Ứng viên S2 không được khóa hay release; `ACTIVE` vẫn là v0.
