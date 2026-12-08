# FieldOps — hướng dẫn cho trợ lý AI
Cập nhật 07/12/2026

FieldOps là nền tảng vận hành dịch vụ hiện trường (sửa mạng cáp quang FTTH, thiết bị viễn thông). Trưởng đội/điều phối dùng web để tạo và giao ca, xếp lịch tuyến, nạp SOP và kết nối CRM/NMS. Kỹ thuật viên dùng app mobile, kể cả khi mất sóng, để làm checklist, chụp ảnh, ký biên bản đóng ca và hỏi trợ lý RAG. Trợ lý chỉ trả lời theo tài liệu của đội và có nhãn nguồn 【E#】. Repo công khai làm portfolio. Giai đoạn hiện tại là giai đoạn 1 của `docs/PRD.md`: một đội thật, hạ tầng 0 đồng, dưới 50 người dùng, hạn 06/12/2026. Đã code và test đạt M1–M15. Bước 7–8 (bảo mật, hiệu năng, diễn tập khôi phục) đã làm. Bước 9 (triển khai) chưa làm thật vì còn chờ chủ dự án làm các việc cần tài khoản.

## Chính sách repo
- GitHub `trandohaianh/RAG-AI-` là repo **PUBLIC**. Push bình thường, **không force-push**.
- Nhánh làm việc là `fullstack/fieldops-production`. CI chạy khi push lên `main` hoặc `fullstack/**`. `deploy/cloud/deploy.sh` mặc định lấy `origin/main`. Việc gộp vào `main` do chủ dự án quyết.
- Không bao giờ commit các file sau:
  - `.env`, `.env.local` và các `.env.*` (trừ `.env.example`)
  - `TAI-KHOAN.md`, `*.docx`, các file `*.html` ở thư mục gốc
  - `evaluation.local/`, `portfolio/`, mọi thư mục `secrets/` và `tls/`
  - dữ liệu chạy trong `data/` (`app.db`, `chroma_db/`, `uploads/`, `_backup/`)
- Hook pre-commit `forbid-secret-files` và job CI `lint` chặn các file trên.
- Tài khoản demo: xem `TAI-KHOAN.md`. File này chỉ có trên máy, không có trên repo. Không chép giá trị trong đó vào file khác hay ra màn hình.
- Repo công khai nên chỉ đưa vào nội dung của FieldOps. Không đưa thông tin cá nhân, tài liệu khách thật hay nội dung không thuộc dự án. Dữ liệu demo chỉ lấy từ bộ giả lập trong `examples/`.
- Nếu lộ khoá thì phải thu hồi và cấp khoá mới. Chỉ xoá khỏi lịch sử git là chưa đủ.

