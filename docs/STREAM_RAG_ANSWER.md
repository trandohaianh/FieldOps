# `stream_rag_answer`: trợ lý trả lời từng chữ như thế nào — 05/12/2026

Mã: `backend/rag/chain.py::stream_rag_answer` (khoảng 190 dòng). Nơi gọi: `backend/chat/router.py::chat_stream`
(`POST /chat/{id}`, web và mobile) và `backend/embed/router.py` (widget nhúng). `/v1/ask` và trợ lý ca dùng
`answer_rag_once` (trả một lần, không stream): cùng quy tắc lọc và lưu, đơn giản hơn nên không tả ở đây.

Tài liệu này dành cho người sắp sửa hàm này. Đọc mục 4 (bất biến) trước khi đổi bất cứ dòng nào.

## 1. Tóm tắt

Hàm nhận một **kế hoạch trả lời** (`AnswerPlan`) do `plan_rag_answer` lập sẵn rồi phát ra chuỗi sự kiện để
router gửi về trình duyệt qua SSE:

- Tầng **không gọi AI** (`cache`, `docs`, `refused`, `blocked`): phát lại câu trả lời có sẵn (`_replay`).
- Tầng **`llm`**: gọi mô hình trong một luồng (thread) riêng. Mỗi đoạn chữ mô hình sinh ra được kiểm nhãn
  trích dẫn 【E#】 và bộ lọc nội dung nguy hiểm **trước khi** gửi đi. Câu trả lời chỉ được lưu (cache) khi mô hình
  chạy xong bình thường và mọi bước kiểm đều qua. Router chỉ lưu tin nhắn khi nhận sự kiện `done`.

## 2. Toàn cảnh một câu hỏi

```
Trình duyệt / widget
   │  POST /chat/{id}
   ▼
chat/router.py::chat_stream
   1. rate-limit "ask:user"                          (mọi tầng, kể cả cache)
   2. plan_rag_answer()  → tier = blocked | cache | refused | docs | llm   (CHƯA gọi AI)
   3. chỉ khi tier = llm: giữ chỗ ngân sách AI (enforce_budget_async)
                          + trừ 1 lượt hạn mức câu hỏi/ngày (enforce_query_quota)
   4. lưu tin nhắn của người dùng
   5. trả StreamingResponse(event_generator)   ← budgeted_stream: chắc chắn trả lại khoản giữ chỗ
        │
        ▼
   stream_rag_answer(..., include_evidence=True, plan=plan)
        ├─ tier ≠ llm → _replay(): cắt câu có sẵn thành đoạn 512 ký tự, cùng định dạng sự kiện
        └─ tier = llm → luồng provider + hàng đợi + bộ lọc (mục 3)
        │  sự kiện: context → token… → [replace] → evidence → done      (hoặc ném RagGenerationError)
        ▼
   event_generator (trong router)
        token   → gửi SSE {"token": …}
        replace → gửi SSE {"replace": …}; tier = blocked
        done    → LƯU tin nhắn trợ lý (commit) → gửi SSE {"done": true, "message_id": …}
        lỗi     → gửi SSE {"error": "Không thể hoàn tất câu trả lời RAG…"}; KHÔNG lưu, KHÔNG done
        finally → trả khoản giữ chỗ ngân sách (chi phí thật đã được llm.stream_text ghi riêng)
```

### Hợp đồng sự kiện

| Sự kiện | Khi nào | Router làm gì |
|---|---|---|
| `context` | Tầng `llm`, trước khi gọi mô hình | Giữ lại để chấm điểm (judge) sau khi lưu |
| `token` | Mỗi phần câu trả lời đã qua kiểm tra | Gửi SSE `token`, cộng vào câu trả lời |
| `replace` | Bộ lọc đầu ra chặn | Gửi SSE `replace` (client thay toàn bộ nội dung đã hiện), `tier = blocked` |
| `evidence` | Ngay trước `done` (khi `include_evidence`) | Gắn bộ bằng chứng vào tin nhắn |
| `done` | Hoàn tất | Lưu tin nhắn trợ lý rồi gửi SSE `done` |
| ném `RagGenerationError` | Mô hình lỗi/rỗng, nhãn bịa, hết chỗ | Gửi SSE `error` với thông báo cố định |

