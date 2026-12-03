# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên: Phạm Quang Dũng
- MSSV: 2A202603896
- Link repo và commit code đã chạy: https://github.com/quanggpham/K5-L3B-Track3-Day18-PhamQuangDung-2A202603896-MemorySystems4Agent (commit `8890e7a`)
- Python, hệ điều hành, lệnh cài đặt và chạy: Python 3.13.12 (64-bit) trên Windows PowerShell, chạy hoàn toàn offline.

Chạy từ thư mục gốc của repo. Có thể dùng lại `.venv` nếu phiên bản Python và các phụ thuộc đã khớp.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r lab/config/requirements.txt
python lab/tools/check_frozen.py
python lab/tools/test_lab.py lab/tests/autograder -q 2>&1 | Tee-Object lab/results/pytest-core.txt
python lab/tools/test_lab.py lab/tests/student -q 2>&1 | Tee-Object lab/results/pytest-student.txt
python lab/src/benchmark.py 2>&1 | Tee-Object lab/results/benchmark.txt
python lab/tools/test_lab.py -q
```

Tôi kiểm tra `$LASTEXITCODE` bằng `0` sau mỗi lệnh Python và chạy `benchmark.py` hai lần để xác nhận đầu ra giống nhau từng byte.

## Thiết kế CP1–CP3

- **Tách ba lớp nhớ:** [`BaselineAgent._reply_offline`](../../lab/src/agent_baseline.py) lưu toàn bộ tin nhắn user và assistant trong RAM theo `thread_id`, rồi đọc các câu khẳng định của user trong thread hiện tại. Thread mới có lịch sử rỗng. [`AdvancedAgent`](../../lab/src/agent_advanced.py) giữ recent messages và dùng [`UserProfileStore`](../../lab/src/memory_store.py) để lưu hồ sơ lâu dài trong `User.md`. Khi tổng token ước lượng của summary và danh sách tin nhắn vượt ngưỡng và còn tin nhắn cũ để nén, `CompactMemoryManager.append` hợp nhất phần cũ với summary trước, giữ `keep_messages` tin nhắn cuối theo đúng thứ tự và tăng bộ đếm compaction. `summarize_messages` dùng cùng logic để giữ fact có cấu trúc và trích đoạn gần đây. Riêng các tin nhắn recent vẫn có thể vượt ngưỡng.
- **Estimator dùng chung:** Cả hai agent dùng [`estimate_tokens`](../../lab/src/memory_store.py) với công thức `estimate_tokens(text) = (len((text or "").strip()) + 3) // 4`, tương ứng một token cho mỗi bốn ký tự, làm tròn lên sau khi bỏ khoảng trắng hai đầu. Chuỗi rỗng cho kết quả `0`. Mỗi lượt Advanced cập nhật hồ sơ, thêm tin nhắn user, đo prompt gồm `User.md`, summary và recent messages, tra fact trong `User.md` để trả lời offline, rồi lưu câu trả lời và cộng token của lượt.
- **Định dạng và cập nhật `User.md`:** [`UserProfileStore`](../../lab/src/memory_store.py) đọc và ghi hồ sơ UTF-8 cho từng user. Mỗi fact nằm trên một dòng `- <key>: <value>` theo `PROFILE_FIELDS`, ví dụ `- location: Quy Nhơn`. `upsert_facts` giữ các dòng ngoài schema, ghi đè trực tiếp fact đơn (`name`, `location`, `profession`, `favorite_drink`, `favorite_food`, `pet`) khi có đính chính và tích lũy `response_style`, `interests` với dấu phân cách ` · `, loại trùng bằng `casefold()`.
- **Xử lý câu hỏi, đính chính và nhiễu:** [`extract_profile_updates`](../../lab/src/memory_store.py) dùng `normalize_text`, `split_sentences` và `find_known_locations` từ [`vi_text.py`](../../lab/src/vi_text.py). Parser bỏ câu có dấu `?` hoặc cụm nghi vấn, giả định, nơi đi họp, lời nói đùa và ví dụ cũ. Vế phủ định “không còn sống ở…” xác định trường cần sửa để lấy fact từ vế khẳng định mới. Mẫu “cập nhật từ… sang…” lấy giá trị đích. Parser có thể đọc tiếp một khẳng định độc lập sau dấu ngắt của vế nhiễu.
- **Tách user và thread, bảo vệ đường dẫn:** [`UserProfileStore.path_for`](../../lab/src/memory_store.py) chặn ký tự đường dẫn và traversal, mã hóa ID UTF-8 sang hex để tạo `user-<hex>/User.md` và tránh va chạm tên trên Windows. Hàm dùng `resolve()` và `is_relative_to(root)` để kiểm tra đường dẫn đích nằm trong root. [`AdvancedAgent`](../../lab/src/agent_advanced.py) dùng cặp `(user_id, thread_id)` làm khóa compact memory để hai user dùng chung tên thread vẫn có bộ nhớ độc lập. API thống kê nhận `thread_id` và cộng các bộ đếm của những khóa tương ứng.