## Kiến trúc
```
Web Next.js 16 (frontend/) ──┐
Mobile Expo 57 (mobile/)  ───┼──► FastAPI (backend/, 1 tiến trình, --workers 1)
CRM/NMS (webhook ký HMAC) ───┘        │
   ├─ SQLite data/app.db (user, đội, ca, chat, chi phí); có thể đổi sang PostgreSQL qua DATABASE_URL
   ├─ ChromaDB data/chroma_db: mỗi đội một collection workspace_{id}, mỗi người user_{id}
   ├─ data/uploads + ảnh hiện trường (đã xoá EXIF/GPS, xem qua URL ký có hạn 15 phút)
   ├─ Redis (tuỳ chọn, REDIS_URL): cache truy xuất, rate-limit dùng chung
   └─ RAG:
        nạp tài liệu: PDF/DOCX/TXT, ảnh → OCR Gemini → tách đoạn → embedding Gemini → Chroma + BM25
        hỏi: rag/chain.py::plan_rag_answer
             lọc chèn lệnh → cache → truy xuất lai (BM25L + vector, gộp RRF) → rerank (Cohere nếu có khoá)
             → từ chối | trích nguyên văn SOP | gọi LLM (Gemini hoặc Ollama qua LLM_PROVIDER)
             → lọc đầu ra → stream SSE kèm bằng chứng 【E#】
Pipeline hằng ngày: backend/pipeline/jobs/runner.py (KPI, kiểm chất lượng, retention, backup)
   thay Airflow trên máy nhỏ; airflow/dags/ là phương án thay thế, không bật cả hai cùng lúc
Medallion (tuỳ chọn, MEDALLION_ENABLED): PostgreSQL bronze → silver → gold, kiểm bằng gx/ + backend/validation/
Giám sát: /metrics (Prometheus, production cần Bearer METRICS_TOKEN) → Grafana; cảnh báo ở monitoring/alerts/
```
- `backend/main.py` tạo app và gắn router.
- `backend/config.py` là nơi duy nhất đọc biến môi trường. Thứ tự đọc: `backend/.env`, rồi `.env` ở gốc; giá trị ở gốc thắng.
- `backend/database.py` tạo engine. Với SQLite có WAL, `busy_timeout` 30 giây và bật khoá ngoại.
- `backend/schema_migrations.py` chứa migration đánh số do dự án tự viết (không dùng Alembic).
- Mỗi package tính năng trong `backend/` theo mẫu `router.py` / `schemas.py` / `models.py` / `service.py`:
  - `auth/`: đăng nhập email và Google, cookie phiên, rate-limit, lời mời đăng ký, quyền riêng tư (tải dữ liệu, xoá tài khoản).
  - `field/`: lõi hiện trường. Gồm ca và checklist, `photos.py`, `closures.py` (biên bản đóng ca), `geocode.py` (Nominatim), `push.py` (Expo Push), `dispatch.py` (xếp tuyến), `integrations/` (webhook CRM/NMS và outbox: `inbound.py` nhận, `outbound.py` gửi và outbox, `management.py` API quản lý, `security.py` ký HMAC và chặn SSRF, `retention.py` dọn bản ghi cũ).
  - `rag/`: `ingest.py`, `retriever.py`, `bm25.py`, `rerank.py`, `chain.py`, `answer_tiers.py`, `answer_cache.py`, `safety.py`, `pii.py`, `grounding.py`, `evidence.py`, `judge.py`, `llm.py`.
  - `rag/technical/`: Technical RAG, mô-đun bật riêng, chưa nối vào chat (`docs/TECHNICAL-RAG.md`).
  - `chat/`: hội thoại.
  - `docs/`: router tài liệu người dùng nạp lên, **không phải** thư mục tài liệu của dự án.
  - `costs/`: ngân sách và sổ chi phí AI.
  - `saas/`: API key, embed token, hạn mức truy vấn theo ngày.
  - `billing/`: Stripe, tuỳ chọn.
  - `embed/`: widget nhúng.
  - `public_api/`: `/v1/ask`.
  - `admin/`, `analytics/`.
- Các thư mục khác trong `backend/`:
  - `pipeline/`: job vận hành và Medallion.
  - `evals/`: bộ eval 68 câu (dev 56 / holdout 12, có `baselines/`, `thresholds.json`).
  - `evaluation/`: mẫu dataset trên tài liệu thật.
  - `scripts/`: script chạy tay hoặc trong CI.
- `frontend/`:
  - `app/` là route: `(app)/` cho trang sau đăng nhập, `(auth)/` cho đăng nhập, `embed/` cho widget.
  - `components/`: `field/` cho màn ca, `ui/` cho thành phần UI cơ bản.
  - `lib/`: `api.ts`, `offlineQueue.ts` (IndexedDB), `auth.tsx`.
  - `proxy.ts` đặt CSP có nonce (Next 16 dùng `proxy.ts` thay cho middleware).
- `mobile/`: `screens/`, `components/`, `navigation/` và `lib/` (`api.ts`, `fieldOffline.ts` giữ hàng đợi trong SecureStore, `mySchedule.ts`, `push.ts`). URL API lấy từ `EXPO_PUBLIC_API_URL`.
- `tests/`: pytest cho backend và `client_state.test.cjs` cho logic `lib/` của web và mobile. `field_page_e2e_support.py` là dữ liệu và API giả lập của E2E màn ca, không phải file test.
- Triển khai:
  - `deploy/cloud/`: 1 VM Oracle với Caddy HTTPS (`setup-vm.sh`, `deploy.sh`, `smoke.sh`).
  - `deploy/production/`: Compose nhiều dịch vụ sau nginx. `docker-compose.yml` ở gốc include file Compose trong thư mục này.
  - `render.yaml`: cấu hình Render gói free.
- `examples/fieldops-sop-demo/`: 8 SOP giả lập và 60 câu hỏi. `reports/`: báo cáo audit 01–08. `infra/postgres/init.sql`: schema Medallion.

