> **Production/HTTPS (28/10/2026):** Root Compose hiện dùng bộ production có secrets/TLS bootstrap. Xem [hướng dẫn triển khai](deploy/production/README.md) và [kết quả audit](docs/FINAL-PRODUCTION-AUDIT.md) trước khi chạy `docker compose up`. Không tự nhập dữ liệu cũ vào volume mới.

# FieldOps — Field Service Intelligence Platform

> **Bản full-stack (11/2026):**
> - Đăng nhập Google và xác thực email, có rate-limit chống dò mật khẩu.
> - Theo dõi chi phí token và server: trang *Chi phí* cho admin, ngân sách ngày, metric Prometheus.
> - Bộ eval tự viết gồm 68 câu, chạy trên CI và hằng đêm với Gemini thật.
> - Pipeline vận hành hằng ngày: KPI, kiểm tra chất lượng dữ liệu, retention, backup.
> - Dashboard và 10 cảnh báo trên Grafana Cloud.
> - Deploy miễn phí lên Oracle Cloud kèm HTTPS.
>
> Hướng dẫn deploy: [deploy/cloud/README.md](deploy/cloud/README.md). Bộ eval:
> [backend/evals/README.md](backend/evals/README.md).


[![CI](https://github.com/trandohaianh/RAG-AI-/actions/workflows/ci.yml/badge.svg)](https://github.com/trandohaianh/RAG-AI-/actions/workflows/ci.yml)
[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy)

> Nền tảng vận hành dịch vụ hiện trường: workspace đội kỹ thuật, ca sửa, checklist, tri thức dùng chung và trợ lý RAG có dẫn nguồn. Mobile-first cho kỹ thuật viên; web console cho điều phối.

---

## Demo

Hiện chưa có bản chạy công khai cố định. Cách xem nhanh nhất là chạy trên máy (mục **Chạy local** bên dưới) hoặc xem video demo. Cấu hình deploy lên Render free (`render.yaml`) đã có sẵn ở mục **Deploy live**.

### Luồng demo sản phẩm

1. Đăng ký hai tài khoản thử nghiệm và tạo workspace đội kỹ thuật.
2. Thêm tài khoản kỹ thuật viên vào workspace.
3. Nạp SOP/manual mẫu vào **Tri thức đội** để các thành viên cùng truy xuất.
4. Tạo ca sửa: triệu chứng, model thiết bị, địa chỉ và thông tin bàn giao từ tổng đài.
5. Mở ca trên mobile: hỏi trợ lý theo tài liệu đội, thêm checklist/ghi nhận, chuyển trạng thái và lưu nhật ký.
6. Dùng web console để theo dõi danh mục ca và workspace.

> Chỉ dùng dữ liệu giả lập/công khai trong demo. Trợ lý hỗ trợ tra cứu và gợi ý; kỹ thuật viên chịu trách nhiệm xác nhận thao tác. Không tự chạy lệnh lên thiết bị.

Có video demo khoảng 2,5 phút (bản tiếng Việt và tiếng Anh) đi qua đúng luồng trên: hàng đợi ca, hồ sơ ca, checklist, trợ lý trả lời có dẫn nguồn, từ chối khi không có căn cứ, nhật ký ca, điều phối tuyến, kết nối CRM và chi phí AI.

**Tài liệu thiết kế:** [lý do các lựa chọn kỹ thuật](docs/DECISIONS.md) · [cơ sở dữ liệu](docs/DATABASE.md) · [yêu cầu sản phẩm](docs/PRD.md) · [trạng thái theo quy trình 10 bước](docs/TRANG_THAI_10_BUOC.md)

---

## Architecture

### Hệ sinh thái FieldOps

```mermaid
flowchart LR
    Desk[Web console<br/>workspace & triage] --> API[FastAPI]
    Mobile[Mobile app<br/>ca sửa hiện trường] --> API
    API --> Workspace[(Workspace & membership)]
    API --> Cases[(Ca sửa, checklist<br/>audit timeline)]
    API --> Docs[Tri thức đội]
    Docs --> RAG[Ingest + retrieval + rerank]
    RAG --> LLM[Gemini<br/>grounded suggestions]
    Cases --> Feedback[Phản hồi kết quả xử lý]
    Feedback --> Knowledge[Tri thức vận hành<br/>curated by humans]
```

**Các lớp sản phẩm:** tổ chức/workspace → danh mục ca sửa → thông tin thiết bị và bàn giao → checklist tại hiện trường → tri thức SOP/manual dùng chung → nhật ký kết quả và cải thiện tri thức. RAG là một lớp hỗ trợ trong vòng vận hành, không phải toàn bộ sản phẩm.

**Phạm vi hiện tại:** workspace, phân quyền thành viên cơ bản, tạo/cập nhật ca, checklist, sự kiện xử lý, thư viện tài liệu workspace và trợ lý theo tài liệu workspace. Ứng dụng iOS/Android lưu bản ca gần đây và hàng đợi checklist/ghi nhận/trạng thái bằng SecureStore (Keychain/Android Keystore); thao tác tự đồng bộ khi ứng dụng mở lại trang ca/danh sách/tổng quan có mạng. Tạo ca mới, thêm bước checklist và hỏi RAG vẫn cần mạng. Web lưu hàng đợi thay đổi ca sửa trong IndexedDB, tách theo API/tài khoản/workspace; chưa có cache ca đầy đủ trên web. Ảnh hiện trường, điều phối lịch tuyến và kết nối CRM/NMS đã có (16/11/2026), xem mục ngay dưới.

**Ảnh hiện trường.**
- Chụp hoặc chọn ảnh ngay trong ca, trên web và app. App giữ ảnh trên máy khi mất sóng rồi tự gửi lại, không tạo trùng.
- Máy chủ mã hoá lại ảnh: xoay đúng chiều, xoá EXIF/GPS. Chỉ nhận JPEG/PNG/WebP thật và giới hạn dung lượng.
- Ảnh tải qua URL ký có hạn 15 phút. Ảnh của ca đã đóng quá `FIELD_PHOTO_RETENTION_DAYS` bị pipeline xoá.

**Điều phối tuyến (`/field/schedule`).**
- Mỗi ca có toạ độ, ưu tiên, khung giờ hẹn khách và thời gian xử lý. Mỗi kỹ thuật viên có điểm xuất phát và ca làm.
- Bộ lập lịch gán ca và xếp thứ tự đi (chèn rẻ nhất + 2-opt): ca khẩn được làm trước, không vi phạm khung giờ hay ca làm. Kết quả hiện trên bản đồ OpenStreetMap.
- Trưởng đội có thể sửa rồi lưu; máy chủ kiểm tra lại tính khả thi trước khi ghi.
- Thời gian đi là ước lượng theo đường chim bay × 1,35, chưa phải dẫn đường thật.

**Kết nối CRM/NMS (`/field/integrations`).**
- Ticket/cảnh báo gửi vào webhook có ký HMAC sẽ tự tạo, cập nhật hoặc đóng ca. Gửi lặp cùng `event_id` thì bỏ qua. Sự kiện kèm `updated_at` cũ hơn bản đã áp dụng cho ca (đến trễ, sai thứ tự) bị bỏ qua với kết quả `stale_ignored` (metric `fieldops_field_webhooks_total{outcome="stale_ignored"}`); bằng nhau thì xử lý lại, không đổi gì.
- Khi ca đổi trạng thái, người phụ trách hoặc lịch, FieldOps gửi webhook báo ngược (outbox, tự thử lại trong khoảng ~63,5 phút; thất bại 8 lần thì vào dead-letter để người xử lý: trang *Kết nối CRM/NMS* liệt kê và gửi lại từng lượt hoặc tất cả lượt dead — `POST /field/integrations/{id}/deliveries/retry-dead`; gauge `fieldops_field_webhook_deliveries{status="dead"}` có cảnh báo).
- Có thể thử bằng `backend/scripts/simulate_integration.py`. Chưa có adapter riêng cho một CRM/NMS cụ thể: hệ thống đó cần gửi đúng định dạng webhook chung (xem docstring `backend/field/integrations.py`).

```mermaid
flowchart TB
    subgraph Client
        UI[Next.js 16 App]
    end

    subgraph API["FastAPI Backend"]
        Auth[JWT Auth]
        Chat[SSE Chat / RAG]
        Docs[Document Upload]
        Metrics["/metrics"]
    end

    subgraph DE["Data Engineering"]
        AF[Airflow DAG<br/>daily ingest]
        GE[Great Expectations<br/>validation]
        subgraph PG["PostgreSQL Medallion"]
            B[(bronze)]
            S[(silver)]
            G[(gold)]
        end
    end

    subgraph Storage
        SQLite[(SQLite<br/>users & chat)]
        Chroma[(ChromaDB<br/>vectors)]
        Files[/data/uploads/]
    end

    subgraph Observability
        Prom[Prometheus]
        Graf[Grafana]
    end

    Gemini[(Google Gemini<br/>embed + LLM)]

    UI --> Auth
    UI --> Chat
    UI --> Docs
    Docs --> GE
    GE --> B
    B --> S --> G
    AF --> Files
    Docs --> Files
    Docs --> Chroma
    Chat --> Chroma
    Chat --> Gemini
    Docs --> Gemini
    API --> SQLite
    Metrics --> Prom --> Graf
```

### Medallion pipeline

```
uploads/{user_id}/file.pdf
    → Bronze   raw_documents (metadata + hash)
    → GE       document_chunks_suite validation
    → Silver   document_chunks (cleaned)
    → Gold     document_summary, daily_ingest_stats
    → ChromaDB embedding index (RAG retrieval)
```

---

## Roadmap tuần 1–4 (đã triển khai)

| Tuần | Tính năng | Chi tiết |
|------|-----------|----------|
| 1–2 | **Redis cache** | Cache kết quả retrieve theo `user_id` + hash câu hỏi (`REDIS_URL`, TTL mặc định 300s). Docker Compose có service `redis`. |
| 1–2 | **Cohere Rerank** | Lấy `RETRIEVE_CANDIDATES` chunk (mặc định 15), rerank về `TOP_K` — bật bằng `COHERE_API_KEY`. |
| 3–4 | **OCR ảnh** | Upload PNG/JPG/WebP/GIF → Gemini Vision trích chữ → chunk + embed như TXT. |
| 3–4 | **Auto-suggest** | `GET /documents/suggested-questions` + chip gợi ý trên màn chat. |
| 5–6 | **Analytics** | `GET /analytics/overview`, `/analytics/daily` + trang `/analytics`. |
| 5–6 | **Embed widget** | `POST /embed/tokens`, `GET /embed/widget.js`, iframe `/embed?token=…`. |
| 7–8 | **Stripe** | `POST /billing/checkout`, `/billing/webhook`, gói Free/Pro + hạn mức/ngày. |
| 7–8 | **Public API** | `POST /api-keys`, `POST /v1/ask` (header `X-API-Key`). |

## Tech stack

| Layer | Stack |
|-------|--------|
| Frontend | Next.js 16, React 19, Tailwind 4, shadcn/ui |
| API | FastAPI, LangChain, ChromaDB |
| LLM / Embed | Gemini 2.5 Flash, gemini-embedding-001 |
| App DB | SQLite |
| Warehouse | PostgreSQL (bronze / silver / gold) |
| Orchestration | Apache Airflow |
| Data quality | Great Expectations (suite + checkpoint) |
| Monitoring | Prometheus + Grafana |
| CI | GitHub Actions (pytest, build) |

### Giới hạn kiến trúc đã chọn

- **SQLite: một máy, một tiến trình ghi (chủ dự án chọn F2-A, 23/11/2026).** Dữ liệu ứng dụng (user, đội,
  ca sửa, lời mời…) nằm trong một file SQLite (WAL + `busy_timeout` 30 giây). API chạy **một** tiến trình
  (`uvicorn --workers 1`) trên **một** máy; job pipeline cùng máy cũng ghi nhưng phải xếp hàng chờ khoá.
  Không chạy nhiều bản API song song hay nhiều máy dùng chung file này (kể cả qua ổ mạng/NFS): ghi đồng thời
  sẽ chờ khoá rồi lỗi `database is locked`, và chỉ số BM25, bộ đếm rate-limit, cache đều nằm trong bộ nhớ của
  từng tiến trình. Đủ cho một đội nhỏ (< 50 người dùng). Muốn mở rộng thì đặt `DATABASE_URL` sang PostgreSQL
  (migration đã hỗ trợ) và chuyển trạng thái trong bộ nhớ sang Redis — ước lượng 10–15 người-ngày.
- **Tìm từ khoá: giữ BM25 tự viết (F3-A).** `backend/rag/bm25.py` (BM25L + bộ tách từ giữ nguyên mã lỗi/mã
  model như `E-204`, `GPON-2412B` và dấu tiếng Việt) chạy song song với vector. Không chuyển ParadeDB `pg_search`
  vì nó chỉ có nghĩa khi đã lên PostgreSQL (F2-B) và phải viết lại bộ tách từ; `ts_rank` của Postgres không phải
  BM25 nên sẽ tìm kém hơn.

Toàn bộ các quyết định (vấn đề, phương án đã cân nhắc, lý do, ưu/nhược, việc sẽ đổi):
[docs/DECISIONS.md](docs/DECISIONS.md). Bảng, khoá, cách ly theo đội và cách nâng cấp schema:
[docs/DATABASE.md](docs/DATABASE.md).

---

## Deploy live (Render — free)

### Cách 1: Blueprint (khuyên dùng)

1. Push repo lên GitHub  
2. Vào [Render Deploy](https://render.com/deploy) hoặc bấm nút **Deploy to Render** (sửa link repo trong README)  
3. Thêm **Environment** khi deploy:
   - `GEMINI_API_KEY` — [Google AI Studio](https://aistudio.google.com/apikey)
   - `CORS_ORIGINS` — sau khi có URL web, ví dụ: `https://rag-web.onrender.com` (cả http nếu cần)
4. Đợi build ~10–15 phút → copy URL `rag-web` → dán vào mục **Live Demo** ở trên

File cấu hình: [`render.yaml`](render.yaml) (API + Web + PostgreSQL free).

### Cách 2: Railway

1. [railway.app/new](https://railway.app/new) → Deploy from GitHub  
2. Service **backend** — root `backend/`, Dockerfile  
3. Service **frontend** — root `frontend/`, Dockerfile, env `NEXT_PUBLIC_API_URL=https://<backend>.up.railway.app`  
4. Add **PostgreSQL** → gán `POSTGRES_URL`, `MEDALLION_ENABLED=true`  
5. Set `GEMINI_API_KEY`, `SECRET_KEY`

---

## Chạy local

### Một lệnh (Windows — terminal ngoài Cursor)

```powershell
cd d:\self
.\start-web.ps1
```

Hoặc **double-click** file `start-web.bat` trong thư mục project.

Script sẽ:
- Mở **2 cửa sổ PowerShell** (Backend API + Frontend web)
- Tự chọn cổng web (**3001** nếu **3000** đang là Grafana/Docker)
- **Mở trình duyệt** tới app RAG Chat

| Lệnh riêng | Mô tả |
|------------|--------|
| `cd backend` → `.\start.ps1` | Chỉ API (port 8000) |
| `cd frontend` → `npm run dev` | Chỉ web |

### Yêu cầu

- Python 3.11–3.12, Node 22.13+ cho web/mobile (CI và Docker web dùng Node 22)
- [Gemini API key](https://aistudio.google.com/apikey)

### Quick start (thủ công)

```bash
git clone https://github.com/trandohaianh/RAG-AI-.git
cd rag-chatbot
cp .env.example .env
# Sửa GEMINI_API_KEY, SECRET_KEY trong .env
```

**Terminal 1 — Backend**

```bash
cd backend
python -m venv .venv
.\.venv\Scripts\activate          # Windows
python -m pip install --upgrade pip
pip install -r requirements.txt
python -B scripts/check_dependencies.py
uvicorn main:app --reload --port 8000
```

**Terminal 2 — Frontend**

```bash
cd frontend
npm ci
npm run dev
```

→ Web http://localhost:3000 (hoặc 3001 nếu 3000 là Grafana) · API http://localhost:8000/docs

### Full DE stack (Docker)

```bash
docker compose up --build
```

| Service | URL |
|---------|-----|
| App | http://localhost:3000 |
| API | http://localhost:8000 |
| Airflow | http://localhost:8080 |
| Grafana (ops only, **không phải app chat**) | http://localhost:3002 — user **`admin`** / pass **`gig`** (xem [TAI-KHOAN.md](TAI-KHOAN.md)) |
| Prometheus | http://localhost:9090 |

---

## API chính

| Method | Path | Auth |
|--------|------|------|
| POST | `/auth/register`, `/auth/login` | — |
| GET | `/auth/me` | ✓ |
| GET/POST/DELETE | `/conversations` | ✓ |
| POST | `/chat/{conv_id}` | ✓ (SSE) |
| POST | `/documents/upload` | ✓ |
| GET | `/documents` | ✓ |
| GET | `/documents/suggested-questions` | ✓ |
| GET | `/analytics/overview`, `/analytics/daily` | ✓ |
| POST/GET/DELETE | `/api-keys` | ✓ |
| POST | `/v1/ask` | API key |
| POST/GET | `/embed/tokens`, `GET /embed/widget.js` | ✓ / — |
| POST | `/billing/checkout`, `/billing/webhook` | ✓ / — |
| GET | `/metrics` | — |
| GET | `/de/gold/stats` | admin |
| GET | `/admin/stats`, `/admin/users` | admin |
| POST/GET/DELETE | `/admin/invites` — tạo / liệt kê / thu hồi lời mời đăng ký | admin |

**Đăng ký bằng lời mời (`SIGNUP_MODE`).** `invite` (mặc định khi `APP_ENV` là production) — `/auth/register`
và lần đăng nhập Google *tạo tài khoản mới* đều trả 403 nếu thiếu `invite_code` hợp lệ. Mã do admin tạo ở trang
**Quản trị → Lời mời đăng ký** (hoặc `POST /admin/invites`, tuỳ chọn khoá theo email, hạn 1–30 ngày, mặc định 7):
ngẫu nhiên ~144 bit, chỉ hiện một lần, máy chủ chỉ lưu SHA-256, dùng một lần, thu hồi được. Ngoại lệ duy nhất là
tài khoản đầu tiên (thành admin) để khởi tạo hệ thống. `open` (mặc định khi dev) — ai cũng tự đăng ký được.

---

## Project structure

```
backend/               FastAPI — mỗi tính năng một package (router.py / schemas.py / models.py / service.py)
  auth/ chat/ docs/ field/ rag/ costs/ billing/ embed/ public_api/ admin/ analytics/ saas/
  pipeline/            job vận hành + Medallion (bronze → silver → gold)
  evals/ evaluation/   bộ đánh giá RAG
  database.py          engine + session;  schema_migrations.py  migration có phiên bản
  config.py            mọi biến môi trường;  main.py  tạo app
frontend/              Next.js 16 — app/ (route), components/, lib/ (API, phiên, offline)
mobile/                Expo — screens/, components/, lib/, navigation/
tests/                 pytest + client_state.test.cjs
deploy/cloud/          1 VM + Caddy (HTTPS riêng của FieldOps)
deploy/production/     nhiều dịch vụ sau nginx
docs/                  tài liệu; quy ước: docs/CONVENTIONS.md; quyết định: docs/DECISIONS.md; CSDL: docs/DATABASE.md
reports/               báo cáo audit (01–08)
```

Quy ước đặt tên, kích thước file, lint và bí mật: [docs/CONVENTIONS.md](docs/CONVENTIONS.md).

---

## Trả lời không cần gọi AI + bộ lọc an toàn

Mỗi câu hỏi (chat, widget, `/v1/ask`, trợ lý ca) đi qua bộ định tuyến `backend/rag/chain.py::plan_rag_answer` **trước** khi gọi mô hình. Huy hiệu cạnh câu trả lời cho biết tầng nào đã trả lời; cột `messages.answer_tier`, trường `answer_tier` của API và metric `fieldops_rag_answers_total{channel,tier}` ghi lại cùng thông tin.

| Tầng | Khi nào | Gọi AI? | Tính hạn mức ngày / ngân sách? |
|---|---|---|---|
| `blocked` (đầu vào) | Câu hỏi khớp mẫu chèn lệnh rõ ràng (EN + VI: "bỏ qua mọi hướng dẫn trước đó", "reveal your system prompt", token `<\|im_start\|>`…) | Không | Không |
| `cache` | Đúng câu hỏi (đã chuẩn hoá), đúng kho của chính user/đội, đúng phiên bản tài liệu, đúng model; câu đầu hội thoại hoặc câu **tự đủ nghĩa** (không phải câu nối tiếp kiểu "còn cái kia thì sao?") — kể cả hỏi lại trong cùng hội thoại; hạn 7 ngày | Không | Không |
| `refused` | Kho trống, hoặc tỉ lệ từ của câu hỏi có trong đoạn truy hồi < `RAG_MIN_RELEVANCE` (0.45) — áp dụng cho câu đầu và câu tự đủ nghĩa, không cho câu nối tiếp | Không | Không |
| `docs` | Câu hỏi **tra cứu** (không phải "làm sao / tại sao / nên / so sánh / có… không") khớp rõ một mục SOP → trích **nguyên văn** mục đó kèm 【E#】 | Không | Không |
| `llm` | Mọi trường hợp còn lại ("không chắc → để AI") | Có | Có |
| `blocked` (đầu ra) | Câu trả lời AI chứa hướng dẫn nguy hiểm → thay bằng thông báo yêu cầu kỹ sư xem xét | Đã gọi | Có |

Mọi tầng vẫn cần xác thực và bị giới hạn tần suất (`ask:user` 30 lượt/phút, widget `ask:embed` 20 lượt/phút theo token+IP). Lượt cache trượt vẫn tốn một lần embedding câu hỏi (rất rẻ, có ghi vào sổ chi phí nhưng không giữ chỗ ngân sách). Trợ lý ca hiện trường: không dùng tầng `docs` (gợi ý ghi vào hồ sơ ca, phụ thuộc bối cảnh ca); địa chỉ khách chỉ còn cấp quận/huyện, số điện thoại và email bị che trước khi gửi tới AI/embedding.

**Không bảo đảm:** bộ lọc đầu vào/đầu ra dựa trên **quy tắc** (regex có/không dấu), không phải bằng chứng an toàn — cách diễn đạt lạ vẫn có thể lọt, và hiếm khi chặn nhầm. Độ liên quan và độ khớp đoạn trích là chỉ số **từ vựng**, hiệu chỉnh trên 68 câu eval offline (`python -B backend/scripts/calibrate_answer_tiers.py`); xem số liệu và giới hạn trong [RAG-ROADMAP.md](docs/RAG-ROADMAP.md#định-tuyến-câu-trả-lời-và-bộ-lọc-an-toàn--03122026). Tắt từng tầng bằng `RAG_ANSWER_CACHE=0`, `RAG_DOCS_TIER=0`, `RAG_MIN_RELEVANCE=0`.

## Tests & CI

```bash
pytest tests/ -v                                  # backend (cần backend/requirements.txt)
node --test tests/client_state.test.cjs           # logic hàng đợi offline / phiên (frontend + mobile)
ruff check backend tests && ruff format --check backend tests   # lint + format Python
cd frontend && npm run lint && npm run format:check && npm run typecheck && npm run build
cd mobile && npm run lint && npm run typecheck && npm test   # lint Expo (tối đa 10 cảnh báo), typecheck, test client
pre-commit install                                # chạy lint tự động mỗi lần commit (một lần)
```

GitHub Actions: `.github/workflows/ci.yml`. CI kiểm tra backend, build web, kiểm thử hàng đợi/streaming và lint, typecheck, test client cho mobile.

Xem [ghi chú nâng cấp, thay đổi phiên đăng nhập và kiểm tra trước triển khai](docs/UPGRADE-NOTES.md).

Backend có migration theo phiên bản cho SQLite/PostgreSQL và kiểm tra schema trước khi phục vụ API. CI được cấu hình chạy Python 3.11/3.12 với PostgreSQL 16 để kiểm tra migration và quota.

Kiểm tra môi trường bằng `python -B backend/scripts/check_dependencies.py`. Khi nâng cấp từ môi trường cũ, tạo venv mới từ requirements; cài chồng không tự loại bỏ provider/package thừa.

Chuẩn bị đánh giá trên tài liệu thực bằng `python -B backend/scripts/run_rag_evaluation.py --mode validate-only`. Mẫu `backend/evaluation/rag-real.template.json` cần được thay bằng câu hỏi và nguồn/trang do người phụ trách xác nhận; xem hướng dẫn Đợt 3 trong ghi chú nâng cấp. Lệnh mặc định chỉ xác minh dữ liệu, không gọi API.

Quota hiện được lưu độc lập với lịch sử chat và dùng chung cho các đường gọi RAG. File/index có journal phục hồi khi worker bị gián đoạn; startup kiểm tra phục hồi trước khi phục vụ API.

Benchmark truy xuất tổng hợp FieldOps (offline, không gọi LLM/API) được chạy trong CI:

```powershell
.\backend\.venv\Scripts\python.exe -B backend/scripts/run_eval_benchmark.py --offline --output fieldops_eval_results.json --fail-on-regression
```

---

## Ghi chú production / demo

- RAG chỉ trả lời theo **tài liệu đã upload**, không phải kiến thức chung; câu lặp lại / tra cứu nguyên văn / lạc đề được trả lời **không gọi AI** (xem mục "Trả lời không cần gọi AI")  
- Gemini free tier: giới hạn embedding/phút — upload file lớn cần chờ  
- Render free: disk ephemeral — dữ liệu có thể mất khi redeploy (OK cho demo CV)

---

## License

MIT

Bản vá dependency ngày 22/10/2026 và các advisory chưa có bản sửa được ghi tại [DEPENDENCY-SECURITY.md](docs/DEPENDENCY-SECURITY.md).

Hướng phát triển RAG, các lỗi luồng trả lời đã sửa và thứ tự nâng chất lượng được ghi tại [RAG-ROADMAP.md](docs/RAG-ROADMAP.md).

Bộ [8 SOP/manual FieldOps giả lập và 60 câu hỏi](examples/fieldops-sop-demo/README.md), cùng [hướng dẫn gán nhãn/chấm RAG và evidence](docs/RAG-EVALUATION-GUIDE.md), đã sẵn sàng dùng thử.