## Hai bảng benchmark CP4

Hai bảng dưới đây lấy từ [lab/results/benchmark.txt](../../lab/results/benchmark.txt).

### Standard (10 conversations, 101 turns, 14 recall questions)

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 2788 | 10928 | 0.00 | 1.00 | 0 | 0 |
| Advanced | 2789 | 23931 | 1.00 | 5.00 | 745 | 0 |

### Long-Context Stress (1 conversation, 16 turns, 3 recall questions)

| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 2673 | 21409 | 0.00 | 1.00 | 0 | 0 |
| Advanced | 2772 | 8476 | 1.00 | 5.00 | 394 | 8 |

**Công thức và phạm vi đo** trong [`lab/src/benchmark.py`](../../lab/src/benchmark.py)

- **Recall:** `recall_points` chuẩn hóa Unicode NFC rồi gọi `casefold()` trên câu trả lời và từng chuỗi trong `expected_contains`. Khớp đủ được `1.0`, khớp một phần được `0.5`, không khớp hoặc `expected` rỗng được `0.0`. Bảng lấy trung bình trên các câu recall.
- **Quality (0–5):** `heuristic_quality` bỏ khoảng trắng hai đầu và trả `0.0` nếu câu trả lời rỗng. Điểm phủ fact là `3.5 × (hits / len(expected))`, hoặc `1.5` nếu `expected` rỗng. Điểm độ gọn là `+1.0` nếu độ dài từ 12 đến 600 ký tự, kể cả hai đầu mút, hoặc `+0.5` nếu ngoài khoảng. Điểm trực tiếp là `+0.5` nếu câu trả lời đã chuẩn hóa không chứa “chưa có thông tin” hay “không biết”, đồng thời có ít nhất một chuỗi khớp hoặc `expected` rỗng. Giới hạn điểm từng câu trong `[0.0, 5.0]`, làm tròn hai chữ số thập phân, rồi lấy trung bình trên các câu recall.
- **Phạm vi cộng:** `Agent tokens only` cộng token ước lượng của cặp tin nhắn user và assistant mỗi lượt một lần. `Prompt tokens processed` cộng toàn bộ ngữ cảnh ở mỗi lượt, tính lại phần lịch sử được dùng lại. Baseline tính lịch sử đầy đủ và tin nhắn user hiện tại. Advanced tính `User.md`, summary và recent messages đã chứa tin nhắn user hiện tại. Hai chỉ số token và `Compactions` đều cộng qua cả training threads và recall threads. `Memory growth (bytes)` cộng chênh lệch kích thước tệp hồ sơ trước và sau cho từng user trong suite.
- **Cô lập state và tái lập:** `benchmark.main` kết hợp `tempfile.TemporaryDirectory()` với `dataclasses.replace(config, state_dir=...)` để cô lập state từng suite và khởi tạo hai agent offline mới với cùng đầu vào và thứ tự. `run_agent_benchmark` hỏi recall ngay sau từng conversation, mỗi câu dùng một thread mới. Hồ sơ của một user được giữ qua các conversation trong cùng suite. Chỉ hàm chấm điểm đọc `expected_contains`. Hai lần chạy trả mã `0` và cho đầu ra giống nhau từng byte (726 byte với CRLF trên Windows). Log trong Git có 712 byte sau khi chuẩn hóa xuống dòng thành LF.

## Phân tích và test CP5

**Phân tích**

