# cloud-miniproject-261

## Xây dựng hệ thống đặt vé phân tán chống quá tải và chống xung đột dữ liệu trên Kubernetes
### Building a Distributed Ticket Booking System Resilient to Traffic Overload and Data Race Conditions on Kubernetes

Mini project môn Cloud Computing — hệ thống đặt vé chống sập khi traffic tăng đột biến và chống oversell, dùng kiến trúc bất đồng bộ (NGINX Ingress, RabbitMQ + Worker Pods, Redis Sentinel, Helm Chart, KEDA autoscaling).

**Deadline nộp:** 12/12/2026

---

## 1. Mục tiêu đề tài

Xây dựng một hệ thống đặt vé đơn giản, sau đó chứng minh và giải quyết 2 vấn đề thực tế:

- **Traffic spike gây sập hệ thống** → giải quyết bằng Kubernetes Horizontal Pod Autoscaler (HPA)
- **Race condition gây bán vượt tồn kho (oversell)** → giải quyết bằng Redis atomic operations

---

## 2. Thành viên & phân công

| Vai trò | Tên | Trách nhiệm |
|---|---|---|
| Backend | Lê Cường | Booking API, giao diện web, Worker service (xử lý atomic, idempotency), schema Postgres |
| Hạ tầng | Hiếu Anh | Ingress, RabbitMQ, Redis Sentinel, Postgres StatefulSet, Helm chart, KEDA |
| Kiểm thử & Giám sát | Minh Trí | Load test (luồng async), chaos test, Prometheus/Grafana nâng cao, tổng hợp báo cáo |

---

## 3. Cấu trúc thư mục

```
cloud-miniproject-261/
├── app/              # Booking API (Flask) - producer, ghi vào RabbitMQ
│   ├── templates/    # Giao diện web (index.html)
│   └── static/       # CSS, JS cho giao diện web
├── worker/           # Worker service - consumer, xử lý atomic + ghi Postgres
├── k8s/              # File YAML thô (debug/tham khảo, không dùng để deploy chính thức)
├── helm/
│   └── flash-sale-chart/   # Helm chart đóng gói toàn bộ hệ thống
├── docs/             # Sơ đồ kiến trúc, ảnh chụp kết quả, ghi chú kỹ thuật
├── tests/            # Script load test (k6), chaos test, test race condition
├── .gitignore
└── README.md
```

---

## 4. Cài đặt & chạy thử local

### Yêu cầu
- Python 3.12+
- Docker Desktop (bật WSL2 nếu dùng Windows)
- kubectl, Minikube
- k6

### Chạy app local
```bash
cd app
python -m venv venv
venv\Scripts\activate        # Windows
pip install -r requirements.txt
python app.py
```
App chạy tại `http://localhost:5000`

### Build & chạy bằng Docker
```bash
cd app
docker build -t flash-sale-app:v1 .
docker run -p 5000:5000 flash-sale-app:v1
```

### Deploy lên Kubernetes (Minikube)
```bash
minikube start --driver=docker
docker build -t flash-sale-app:v1 .
minikube image load flash-sale-app:v1
kubectl apply -f k8s/
kubectl get pods
```

---

## 5. Quy tắc làm việc nhóm với Git

Đọc kỹ phần này trước khi commit/push — mục đích là để 3 người làm song song mà không ghi đè, xóa nhầm code của nhau.

### 5.1. Nguyên tắc cốt lõi

- `main` luôn phải chạy được, không ai được push trực tiếp lên `main`.
- Mỗi người làm việc trên **nhánh riêng** của mình, xong mới tạo Pull Request (PR) để merge vào `main`.
- Luôn `pull` trước khi `push`, và luôn `pull` trước khi bắt đầu code mỗi ngày.

### 5.2. Quy tắc đặt tên nhánh

Format: `<vai-trò>/<mô-tả-ngắn>`

Ví dụ:
- `backend/add-book-api`
- `infra/setup-hpa`
- `testing/loadtest-script`

### 5.3. Quy trình làm việc chuẩn (làm theo đúng thứ tự này)

```bash
# 1. Trước khi bắt đầu việc mới, luôn cập nhật main mới nhất
git checkout main
git pull origin main

# 2. Tạo nhánh mới cho việc đang làm
git checkout -b backend/add-book-api

# 3. Code, sau đó commit theo từng phần nhỏ, đừng gộp quá nhiều thay đổi vào 1 commit
git add .
git commit -m "feat: add /book endpoint for ticket booking"

# 4. Trước khi push, pull lại main để tránh conflict lớn (nếu làm lâu)
git checkout main
git pull origin main
git checkout backend/add-book-api
git merge main

# 5. Push nhánh của mình lên GitHub
git push origin backend/add-book-api

# 6. Vào GitHub, tạo Pull Request từ nhánh này vào main,
#    nhờ 1 bạn khác review trước khi bấm Merge
```

### 5.4. Quy tắc đặt commit message

Dùng tiền tố rõ ràng để dễ theo dõi lịch sử:

| Tiền tố | Khi nào dùng |
|---|---|
| `feat:` | Thêm tính năng mới |
| `fix:` | Sửa lỗi |
| `docs:` | Cập nhật tài liệu, README |
| `chore:` | Việc lặt vặt (cấu hình, dọn dẹp) |
| `test:` | Thêm/sửa test |

Ví dụ: `feat: add HPA config for autoscaling`

### 5.5. Những điều TUYỆT ĐỐI không làm