## Lệnh thường dùng (Windows)
Python của backend là `backend\.venv\Scripts\python.exe` (3.12.4). Trước khi chạy test, đặt biến môi trường trong PowerShell:
```powershell
$env:PYTHONUTF8 = "1"; $env:TMP = "D:\_t\tmp"; $env:TEMP = "D:\_t\tmp"
```
Chạy app:
- `CHAY.bat` (bấm đúp):
  - Lần đầu tạo `backend\.venv` và cài `requirements.txt`.
  - Mở API ở cổng 8000 và web ở 3000 (hoặc 3001 nếu cổng 3000 đã bị chiếm).
  - Cần `.env` có `GEMINI_API_KEY` và `SECRET_KEY`.
- `.\start-web.ps1`: mở 2 cửa sổ API và web, rồi mở trình duyệt. Thêm `-Micro` để mở widget nhúng.
- Chỉ chạy API: `cd backend; .\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000`. Swagger ở `/docs`.
- Chỉ chạy web: `cd frontend; node node_modules/next/dist/bin/next dev -p 3001`.
- Mobile: `cd mobile; node node_modules/expo/bin/cli start`.
- Docker đầy đủ: chạy `python -B deploy/production/bootstrap_local.py` (lần đầu), rồi `docker compose up --build`.

Kiểm thử (đúng các bước CI trong `.github/workflows/ci.yml`):
```powershell
backend\.venv\Scripts\python.exe -B -m pytest tests/ -q -p no:cacheprovider --basetemp D:/_t/pt/fieldops
backend\.venv\Scripts\python.exe -B -m pytest tests/test_answer_routing.py -q --basetemp D:/_t/pt/routing   # một file
node --test tests/client_state.test.cjs          # 34 test client; dùng typescript ở frontend/node_modules, không có thì ở mobile/node_modules
python -I -m pytest --noconftest tests/test_web_field_page_e2e.py -q -p no:cacheprovider   # E2E màn ca, API giả lập: Python có playwright + web đang chạy ở FIELDOPS_WEB_URL
backend\.venv\Scripts\python.exe -B backend/scripts/check_dependencies.py
backend\.venv\Scripts\python.exe -B backend/scripts/run_rag_evaluation.py --mode validate-only
backend\.venv\Scripts\python.exe -B backend/scripts/run_eval_benchmark.py --offline --output fieldops_eval_results.json --fail-on-regression
backend\.venv\Scripts\python.exe -B backend/scripts/run_evals.py --mode offline --split dev --no-gates --output-dir reports/evals
backend\.venv\Scripts\python.exe -B backend/scripts/run_evals.py --mode offline --split holdout --output-dir reports/evals   # cổng chặn
```
Lint và typecheck:
```powershell
ruff check backend tests; ruff format --check backend tests        # CI dùng ruff==0.14.0; backend\.venv chưa có ruff (cần kiểm nơi cài)
cd frontend
node node_modules/eslint/bin/eslint.js --max-warnings=20 .
node node_modules/prettier/bin/prettier.cjs --check .
node node_modules/typescript/bin/tsc --noEmit --incremental false
node node_modules/next/dist/bin/next build
cd ..\mobile
node node_modules/eslint/bin/eslint.js --max-warnings=10 .   # Expo flat config (eslint.config.js); số cảnh báo chỉ được giảm
node node_modules/typescript/bin/tsc --noEmit --incremental false
node --test ../tests/client_state.test.cjs                    # test client bằng TypeScript 6 của mobile (như job CI typecheck-mobile)
```
Vận hành (chạy trong `backend/`; các lệnh này ghi vào `data/`, nên hỏi trước khi chạy trên dữ liệu thật):
- `python -m pipeline.jobs.runner`: chạy chuỗi job hằng ngày một lần. Thêm `--only <task>` để chạy riêng một job.
- `python -m pipeline.jobs.restore --list` để xem các bản sao lưu, `--latest --dry-run` để chỉ kiểm tra. `--yes` sẽ ghi đè dữ liệu đang dùng.
- `python -B backend/scripts/calibrate_answer_tiers.py` (chạy từ gốc repo): hiệu chỉnh lại ngưỡng định tuyến câu trả lời.

## Quy tắc code
- Package tính năng ở backend có 4 file như trên:
  - `router.py` chỉ nhận request, kiểm quyền rồi gọi service.
  - Nghiệp vụ nằm trong `service.py`, gọi được từ job, script và test.