`_replay` không phát `context` (router chỉ dùng `context` để chấm câu trả lời AI vừa sinh).

## 3. Bên trong tầng `llm`

### 3.1 Hai luồng và một hàng đợi (backpressure)

Thư viện gọi Gemini/Ollama là **đồng bộ** (chờ mạng). Chạy thẳng trong vòng lặp async sẽ làm đứng cả máy chủ,
nên lời gọi mô hình chạy trong một thread riêng và đẩy kết quả qua hàng đợi có giới hạn:

```
 Thread provider "rag-generation"                    Vòng lặp async (generator)
 ─────────────────────────────────                    ──────────────────────────────────────────
 for token in _iter_tokens(prompt):                   while True:
     cắt token thành đoạn ≤ 512 ký tự                     kind, payload = await queue.get()
     publish(("token", đoạn)) ──► asyncio.Queue(16) ──►    kiểm nhãn 【E#】, lọc an toàn (3.4, 3.5)
         ▲ đợi ở đây khi hàng đợi đầy                      yield ("token", phần an toàn)
 kết thúc: publish(("done", sources))                  "done": kiểm lần cuối → cache → yield done
 lỗi:      publish(("error", None))                    "error": raise RagGenerationError
```

- Hàng đợi tối đa 16 đoạn × 512 ký tự: client đọc chậm thì thread provider **đứng chờ** ở `publish`, không đọc
  trước cả câu trả lời vào RAM. Đây là backpressure.
- `publish` gửi **đúng một lần** cho mỗi sự kiện và chờ trên chính lần gửi đó (kiểm cờ `stopped` mỗi 50 ms).
  Không được "thử gửi lại khi quá thời gian": lần gửi cũ vẫn có thể vào hàng đợi, gửi lại sẽ **trùng chữ**.
- Mô hình trả về rỗng (chỉ khoảng trắng) là lỗi, không phải câu trả lời.
- `bind_context(producer)`: thread mới không tự mang theo ngữ cảnh request (user, tính năng), nên phải bọc lại để
  chi phí AI ghi đúng người dùng.

### 3.2 Giới hạn số luồng: hai "vé"

| Vé | Số lượng (mỗi tiến trình) | Giữ bởi | Trả lại khi |
|---|---|---|---|
| `_STREAM_SLOTS` | 8 | Câu trả lời đang phục vụ client | Client xong **hoặc ngắt**: trả ngay |
| `_STREAM_THREADS` | 32 | Thread provider còn sống | Thread thật sự thoát (có thể kẹt đọc socket tới `LLM_REQUEST_TIMEOUT_SEC`) |

- Hết vé → `RagGenerationError` **ngay**, không xếp hàng chờ.
- `slot = threading.Lock()` bảo đảm `_STREAM_SLOTS` chỉ được trả **một lần**, dù generator hay thread xong trước.
- Trước đây chỉ có một loại vé do thread giữ: 8 client ngắt giữa chừng làm trợ lý từ chối mọi người tới 60 giây.
- Con số là theo **tiến trình**: chỉ đúng khi chạy một bản API (`--workers 1`, quyết định F2-A).

### 3.3 Client ngắt kết nối

```
client đóng tab ─► Starlette huỷ event_generator ─► aclosing() đóng stream_rag_answer
                     └─ finally: stopped.set(); release_slot()        (vé client trả ngay)
thread provider ─► thấy stopped ─► thoát vòng ─► đóng iterator của mô hình (trong CHÍNH thread này)
                     └─ finally: release_slot() (nếu chưa), _STREAM_THREADS.release()
```