- ❌ Không `git push --force` lên `main` (có thể xóa mất công của người khác)
- ❌ Không commit thư mục `venv/`, `node_modules/`, `__pycache__/` — đã có `.gitignore` chặn sẵn, đừng cố `git add -f` để thêm vào
- ❌ Không commit file `.env` chứa mật khẩu/API key
- ❌ Không sửa trực tiếp code người khác đang làm trên nhánh của họ mà không báo trước
- ❌ Không để code lỗi (chưa test) rồi vẫn merge vào `main`

### 5.6. Khi bị conflict (xung đột code)

Nếu `git merge main` báo conflict:
1. Mở file bị conflict, tìm đoạn có dấu `<<<<<<<`, `=======`, `>>>>>>>`
2. Bàn với người liên quan xem giữ đoạn nào, sửa lại cho đúng
3. Xóa hết các dấu `<<<<<<<`, `=======`, `>>>>>>>` sau khi sửa xong
4. `git add .` rồi `git commit` để hoàn tất merge

Nếu không chắc cách xử lý, **đừng tự ý xóa code người khác** — chụp lại màn hình conflict và hỏi trong nhóm chat trước.

---

## 6. Các giai đoạn làm

> Chi tiết đầy đủ từng bước, YAML mẫu, và bảng rủi ro nằm trong file kế hoạch chi tiết (chia sẻ riêng trong nhóm). Dưới đây là tóm tắt các giai đoạn.

### 6.1. Booking API nền tảng (Producer)
**Người phụ trách:** Lê Cường
- `POST /book` ghi request vào queue, trả về `request_id` ngay lập tức
- `GET /book/status/<request_id>` để client poll kết quả
- `GET /tickets`, `GET /health/live`, `GET /health/ready`

### 6.2. Giao diện Web (UI) đặt vé
**Người phụ trách:** Lê Cường, Minh Trí hỗ trợ
- Trang chủ hiện số vé còn lại (tự làm mới), form đặt vé, trạng thái xử lý real-time, danh sách vừa đặt vé
- HTML + CSS + Vanilla JS, phục vụ trực tiếp từ Flask (`templates/`, `static/`)

### 6.3. Hạ tầng Kubernetes nền tảng
**Người phụ trách:** Hiếu Anh
- Namespace riêng `flash-sale`, Deployment + Service cho Booking API, health probes

### 6.4. NGINX Ingress Controller + Rate Limiting
**Người phụ trách:** Hiếu Anh
- Bật Ingress (`minikube addons enable ingress`), định tuyến vào Booking API
- Annotation giới hạn tốc độ (`limit-rps`) — chặn traffic vượt ngưỡng ngay tại cổng vào

### 6.5. RabbitMQ + Worker Pod (kiến trúc bất đồng bộ)
**Người phụ trách:** Lê Cường (code Worker) + Hiếu Anh (triển khai RabbitMQ)
- Booking API chỉ ghi nhận vào queue; Worker Pod đọc queue, xử lý atomic trong Redis, ghi Postgres
- Bắt buộc xử lý idempotency (`request_id`) để tránh xử lý trùng khi RabbitMQ redeliver message

### 6.6. Redis Sentinel (StatefulSet + PVC + Headless Service)
**Người phụ trách:** Hiếu Anh
- Redis chế độ Sentinel (1 master + 2 replica) qua Helm chart `bitnami/redis`
- Test tính bền vững (restart không mất dữ liệu) và failover (xóa master, hệ thống tự phục hồi)

### 6.7. PostgreSQL StatefulSet
**Người phụ trách:** Hiếu Anh (hạ tầng) + Lê Cường (schema, code)
- Bảng `orders` lưu lịch sử đặt vé bền vững, tách biệt khỏi Redis

### 6.8. Đóng gói Helm Chart
**Người phụ trách:** Hiếu Anh (chủ trì), cả nhóm hỗ trợ khai báo giá trị phần mình
- Tham số hóa `values.yaml`, deploy toàn bộ hệ thống chỉ bằng 1 lệnh `helm install`

### 6.9. Autoscaling nâng cao: HPA + KEDA
**Người phụ trách:** Hiếu Anh (cấu hình), Minh Trí (verify)
- Booking API scale theo HPA (CPU/request rate); Worker Pod scale theo KEDA (độ dài RabbitMQ queue)

### 6.10. Giám sát nâng cao
**Người phụ trách:** Minh Trí
- Dashboard Grafana: CPU/pod count, độ dài queue, latency p50/p95/p99

### 6.11. Thử nghiệm tổng hợp & thu thập số liệu
**Người phụ trách:** Minh Trí chủ trì, cả nhóm hỗ trợ
- Load test toàn luồng, test rate limiting, test race condition, **chaos test** (xóa pod ngẫu nhiên giữa lúc chạy)

### 6.12. Viết báo cáo, quay video, hoàn thiện
**Người phụ trách:** Cả nhóm chia phần viết, Minh Trí tổng hợp

**Final report:**
1. Giới thiệu & vấn đề thực tế
2. Cơ sở lý thuyết: container isolation, stateless vs stateful, declarative model & control loop, health probes, message queue & idempotency
3. Kiến trúc hệ thống
4. Cài đặt & triển khai
5. Thử nghiệm & kết quả (rate limiting, async queue, Redis Sentinel failover, Helm, KEDA)
6. Kết luận & hướng mở rộng

**Video demo (~6-7 phút):**
1. Giới thiệu vấn đề (30s)
2. Demo Ingress chặn traffic vượt ngưỡng (45s)
3. Demo luồng bất đồng bộ: gửi → queue → Worker xử lý → poll kết quả (60s)
4. Demo Redis Sentinel failover (45s)
5. Demo KEDA scale Worker theo queue length (45s)
6. Demo Helm — dựng cả hệ thống bằng 1 lệnh (30s)
7. Tổng kết (30s)

**Deadline nộp:** 12/12/2026