- **Recall qua instance mới:** Sau khi cả hai agent được dạy cùng ba fact, Baseline nhớ ở thread cũ, quên ở thread mới và không lưu hồ sơ xuống đĩa. Test xác nhận tệp Advanced có dữ liệu, tạo `AdvancedAgent` mới với cùng `state_dir`, rồi hỏi ở thread mới. Instance có lịch sử RAM rỗng vẫn đọc `User.md` từ đĩa để trả đúng tên Lê Thảo Vy, nơi ở Đà Lạt và nghề data engineer.
- **Trade-off hội thoại ngắn và dài:** Ở Standard (0 compaction), Advanced xử lý `23,931` prompt tokens ước lượng so với `10,928` của Baseline vì tính thêm hồ sơ hiện thời vào mỗi lượt, kể cả recall. Cả 10 hội thoại của [`conversations.json`](../../lab/raw-data/conversations.json) thuộc cùng user `dungct`, với `User.md` tăng `745` byte. Câu trả lời khác nhau giữa hai agent cũng làm độ dài lịch sử ở các lượt sau khác nhau. Ở Long-Context Stress, 8 compactions hạn chế việc tính lại lịch sử dài, giảm prompt load khoảng 60,4% (`8,476` so với `21,409`), với recall `1.00` và quality `5.00`. Token của riêng các lượt tăng từ `2,673` lên `2,772` vì chỉ số này tính cả nội dung câu trả lời.
- **Memory growth, rủi ro fact sai, summary mất chi tiết và giới hạn offline:** `User.md` tăng `745` byte ở Standard và `394` byte ở Stress, còn Baseline tăng `0` byte. Fact đơn sai có thể ghi đè giá trị đúng và được nhắc lại qua nhiều phiên. Preference khác nhau có thể tích lũy dần vì hệ thống chỉ loại trùng. Summary giới hạn trích đoạn ở 240 ký tự và từng giá trị fact có cấu trúc ở 160 ký tự. Bản tin dài có thể mất chi tiết do bị cắt hoặc bị trích đoạn mới thay thế. Heuristic offline dùng quy tắc tiếng Việt và so khớp chuỗi `expected_contains`, nên có thể chấp nhận câu lẫn fact đúng và cũ hoặc bỏ sót cách nói tương đương. Phép đo này chỉ kiểm tra các chuỗi kỳ vọng, còn số token ước lượng theo ký tự chỉ mô tả kích thước ngữ cảnh, nên chưa đo được đầy đủ ngữ nghĩa, token theo tokenizer thật, độ trễ hay hóa đơn API.

**Test cá nhân và lỗi đã sửa**

Bốn test cốt lõi đầu tiên dùng dữ liệu tự đặt. Hai test sau dùng chuỗi đính chính, nhiễu và ca hồi quy ngoài lượt chạy benchmark đầy đủ. Các test trong [lab/tests/student/test_agents.py](../../lab/tests/student/test_agents.py) dùng state dưới `tmp_path` khi cần.

| Test cá nhân | Bằng chứng hành vi |
| --- | --- |
| `test_user_markdown_read_write_edit` | Hồ sơ mới rỗng và có kích thước 0. Ghi tạo thư mục và tệp đúng byte UTF-8. Edit sửa lần xuất hiện đầu tiên và giữ nguyên tệp nếu không tìm thấy chuỗi. Hai user dùng tệp riêng, đường dẫn bất hợp lệ bị chặn hoặc giữ trong root. |
| `test_compact_trigger` | Compact nhiều lần vẫn giữ fact đầu “Trần Minh Tuấn” trong summary, giữ đúng nội dung và thứ tự của hai tin nhắn cuối, đồng thời giữ nguyên thread ngắn. |
| `test_cross_session_recall` | Baseline nhớ ở thread cũ, quên ở thread mới và không tạo tệp. Advanced instance mới nhớ đủ ba fact từ đĩa. |
| `test_compact_reduces_prompt_load_on_long_thread` | Sau 24 lượt dài giống nhau, Advanced có compaction và tổng prompt token dương, thấp hơn Baseline. Baseline có 0 compaction. |
| `test_correction_noise_and_shared_thread_isolation` | Hồ sơ đổi từ Cần Thơ sang Quy Nhơn. Nơi đi họp Vũng Tàu, lời đùa CEO và câu hỏi về Cần Thơ không ghi đè hồ sơ. Hai user dùng `shared` vẫn có prompt và kết quả recall riêng. |
| `test_location_extraction_regression` | Câu mở đầu bằng “Ở công việc MLOps…” giữ Huế. Câu đính chính lưu đúng Đà Nẵng và giữ preference. |

[lab/results/pytest-core.txt](../../lab/results/pytest-core.txt) ghi `27 passed` và [lab/results/pytest-student.txt](../../lab/results/pytest-student.txt) ghi `6 passed`. Toàn suite đạt `53 passed, 0 failed`, còn bộ kiểm tra tệp bảo vệ báo `FROZEN OK: 39/39 protected files match.`

- **Lỗi đã phát hiện, cách sửa và bằng chứng kiểm lại:** Trong [dữ liệu Stress](../../lab/raw-data/advanced_long_context.json), lượt 8 mở đầu bằng “Ở công việc MLOps hiện tại…”. Mẫu `ở ...` quá rộng có thể lấy ngữ cảnh công việc làm nơi ở. Lượt 9 có đính chính “Đà Nẵng, còn các preference khác vẫn giữ”, nên lấy toàn bộ phần đuôi sẽ lưu thừa cụm về preference. Trước khi bổ sung test CP5, [`memory_store.py`](../../lab/src/memory_store.py) đã giới hạn mẫu `ở ...` trong `_profile_assertion` vào địa danh ở đầu giá trị hoặc cụm viết hoa giống tên riêng. `extract_profile_updates` cắt đuôi sau dấu phẩy cho `location` và chuẩn hóa địa danh đã biết. `test_location_extraction_regression` kiểm qua cả parser và agent, xác nhận giữ preference “ngắn gọn”. Chạy thử theo dữ liệu Stress xác nhận lượt 8 giữ `Huế` và lượt 9 lưu đúng `Đà Nẵng`.