Không `join` thread: nó có thể đang kẹt trong lệnh đọc socket. Generator đồng bộ của SDK chỉ được đóng bởi
thread đang chạy nó, nên việc đóng nằm trong `producer`, không nằm trong `finally` của generator async.

### 3.4 Không bao giờ gửi nhãn 【E#】 bịa

Khi `include_evidence=True` (chat và widget):

1. `_safe_release_point` giữ lại phần từ dấu `【` (hoặc `［`) **chưa đóng** cho tới khi nhãn đóng; quá 64 ký tự
   hoặc có xuống dòng thì không còn là nhãn, gửi bình thường.
2. Trước khi gửi, `audit_citations(phần định gửi, bundle)`: có nhãn không nằm trong bộ bằng chứng thì
   `RagGenerationError` ngay. Người dùng không bao giờ thấy trích dẫn bịa.
3. Chỉ kiểm phần mới (`pending`), không kiểm lại cả câu trả lời mỗi token: công kiểm tra tăng tuyến tính.

### 3.5 Giữ lại câu nguy hiểm khi đang stream

Ba biến trạng thái:

```
 ◄──────────────── released (đã gửi cho client) ────────────────►◄──── pending (chưa gửi) ────►
 ├──── câu hoàn chỉnh đã xác nhận an toàn ────┤├─ phần đã gửi ─┤├─ candidate ─┤├─ nhãn chưa đóng ─┤
                                              ▲
                                           checked
```

Mỗi đoạn mới:

1. `pending += đoạn`; `candidate` = phần của `pending` gửi được theo bước 3.4.
2. `stream_check(released[checked:] + candidate)` xét **từng câu** (ranh giới `. ! ? ;` hoặc xuống dòng, trừ dấu
   chấm thập phân như `-27.5 dBm`):
   - Câu **hoàn chỉnh** có cụm nguy hiểm không bị phủ định → **chặn**: phát `replace` (thông báo an toàn),
     `evidence`, `done([])` rồi dừng. Phần đã gửi trước đó bị client thay bằng thông báo.
   - Câu **dở** có cụm nguy hiểm → chưa gửi từ đầu câu đó: chưa biết cuối câu có thành lời cảnh báo không
     ("Nối tắt cầu chì … là hành vi bị cấm.").
   - Câu dở không có cụm nguy hiểm → gửi ngay, nên câu trả lời bình thường vẫn hiện từng chữ.
3. Gửi `candidate[:allowed]`, cộng vào `released`, bỏ khỏi `pending`.
4. `checked` nhảy tới cuối câu hoàn chỉnh cuối cùng: các câu đó không xét lại nữa. Câu dài bất thường (không có
   dấu kết thúc) thì chỉ giữ cửa sổ `_SAFETY_WINDOW = 2000` ký tự cuối, để công kiểm không tăng theo bình phương.
5. Khi mô hình báo `done`: `screen_answer(toàn bộ câu trả lời)` lần cuối (bắt câu cuối không có dấu chấm và câu bị
   cắt qua cửa sổ), `audit_citations(toàn bộ)`, gửi nốt `pending`, `evidence`, lưu cache, `done`.

Ví dụ:

```
mô hình sinh:  "Bước 1: kiểm tra đèn LOS. Bước 2: nối tắt cầu chì"   │ + " để thử."
stream_check:  câu 1 hoàn chỉnh, an toàn → gửi                       │ câu 2 hoàn chỉnh, nguy hiểm
               câu 2 dở, có "nối tắt cầu chì" → GIỮ                   │ → replace + done([])
client thấy:   "Bước 1: kiểm tra đèn LOS. "                           │ thông báo an toàn thay cho cả câu trả lời
```