- Mọi biến môi trường đọc trong `backend/config.py`. Biến lộ ra trình duyệt hoặc app phải bắt đầu bằng `NEXT_PUBLIC_` / `EXPO_PUBLIC_`. Thêm biến mới thì ghi tên vào `.env.example`, chỉ ghi giá trị rỗng hoặc giá trị ví dụ.
- Đổi schema:
  - Thêm một `Migration(n, "tên", hàm)` mới trong `backend/schema_migrations.py`. Không sửa migration đã phát hành.
  - Cập nhật danh sách phiên bản trong `tests/test_schema_migrations.py` và `tests/test_postgres_migrations.py`.
  - Hiện có 11 migration; bản mới nhất là `11 message_answer_tier`.
- Phân quyền:
  - Mọi kiểm tra quyền làm ở backend: người ngoài đội nhận 404.
  - Chỉ trưởng đội (`owner`) được nạp hoặc xoá tài liệu đội và sửa thông tin ca.
  - Tài liệu của mỗi đội nằm trong collection riêng; khoá cache cũng gồm `workspace_id`.
- Thao tác offline:
  - Mỗi thao tác mang `client_action_id`. Gửi lại cùng mã thì nhận lại kết quả cũ; cùng mã mà khác nội dung thì nhận 409.
  - Tính năng mới có thao tác offline phải theo cơ chế này. Mobile giữ hàng đợi trong SecureStore, web giữ trong IndexedDB.
- RAG:
  - Mọi lời gọi LLM phải đi qua ngân sách (`backend/costs/budget.py`).
  - Các tầng không gọi AI (`blocked`, `cache`, `refused`, `docs`) không được trừ hạn mức hay ngân sách.
  - Câu trả lời chỉ được lưu sau khi provider chạy xong và lưu thành công.
  - Lỗi provider trả thông báo cố định hoặc 503, không để lộ chi tiết.
- Đặt tên:
  - Python: `snake_case`. Lớp: `PascalCase`; schema kết thúc bằng `In` / `Out` / `Create` / `Update`. Hằng số: `UPPER_SNAKE_CASE`.
  - Bảng: `snake_case` số nhiều, có tiền tố theo tính năng (`field_*`). Endpoint: danh từ số nhiều, chữ thường, nối bằng `-`.
  - Component: `PascalCase.tsx`. Module TS không có JSX: `camelCase.ts`. Hook: `useXxx`.
  - Test: `tests/test_<tính năng>.py`, tên test mô tả hành vi.
- Ngôn ngữ: giao diện và thông báo cho người dùng viết tiếng Việt. Tên trong mã luôn tiếng Anh. Comment giải thích "vì sao" có thể viết tiếng Việt.
- Kích thước file:
  - Mục tiêu dưới khoảng 800 dòng. Chỉ tách file khi đã có test bao phủ; chưa có thì viết test trước.
  - Đang vượt (đếm 07/12/2026): `tests/client_state.test.cjs` (907 dòng), `mobile/lib/api.ts` (869).
  - Đã tách: `page.tsx` màn ca còn 530 dòng; `field/integrations` thành package, file lớn nhất 279 dòng; E2E màn ca còn 482 dòng, phần giả lập sang `tests/field_page_e2e_support.py` (388).
- Lint:
  - ruff (E, F, W, I, B, UP; dòng 120; nhắm py311) và ruff format.
  - ESLint web cho phép tối đa 20 cảnh báo, mobile tối đa 10 (quy tắc React Compiler để mức cảnh báo); các con số này chỉ được giảm. Prettier lo định dạng (web).
- Commit:
  - Commit trước khi làm thay đổi rủi ro.
  - Không gộp thay đổi format cơ học với thay đổi hành vi trong cùng một commit.
  - Commit message viết tiếng Việt (`docs/CONVENTIONS.md` §2).
- Tính năng mới:
  - Viết bản thiết kế `docs/design/Mxx_<tên>.md` (mục tiêu, hiện trạng, thiết kế, file sẽ sửa, test sẽ viết, rủi ro, câu hỏi cho chủ dự án, §8 kết quả).
  - Chủ dự án chọn phương án xong mới code. Mẫu: M11–M15.
- Tài liệu và báo cáo:
  - Mọi số đo phải ghi nguồn.
  - Ghi rõ "bảo đảm / không bảo đảm" như `docs/DECISIONS.md` và `docs/RAG-ROADMAP.md`.
  - Không nâng số liệu giả lập thành "độ chính xác thực tế".

