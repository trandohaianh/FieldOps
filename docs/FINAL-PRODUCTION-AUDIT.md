# Final Production Audit — 28/10/2026

Đã sửa các đường vận hành và tạo bộ đóng gói tại `deploy/production/`. Root Compose
hiện trỏ về cấu hình production; mặc định chỉ gateway publish 80/443. Audit không
triển khai project production, không cài CA vào OS/browser, không cấp ACME public,
không gọi paid AI API và không nhập dữ liệu cũ vào volumes mới.

## Phạm vi có bằng chứng

| Thành phần | Source đã xác định |
|---|---|
| RAG | `backend/`, `frontend/` hiện tại |
| Hạ tầng | `deploy/production/`: gateway Nginx, PostgreSQL, Redis cache, Certbot |

## Phát hiện và bản sửa

| Rủi ro đã xác định | Sửa/kiểm chứng |
|---|---|
| Compose mở trực tiếp API, Redis, PostgreSQL và các UI admin/demo; có mật khẩu mẫu | Root production Compose thay topology cũ; chỉ 80/443; secrets ngẫu nhiên bằng file, data không nối mạng gateway |
| Redis cache RAG tạo client lỗi rồi bỏ tham chiếu; race tạo client; không shutdown | Pool hữu hạn, owner rõ, lock khởi tạo, close cả client/pool khi ping lỗi và ở lifespan finally; cooldown kết nối thất bại |
| Log có thể lộ dữ liệu nhạy cảm | Gateway không log query string, auth headers, key hay body |
| SSE bị proxy/compression giữ buffer | Tắt buffering/cache/gzip riêng SSE; gzip vẫn hoạt động response thường; test nhận hai frame cách nhau ~1,2s |
| TLS/hostname/proxy headers không có trust boundary | Nginx 1.30.6, TLS1.2/1.3, reject Host/SNI lạ, ghi đè forwarded headers, Uvicorn chỉ tin IP proxy; certificate/key mount read-only |
| Gateway có thể nhìn thấy private CA/account keys khi mount cả thư mục | Chỉ mount leaf pair local; ACME account nằm riêng Certbot; export hook xác minh key/cert match rồi cấp pair riêng cho gateway |
| IP tự cấp có thể chiếm IP proxy tĩnh | `ip_range` tách khỏi IP .2 của gateway; healthcheck local phát hiện Nginx restart thay vì báo stack sẵn sàng giả |
| Drop capabilities làm Nginx không tạo temp path/chuyển owner/signal worker | Giữ đúng quyền root-master cần trong container; filesystem read-only + tmpfs/volumes giới hạn; forced rotation/HUP test qua |
| Config logrotate từ Windows có CRLF và mode executable | LF và 0644; volume logs có retention config và host-side rotation script; forced rotation/reopen qua |

Không tuyên bố finally có thể chạy khi SIGKILL/OOM/mất điện.

## Kết quả kiểm tra

- Build thật ba image: gateway, RAG backend và Next frontend.
- Full backend RAG: **415 passed, 10 skipped**, một warning JWT dự kiến từ ca sai thuật toán.
  Mười ca skip là PostgreSQL opt-in của lần chạy host, không được tính là đã pass.
- Hardening/startup suite cuối đều qua (có overlap với full suite RAG; không cộng dồn).
- Docker acceptance: **12 kiểm tra gateway/RAG đều qua** bằng project UUID riêng, actual
  Linux containers. Bao gồm actual app/web health, trusted local TLS, HTTP308, Host/SNI
  rejection, metrics không public, forwarded-header overwrite, gzip, SSE, DNS recreate và
  forced log rotation/HUP/worker signals.
- SSE fixture tổng hợp: frame đầu ngay, frame sau khoảng 1,2s. Đây là kiểm tra proxy,
  không phải benchmark LLM/token generation hoặc độ chính xác RAG.
- Compose config, image build và kiểm tra syntax đều qua. `verification.json` chứa
  report máy đọc được; `images.lock.json` lưu image IDs/digests đã thử.
- Tất cả project/container/volume test đã được dọn theo ownership. `data/app.db`
  giữ 208896 bytes và mốc sửa 11/10/2026 23:56:40 local; không migrate dữ liệu thật.

Số test ở đây là bằng chứng chạy trong đợt này. Không cộng kết quả các lần chạy trùng.
Đổi topology Compose thì chạy lại `smoke_production.py` trước khi dùng các số liệu trên.

## Giới hạn còn lại

1. Chưa có domain public. Local CA/leaf đã tạo, nhưng operator phải chủ động trust CA
   để Chrome/Edge hết cảnh báo. Let's Encrypt/renewal được chuẩn bị, chưa cấp cert thật.
2. Đây là single-host: PostgreSQL và Redis một node. Chưa kiểm tra cluster HA, failover,
   network blackhole hoặc SLA HTTP ở tải đỉnh.
3. Các dịch vụ chạy lâu có cgroup memory limit; chưa chứng nhận peak RAM hoặc thử OOM trên tải thật.
4. Chroma vẫn 1.5.9, đã xác minh PyPI còn phát hành version này. Advisory từ kiểm toán
   dependency trước chưa được coi là đã vá; chỉ dùng PersistentClient nội bộ, không
   expose Chroma HTTP/config tùy ý. Đợt này không phải kết quả dependency/OS scan sạch.
5. Chưa chạy provider/LLM/OCR thật. Cần cấu hình key/model và kiểm chứng bằng tài liệu
   đã review. Technical RAG parent-child của đợt trước vẫn opt-in, không tự reindex hoặc
   đổi endpoint. Không chứng nhận số liệu kỹ thuật đúng 100% hay thao tác phần cứng an toàn.
6. Backups/restore drills, reviewer governance, log tập trung, retention dữ liệu, capacity,
   migration dữ liệu cũ và pentest bên ngoài vẫn phải theo môi trường vận hành thực.

Hướng dẫn đầy đủ: [deploy/production/README.md](../deploy/production/README.md).
Nguồn primary đã đối chiếu: [Nginx security](https://nginx.org/en/security_advisories.html),
[Redis async ownership](https://redis.readthedocs.io/en/latest/examples/asyncio_examples.html),
[Docker networks](https://docs.docker.com/reference/compose-file/networks/),
[Certbot](https://eff-certbot.readthedocs.io/en/stable/using.html).