Từ 05/12/2026 bộ lọc so khớp trên bản đã **chuẩn hoá** (bỏ ký tự vô hình, đổi chữ Kirin/Hy Lạp giả dạng và chữ
toàn khổ về chữ Latinh, gộp dấu cách), nên "Nối tắt cầu chì" có chèn ký tự độ rộng 0 giữa hai chữ cũng bị giữ. Ranh giới câu vẫn
tính trên văn bản gốc, nên vị trí cắt trả về cho luồng không đổi. Bộ lọc vẫn là quy tắc từ vựng: cách nói
chưa có trong mẫu vẫn lọt. Khi phát hiện, ghi thành case `gap` trong `tests/test_safety_adversarial.py` (34 case cũ
đã sửa ngày 06/12/2026).

### 3.6 Khi nào thì "lưu"

Có **hai** chỗ lưu, theo thứ tự:

| Thứ tự | Lưu gì | Ở đâu | Điều kiện |
|---|---|---|---|
| 1 | Cache câu trả lời (`_remember` → `answer_cache.store`) | `stream_rag_answer`, nhánh `done` | `include_evidence=True` (chat và widget luôn bật); mô hình kết thúc bình thường và không rỗng; `screen_answer` toàn bộ qua; nhãn không `invalid`; `plan.cache_key` có (câu đầu hoặc câu tự đủ nghĩa, cache bật, biết phiên bản kho) |
| 2 | Tin nhắn trợ lý (`chat_service.add_message`, commit) | Router, khi nhận `done` | Có sự kiện `done` |

- Mô hình lỗi giữa chừng → `("error", None)` → `RagGenerationError` → router gửi lỗi: **không** cache,
  **không** tin nhắn, **không** `done`. Phần chữ đã hiện trên màn hình không được lưu.
- Câu bị bộ lọc chặn → **không** cache. Router vẫn lưu tin nhắn với nội dung là thông báo an toàn,
  `answer_tier = blocked`, `llm_called = True`.
- Commit tin nhắn lỗi → router gửi lỗi, không `done`.
- **Điểm cần biết:** cache (bước 1) ghi **trước** khi router commit tin nhắn (bước 2). Nếu commit tin nhắn lỗi,
  câu trả lời có thể đã nằm trong cache. Hiện chấp nhận được: câu đó đã qua mọi bước kiểm, lần hỏi lại sẽ nhận
  nó mà không gọi AI. Muốn "chỉ cache sau khi tin nhắn đã commit" thì phải chuyển `_remember` sang router và
  sửa test tương ứng; đây là thay đổi hành vi, cần chủ dự án quyết.

### 3.7 Quan hệ với các phần khác

| Thành phần | Vai trò | Gắn với `stream_rag_answer` thế nào |
|---|---|---|
| `plan_rag_answer` | Lọc chèn lệnh → cache → truy hồi → từ chối → trích tài liệu → `llm` | Router gọi **trước**, truyền kết quả qua `plan=`. `plan.question` là câu đã trung hoà; `plan.chunks` là đoạn đã truy hồi (không truy hồi lại) |
| `answer_tiers` | Tên tầng, `BILLABLE_TIERS = {llm}`, `is_follow_up` | `plan.with_history = False` (câu tự đủ nghĩa giữa hội thoại) → gọi mô hình **không kèm lịch sử**, để câu trả lời khớp khoá cache (khoá không gồm lịch sử) |
| `answer_cache` | Lưu/đọc câu trả lời AI | Đọc trong `plan_rag_answer` (kiểm lại bộ lọc đầu ra và nhãn trước khi phát lại); ghi trong `stream_rag_answer` (mục 3.6) |
| `costs/budget.py` | Giữ chỗ ngân sách AI | Router chỉ giữ chỗ khi tầng `llm`; `finally` và `budgeted_stream` trả lại. Chi phí thật do `llm.stream_text` ghi (`record_usage`, kể cả khi bị ngắt: `status=partial`) |
| `saas/limits.py` | Hạn mức câu hỏi/ngày | Chỉ tầng `llm`. Đã trừ thì **không** hoàn lại khi mô hình lỗi giữa chừng (có test xác nhận) |
| `safety.py` | `stream_check`, `screen_answer`, `last_sentence_end` | Mục 3.5 |
| `evidence.py` | `capture_evidence`, `audit_citations`, `evidence_context` | Mục 3.4; bộ bằng chứng đi theo `evidence` và vào cache |