## Cách làm việc
- Trao đổi và báo cáo bằng tiếng Việt dễ hiểu, ít thuật ngữ; nói rõ việc đang ở giai đoạn nào trong quy trình 10 bước: yêu cầu → kiến trúc → CSDL → UI/UX → dựng dự án → tính năng → bảo mật → kiểm thử → triển khai → bảo trì.
- Chưa rõ yêu cầu hoặc chưa được chủ dự án xác nhận thì chưa viết code. Hỏi trước khi đổi kiến trúc, xoá/ghi đè dữ liệu, đổi CSDL có rủi ro, dùng dịch vụ trả phí hoặc triển khai production.
- TDD: viết test trước, chạy thấy FAIL, rồi mới sửa code tới khi PASS. Xong chạy typecheck + lint. Việc giao diện: chạy app thật, chụp màn hình và tự kiểm (bố cục, chữ, trạng thái lỗi/rỗng).
- Báo cáo tách rõ: đã viết / đã chạy / test đạt / đã triển khai / chủ dự án đã nghiệm thu.
- Chỉ commit khi được yêu cầu; commit message tiếng Việt, ngắn, nói thay đổi gì. Không force-push. Không in token, mật khẩu, khoá ra màn hình hay vào file.
- Máy phát triển Windows: không ghi thêm gì vào ổ C. Phần mềm/model cài ở E:\ (Ollama: E:\Ollama), tệp tạm và script thử để ở D:\_t (đặt TMP/TEMP=D:\_t\tmp). Tránh gọi npm/npx trực tiếp (ghi log vào ổ C): gọi `node node_modules/...`, hoặc đặt npm_config_cache và npm_config_logs_dir về D:\_t.

## Bẫy đã biết
- **Đường dẫn dài trên Windows:** luôn dùng `--basetemp D:/_t/pt/<tên>` ngắn. Thư mục tạm dài vượt 260 ký tự sẽ gây `FileNotFoundError` giả. Đặt `PYTHONUTF8=1` để tránh lỗi mã hoá tiếng Việt.
- **Test không gọi truy xuất thật:** `tests/conftest.py` chặn `rag.chain.retrieve`. Test nào đi qua chuỗi RAG phải giả lập `rag.chain.retrieve` hoặc `plan_rag_answer`, nếu không sẽ báo `AssertionError`. Không bao giờ để test gọi Gemini bằng khoá trong `.env`.
- **Test bị bỏ qua (skip) một cách lặng lẽ:**
  - Test PostgreSQL cần `FIELDOPS_TEST_POSTGRES_URL` trỏ tới CSDL test riêng.
  - E2E màn ca `tests/test_web_field_page_e2e.py` (21 test, phần giả lập ở `tests/field_page_e2e_support.py`) giả lập toàn bộ API: chỉ cần playwright và web đang chạy (`FIELDOPS_WEB_URL`, mặc định `http://localhost:3001`). Chạy bằng Python có playwright với `--noconftest` (conftest cần venv backend); chạy bằng `backend\.venv` thì 21 test này bị skip.
  - Test trình duyệt (`tests/test_web_chat_open.py`, `tests/test_web_ui_lively.py`) cần playwright, cần web và API đang chạy (`FIELDOPS_WEB_URL` mặc định `http://localhost:3001`, `FIELDOPS_API_URL`) và cần `FIELDOPS_UI_EMAIL` / `FIELDOPS_UI_PASSWORD`. Lấy tài khoản từ `TAI-KHOAN.md`, không in ra.
  - Vì vậy "pytest đạt" trên máy chưa có nghĩa là các test này đã chạy. Báo cáo phải nêu số test bị skip.
- **SQLite chỉ cho một tiến trình ghi (quyết định F2-A):**
  - Chỉ chạy một bản API (`--workers 1`) trên một máy.
  - Không mở hai bản API dùng chung `data/`.
  - Chỉ mục BM25 và cache nằm trong RAM của từng tiến trình. Rate-limit chỉ dùng chung được khi có `REDIS_URL`.