## Bonus và tự đánh giá

Không thực hiện Bonus B1–B3 (`0/10`). Điểm tự đánh giá phần bắt buộc là **100/100**, chờ đối chiếu khi chấm và vấn đáp.

| Tiêu chí | Tự đánh giá | Bằng chứng |
| --- | ---: | --- |
| C1 | 5/5 | Hai agent gọi chung `estimate_tokens`. Test CP1 kiểm tra chuỗi rỗng và chuỗi có nội dung. |
| C2 | 10/10 | Test CRUD kiểm nội dung, byte UTF-8, sửa đúng lần xuất hiện đầu tiên, tách user và bảo vệ đường dẫn. |
| C3 | 15/15 | Test kiểm compact lặp, giữ recent và fact đầu trong summary, đồng thời giảm prompt trong thread dài. |
| C4 | 10/10 | Test CP2 và test recall kiểm tra bộ đếm lượt và prompt của Baseline, thread mới và việc không ghi hồ sơ. |
| C5 | 15/15 | Advanced đo đủ profile, summary và recent. Instance mới dùng cùng hồ sơ trả đúng ba fact. |
| C6 | 10/10 | Test bổ sung kiểm tra đính chính, lọc nhiễu, hai user dùng chung tên thread và hai mẫu hồi quy `location`. |
| C7 | 10/10 | Hai bảng đủ sáu chỉ số, công thức recall và quality, và estimator chung cho token. |
| C8 | 10/10 | Test CP4 kiểm giao thức train/recall. Runner cô lập state và hai lần chạy khớp từng byte. |
| C9 | 5/5 | Bốn test cốt lõi và hai test bổ sung có assertion về kết quả. Log cá nhân ghi 6 test đạt. |
| C10 | 10/10 | Báo cáo đúng tên, có bảng số đo, phân tích hội thoại ngắn và dài, giới hạn, khai báo AI và bằng chứng từ ba log. |
| **Tổng bắt buộc** | **100/100** | |
| **Bonus (B1–B3)** | **0/10** | Chưa triển khai confidence threshold, memory decay hoặc live mode. |

Bằng chứng hiện có trong phạm vi hai suite offline và các chuỗi tiếng Việt đã kiểm thử. Parser dựa trên quy tắc có thể bỏ sót cách diễn đạt mới. Baseline dùng `thread_id` làm khóa phiên, nên phía gọi cần cấp ID phiên riêng nếu nhiều người dùng chung instance. Ca cô lập user của CP3 kiểm tra Advanced.

## AI, tài liệu tham khảo và khó khăn

- **Công cụ AI và phần hỗ trợ:** Antigravity hỗ trợ lập kế hoạch và điều phối kiểm chứng. Codex GPT-6.2-Sol hỗ trợ triển khai mã nguồn, viết assertion, chạy test và soạn báo cáo. Bằng chứng lấy từ tệp và kết quả chạy thực tế trong worktree.
- **Tài liệu tham khảo:** [`docs/contracts.md`](../../docs/contracts.md) quy định interface, sáu chỉ số và thứ tự train/recall. [`docs/student_guide.md`](../../docs/student_guide.md) và [`docs/CHECKPOINTS.md`](../../docs/CHECKPOINTS.md) mô tả các hành vi cần kiểm tra. [`docs/RUBRIC.md`](../../docs/RUBRIC.md) quy định thang tự chấm. [`lab/src/vi_text.py`](../../lab/src/vi_text.py) cung cấp các hàm chuẩn hóa văn bản, tách câu và nhận diện địa danh.
- **Cách tự kiểm chứng:** Dùng `check_frozen.py` kiểm checksum 39/39 tệp, đọc hồ sơ UTF-8, hỏi lại ở instance mới và so sánh fact trước và sau đính chính. Autograder đạt 27/27, test cá nhân đạt 6/6 và toàn suite đạt 53/53. Chạy `benchmark.py` hai lần với state sạch, đối chiếu từng byte và lấy số liệu từ log đã lưu.
- **Khó khăn và quyết định thiết kế:** Từ “ở” có thể chỉ nơi ở hoặc mở đầu ngữ cảnh công việc, nên tôi kiểm tra `location` trước và sau từng lượt. Tôi tách persistent profile khỏi summary để giữ fact qua các phiên trong khi rút gọn lịch sử từng thread. Tôi đo riêng token hội thoại và prompt tokens để thấy chi phí đưa hồ sơ vào mỗi lượt Standard và mức giảm prompt do compaction trên Stress.