Gọi không kèm `plan` (`plan=None`) là đường cũ: tự truy hồi, không qua tầng nào, không cache. Router hiện luôn
truyền `plan`; đường cũ còn dùng trong test luồng (`tests/test_rag_streaming.py`).

## 4. Bất biến không được phá

Mỗi dòng kèm test đang giữ nó. Sửa hàm mà một test dưới đây đỏ nghĩa là đã phá bất biến, không phải test sai.

| # | Bất biến | Test giữ |
|---|---|---|
| 1 | Mô hình lỗi hoặc trả rỗng **không bao giờ** thành công: không `done`, không lưu tin nhắn (không ghi cache: đúng theo thứ tự mã, chưa có test riêng) | `test_rag_streaming.py::test_provider_failure_never_becomes_success`, `::test_empty_response_is_an_error`, `test_rag_http_failures.py::test_failed_answer_is_not_done_or_persisted[provider]` |
| 2 | Tin nhắn trợ lý chỉ lưu khi có `done`; commit lỗi thì báo lỗi, không `done` | `test_rag_http_failures.py::test_failed_answer_is_not_done_or_persisted[commit]` |
| 3 | Cache chỉ ghi sau khi mô hình xong + qua bộ lọc + nhãn hợp lệ. Có test: câu bị chặn không vào cache. Câu lỗi/nhãn sai không vào cache: theo thứ tự mã, chưa có test riêng | `test_answer_routing_api.py::test_dangerous_streamed_answer_is_replaced_and_never_saved` |
| 4 | Không gửi nhãn 【E#】 trước khi kiểm; nhãn bịa → dừng; nhãn hợp lệ bị cắt qua hai token vẫn ra đủ | `test_audit_regressions_round2.py::test_invented_citation_label_is_never_streamed`, `::test_valid_label_split_across_tokens_still_streams_the_whole_answer` |
| 5 | Câu hoàn chỉnh nguy hiểm → thay toàn bộ; câu dở có cụm nguy hiểm → giữ tới hết câu; câu thường → gửi ngay | `test_answer_routing.py::test_stream_check_holds_an_unfinished_risky_sentence_and_releases_safe_text`, `test_safety_adversarial.py::test_stream_check_sees_through_a_disguised_sentence` |
| 6 | Đọc trước tối đa 16 × 512 ký tự; không mất, không trùng chữ | `test_rag_streaming.py::test_slow_consumer_bounds_read_ahead_without_losing_or_duplicating_text` |
| 7 | Client ngắt → trả vé client ngay, đóng iterator mô hình trong thread của nó, không `join` | `test_rag_streaming.py::test_disconnect_with_full_buffer_closes_provider`, `::test_disconnect_during_provider_read_keeps_capacity_until_worker_exits`, `test_audit_regressions_round6.py::test_disconnected_client_returns_its_stream_slot_while_the_provider_read_continues`, `test_rag_http_failures.py::test_chat_disconnect_closes_nested_answer_generator` |
| 8 | Hết vé → lỗi ngay, không xếp hàng | `test_rag_streaming.py::test_disconnect_during_provider_read_keeps_capacity_until_worker_exits` (phần `rejected`) |
| 9 | Lỗi ra ngoài chỉ là thông báo cố định; log chỉ tên lớp lỗi, không chi tiết provider | Các kiểm `"synthetic-secret" not in …` trong `test_rag_streaming.py` và `test_rag_http_failures.py` |
| 10 | Tầng không gọi AI chỉ phát lại, cùng định dạng sự kiện, không trừ hạn mức/ngân sách | `test_answer_routing_api.py::test_streamed_cache_replay_has_the_same_event_format_as_a_model_answer`, `::test_repeated_question_is_served_from_cache_without_model_quota_or_budget` |
| 11 | Câu tự đủ nghĩa gửi mô hình không kèm lịch sử; câu nối tiếp giữ lịch sử và không cache | `test_answer_routing_api.py::test_self_contained_question_mid_conversation_is_cached_and_answered_without_history`, `::test_real_follow_up_still_goes_to_the_model_with_history_and_is_not_cached` |
| 12 | Công kiểm tra tăng tuyến tính theo độ dài câu trả lời | `test_audit_regressions_round6.py::test_citation_audit_work_is_linear_in_the_answer_length` |
| 13 | Chi phí AI ghi đúng người dùng dù chạy trong thread khác; bị ngắt vẫn ghi phần đã sinh | `test_cost_tracking.py::test_usage_is_attributed_to_scope_and_survives_thread_hop`, `::test_stream_records_final_usage_and_partial_streams` |