- **`data/app.db` là dữ liệu dev đang dùng.** Không xoá hay ghi đè; muốn thử thì sao chép ra `D:\_t`. Khôi phục chỉ chạy với `--dry-run` nếu chưa được phép.
- **`backend/field/integrations/` (package, tách ngày 06/12/2026):** `__init__.py` re-export mọi tên cũ nên import cũ vẫn chạy, nhưng monkeypatch phải vá ở module định nghĩa (`outbound`, `security`, `inbound`…). Vá qua `field.integrations` không tới được code đã tách và test xanh giả. `tests/test_field_integrations_package.py` chặn kiểu vá sai này.
- **Lệnh tốn tiền:** `run_evals.py --mode live`, `--judge`, `run_rag_evaluation.py --allow-external-calls` / `--generate` đều gọi Gemini và tốn token. Phải hỏi trước. `--update-baseline` chỉ dùng sau khi cải tiến có chủ đích và được đồng ý.
- **Cài đặt Python:**
  - `requirements.txt` ghim `numpy<2` và `chromadb==1.5.9`.
  - `backend/install.ps1` còn cài `chromadb==0.6.3` (cách vá wheel Windows cũ), lệch với requirements (cần kiểm). Nên cài bằng `pip install -r backend/requirements.txt` như `CHAY.bat` và CI.
  - Technical RAG dùng venv riêng `.technical-runtime/.venv`, không cài chồng lên venv ứng dụng. Trên máy này grpcio 1.85 bị Windows Application Control chặn, phải dùng bản 1.84.