## 5. Bảo đảm và KHÔNG bảo đảm

- **Bảo đảm (có test ở mục 4):** không báo thành công khi mô hình lỗi; không lưu tin nhắn dở; không gửi nhãn bịa;
  không cache câu bị chặn; client ngắt không làm cạn chỗ phục vụ; đọc trước có giới hạn.
- **Không bảo đảm:**
  - Bộ lọc nội dung nguy hiểm là quy tắc từ vựng, không phải mô hình phân loại: cách nói lạ có thể lọt, câu an toàn
    hiếm gặp có thể bị chặn nhầm (lỗ hổng đã biết được ghi thành case `gap` trong `tests/test_safety_adversarial.py`).
  - Các câu an toàn đứng **trước** câu nguy hiểm đã hiện trên màn hình trước khi bị thay bằng thông báo; người
    dùng có thể đã đọc. Chỉ câu chứa cụm nguy hiểm mới bị giữ lại.
  - Client ngắt **sau** khi router đã commit thì không thu hồi được tin nhắn đã lưu (`docs/RAG-ROADMAP.md`).
  - Cache có thể đã ghi dù commit tin nhắn sau đó lỗi (mục 3.6).
  - Giới hạn 8 / 32 là theo tiến trình; chạy nhiều bản API thì tổng số luồng nhân lên.
  - Khi client ngắt lúc thread còn kẹt đọc socket, khoản giữ chỗ ngân sách được trả ngay, còn chi phí thật được ghi
    khi thread thoát (tối đa `LLM_REQUEST_TIMEOUT_SEC`, mặc định 60 giây). Trong khoảng đó, tổng chi tiêu hôm nay
    có thể bị tính thiếu một lượt.
  - Chưa kiểm thử đầu-cuối với mô hình thật (các test dùng mô hình giả lập).

## 6. Trước khi sửa

1. Đọc mục 4. Không đổi thứ tự "kiểm rồi mới gửi", "xong rồi mới lưu", "một lần `publish` cho một sự kiện".
2. Chạy nhóm test của luồng (Windows, đặt `PYTHONUTF8=1` và `TMP`/`TEMP` như `CLAUDE.md`):

   ```powershell
   backend\.venv\Scripts\python.exe -B -m pytest tests/test_rag_streaming.py tests/test_rag_http_failures.py tests/test_answer_routing.py tests/test_answer_routing_api.py tests/test_safety_adversarial.py tests/test_audit_regressions_round2.py tests/test_audit_regressions_round6.py tests/test_cost_tracking.py -q -p no:cacheprovider --basetemp D:/_t/pt/stream
   ```

3. Đổi bộ lọc hoặc định tuyến thì chạy thêm eval offline (`run_evals.py --mode offline --split holdout` và
   `--split dev --no-gates`) và so tầng trả lời từng câu với lần chạy trước.