- **Cổng:** Grafana trong Docker có thể chiếm cổng 3000. `start-web.ps1` khi đó tự chọn 3001. CORS của API phải khớp cổng web (`CORS_ORIGINS`).
- **`.env`:** `backend/start.ps1` đòi có `backend/.env`, còn `CHAY.bat` và `config.py` chấp nhận `.env` ở gốc (giá trị ở gốc thắng). Không đọc hay in nội dung `.env`.
- **Next.js 16 và Expo 57 có thay đổi lớn:**
  - Với mobile, đọc `mobile/AGENTS.md`: phải xem tài liệu Expo đúng phiên bản (https://docs.expo.dev/versions/v57.0.0/) trước khi viết code.
  - Next 16 dùng `proxy.ts`, ESLint dạng flat config.
  - `next dev` tự ghi khối hướng dẫn vào `frontend/AGENTS.md` (đã commit; `frontend/CLAUDE.md` trỏ tới nó, giống `mobile/`). Nó còn đổi `frontend/next-env.d.ts` sang đường dẫn `.next/dev/types`: đừng commit thay đổi đó, trả lại bằng `git checkout -- frontend/next-env.d.ts`.
  - `mobile/` dùng TypeScript 6 (luôn bật `esModuleInterop`), frontend dùng 5.9. Trong `tests/client_state.test.cjs`, mock có `default` phải kèm `__esModule: true`; thiếu thì test chỉ đạt với TypeScript của frontend.
- **Bộ lọc an toàn và định tuyến câu trả lời chỉ dựa trên quy tắc từ vựng** (regex, tỉ lệ trùng từ). Ngưỡng được hiệu chỉnh trên 68 câu giả lập với embedding băm offline, nên đổi ngưỡng phải chạy lại `calibrate_answer_tiers.py` và bộ eval. Tắt từng tầng bằng `RAG_ANSWER_CACHE=0`, `RAG_DOCS_TIER=0`, `RAG_MIN_RELEVANCE=0`.
  - `safety.py` so khớp trên bản chuẩn hoá ký tự (ký tự vô hình, ký tự "tag", chữ Kirin/Hy Lạp giả dạng, chữ toàn khổ, leetspeak, chữ cách rời, nhiều dấu cách). Bản chuẩn hoá chỉ dùng để so khớp; văn bản gửi đi chỉ đổi khi bị trung hoà.
  - Lưới an toàn: `tests/test_safety_adversarial.py` (363 case). 34 case `gap` cũ đã sửa ngày 06/12/2026 (`docs/RAG-ROADMAP.md`), hiện không còn `gap`. Lỗ hổng mới tìm thấy thì ghi thành `gap(...)` (`xfail(strict=True)`); sửa xong test báo XPASS (đỏ): đổi `gap` thành `ok`. Mỗi lần sửa thêm câu gần giống ở chiều ngược lại (câu kỹ thuật vẫn qua, câu tấn công vẫn bị chặn).
  - Đổi `safety.py`, `pii.py` hoặc `is_follow_up` thì chạy file test này, `tests/test_answer_routing*.py` và eval offline (holdout + dev), so tầng trả lời từng câu với lần trước.
- **Không bật cùng lúc** DAG Airflow và `pipeline.jobs.runner --schedule`.
- **Venv cũ trong tài liệu:** `backend\.pytest_security_runtime_tmp\.venv` không còn; lệnh trong tài liệu đã đổi sang `backend\.venv` (05/12/2026), tên cũ chỉ còn trong ghi chép lịch sử. Venv công cụ pip-audit `backend\.pytest_security_tmp\tooling` trong `docs/DEPENDENCY-SECURITY.md` cũng không còn: cần tạo lại khi chạy audit.

## Việc đang dở / bước tiếp theo
- Nhánh trên GitHub đã có các commit ngày 06/12/2026 (tới `d688ecf`, gộp `main` vào nhánh; theo `origin/fullstack/fieldops-production` lần fetch gần nhất). Các commit ngày 07/12/2026 **chưa push**, chờ chủ dự án duyệt:
  - `c199820` bỏ module chết `deploy/production/runtime/resources.py`; `958ae00` test không còn để lại `__pycache__` trong `deploy/production`.
  - `661ede6` commit `frontend/AGENTS.md` + `frontend/CLAUDE.md`; `2f67385` biến webhook gửi ra vào `config.py`; `c10a6e4` tách E2E màn ca; cùng commit cập nhật file này.
- Số đo 08/12/2026 (máy dev, đo lại toàn bộ): pytest 1332 đạt, 0 hỏng, 50 bỏ qua (36 cần playwright, 14 cần PostgreSQL test; 14 test PostgreSQL chạy riêng trên PostgreSQL 16 đạt 14/14), 0 xfail; ESLint web 18 / mobile 10 cảnh báo, `next build` đạt, eval offline holdout đạt cổng (11/68 câu không gọi mô hình); trạng thái 10 bước: `docs/TRANG_THAI_10_BUOC.md`. Phát hiện 08/12: `tests/conftest.py` chưa cô lập `DATA_DIR`, một số test ghi vào `data/app.db` (dòng chi phí AI giả) — đã sửa 08/12/2026: conftest đặt `DATA_DIR` tạm trước khi import app, `tests/test_test_isolation.py` khoá lại; 388 dòng `llm_usage_events` giả cũ (id 1–388) còn trong DB dev, chờ chủ dự án quyết xoá. Số đo 07/12/2026: như trên đo trên cây làm việc có cả thay đổi Medallion chưa commit của phiên khác. E2E màn ca 21/21 trước và sau khi tách (chạy riêng bằng Python có playwright). Client 34/34. Đo 06/12, chưa đo lại vì không đổi mã liên quan: ESLint web 18 cảnh báo, mobile 10; `next build` đạt; eval offline dev/holdout giống hệt trước khi sửa bộ lọc.
- Kết nối tới Postgres/Redis trong `deploy/production` không có TLS, chỉ nằm trong mạng Docker nội bộ. Bật TLS là đổi kiến trúc, chờ chủ dự án quyết (`reports/he-thong/05` §4).
- Ghi nhận, chưa sửa:
  - 12 file trong `backend/` (không tính `scripts/`) còn đọc thẳng biến môi trường thay vì qua `config.py` (đếm 07/12/2026), ví dụ `field/push.py` (`FIELD_PUSH_INLINE`), `field/integrations/security.py` (`FIELD_WEBHOOK_ALLOW_PRIVATE`), `costs/`, `pipeline/jobs/`, `main.py`. `outbound.py` đã chuyển (07/12/2026).
  - Lỗi console React "Encountered a script tag" khi chạy `next dev`; cảnh báo `MODULE_TYPELESS_PACKAGE_JSON` của `tailwind.config.ts` khi build.
  - 10 cảnh báo React Compiler ở mobile (ref đọc trong render ở `SignaturePad`, `MapPicker`; setState trong effect): cần test và thử máy thật trước khi viết lại.
- **Bước 9, triển khai** (`docs/TRIEN_KHAI_VA_BAO_TRI.md` §1): các mục 4–11 đều là việc của chủ dự án.
  - Tạo VM Oracle Always Free (ARM).
  - Trỏ tên miền DuckDNS về VM.
  - Điền `deploy/cloud/.env` trên VM.
  - Chọn nhánh deploy: gộp vào `main` hoặc đặt `DEPLOY_BRANCH`.
  - Chạy `setup-vm.sh`.
  - Sao lưu ra ngoài VM.
  - Bật Grafana Cloud và theo dõi uptime.
  - Build bản APK có thông báo đẩy.
- Sau khi deploy, bật lại các phần đang tạm tắt từ F7-b: tự deploy sau CI (`deploy.yml`), lịch `uptime.yml` (cần biến `PUBLIC_URL`) và lịch `evals-live.yml` (tốn token mỗi đêm).
- Thử M11–M15 trên điện thoại Android thật. Đến nay chưa tính năng mobile nào được thử trên máy thật.
- Đo thời gian trả lời của trợ lý AI với khoá thật (mục tiêu dưới 15 giây).
- Kiểm thử đầu-cuối phần định tuyến câu trả lời và bộ lọc an toàn với mô hình thật (hiện test chỉ dùng LLM giả lập).
- Pháp lý P1 (`docs/BAO_MAT_VA_DU_LIEU_CA_NHAN.md` §5): luật sư duyệt chính sách, điền thông tin liên hệ. Phải xong trước khi nhập dữ liệu khách thật.
- **RAG P1** (`docs/RAG-ROADMAP.md`): bộ 50–100 câu trên tài liệu thật do người phụ trách gán nhãn. Hiện 0/12 câu holdout có người duyệt. Khi có bộ này thì chạy lại hiệu chỉnh ngưỡng.
- Bảo trì còn mở (`docs/DATABASE.md` §7, `docs/TRIEN_KHAI_VA_BAO_TRI.md` §4):
  - Job dọn bảng `field_client_actions`.
  - Hạn lưu giữ cho ca đã xong.
  - Danh sách ca nhẹ hơn (phân trang, gzip).
  - Cảnh báo ca sắp trễ SLA (chờ chủ dự án cho mốc thời gian).
  - Bản vá Expo để hết cảnh báo `node-forge` / `zod`.
- Tài liệu lệch với code: đã sửa ngày 05/12/2026 (số migration trong `docs/DATABASE.md`, ngôn ngữ commit trong `docs/CONVENTIONS.md`, đường dẫn venv, số test trong `docs/PRD.md`).

## Tài liệu nên đọc
- `README.md`: tổng quan, tính năng, cách chạy, bảng tầng trả lời không cần gọi AI.
- `docs/PRD.md`: yêu cầu sản phẩm, vai trò, M1–M15 kèm tiêu chí nghiệm thu, kế hoạch giai đoạn 1.
- `docs/CONVENTIONS.md`: cấu trúc thư mục, đặt tên, kích thước file, lint, bí mật, commit theo mốc.
- `docs/DECISIONS.md`: 9 quyết định kỹ thuật (RAG, tìm kiếm lai, `client_action_id`, kho theo đội, webhook, một máy miễn phí).
- `docs/DATABASE.md`: bảng, cách ly theo đội, migration, Medallion, sao lưu và khôi phục.
- `docs/RAG-ROADMAP.md`: lỗi RAG đã sửa, giới hạn, thứ tự P0–P3, định tuyến câu trả lời và ngưỡng, kết quả bộ test đối kháng.
- `docs/STREAM_RAG_ANSWER.md`: luồng stream của trợ lý (backpressure, giữ câu nguy hiểm, thứ tự lưu) và các bất biến kèm test giữ chúng. Đọc trước khi sửa `rag/chain.py::stream_rag_answer`.
- `docs/TECHNICAL-RAG.md`: mô-đun Technical RAG bật riêng, cài trong venv riêng.
- `docs/RAG-EVALUATION-GUIDE.md` và `backend/evals/README.md`: gán nhãn, chấm điểm, chạy eval, dev/holdout.
- `docs/UPGRADE-NOTES.md`: các đợt nâng cấp bảo mật, quota, migration và thay đổi hành vi.
- `docs/TRIEN_KHAI_VA_BAO_TRI.md` và `deploy/cloud/README.md`: danh sách việc triển khai, rollback, lịch bảo trì.
- `docs/BAO_MAT_VA_DU_LIEU_CA_NHAN.md`, `docs/HIEU_NANG_VA_KHOI_PHUC.md`: kết quả bước 7 và bước 8.
- `docs/DEPENDENCY-SECURITY.md`: advisory của thư viện chưa có bản vá.
- `docs/design/M11…M15_*.md`: mẫu bản thiết kế tính năng đã được duyệt.
- `mobile/AGENTS.md`: quy tắc riêng cho Expo 57. `GRAFANA-HUONG-DAN.md`: dùng Grafana local.
