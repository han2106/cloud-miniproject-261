# cloud-miniproject-261

## Xây dựng hệ thống ghép trận và điều phối phiên chơi Rắn Săn Mồi động trên Kubernetes
### Dynamic Multiplayer Snake Game Session Orchestration on Kubernetes

Mini project môn Cloud Computing — mỗi trận Rắn Săn Mồi giữa 2 người chơi được phục vụ bởi 1 Pod Kubernetes riêng, tự động sinh ra khi ghép trận và tự xóa khi trận kết thúc, theo đúng mô hình các nền tảng game cloud thật (Agones, PlayFab) vận hành.

**Deadline nộp:** 12/12/2026

---

## 1. Mục tiêu đề tài

- Xây dựng hệ thống ghép trận (matchmaking) thời gian thực qua WebSocket
- Hệ thống **tự động tạo và xóa tài nguyên Kubernetes** (Pod + Service) theo nhu cầu thực tế — mỗi trận đấu là 1 Pod độc lập, không giữ tài nguyên chạy không khi không có trận
- Giám sát real-time số trận đang diễn ra, số người chờ, tốc độ tạo/xóa Pod
- Chứng minh khả năng tự phục hồi khi có sự cố (chaos test: xóa Pod giữa trận)

---

## 2. Thành viên & phân công

| Vai trò | Tên | Trách nhiệm |
|---|---|---|
| Backend | Lê Cường | Game engine Rắn Săn Mồi, logic Lobby/ghép trận, giao diện web (Canvas) |
| Hạ tầng | Hiếu Anh | RBAC, tích hợp Kubernetes API, Dockerfile, Helm, Ingress, Prometheus/Grafana, reaper dọn dẹp |
| Kiểm thử & Giám sát | Minh Trí | Bot load test, chaos test, dashboard, tổng hợp báo cáo |

---

## 3. Cấu trúc thư mục

```
cloud-miniproject-261/
├── lobby/                  # Service Lobby: ghép trận, gọi K8s API, relay traffic
│   ├── templates/           # Giao diện web (Canvas game)
│   └── static/               # CSS, JS (vẽ bàn chơi, WebSocket client)
├── game-session/             # Server game Rắn Săn Mồi chạy trong từng Pod tạm thời
├── k8s/                        # File YAML tham khảo (RBAC, namespace...)
├── helm/
│   └── game-platform-chart/   # Helm chart đóng gói Lobby + RBAC + Ingress
├── docs/                       # Sơ đồ kiến trúc, ảnh kết quả
├── tests/                      # Bot load test, chaos test
├── .gitignore
└── README.md
```

---

## 4. Cài đặt & chạy thử local

### Yêu cầu
- Python 3.12+
- Docker Desktop (bật WSL2 nếu dùng Windows)
- kubectl, Minikube, Helm
- Thư viện Python: `websockets`, `redis`, `kubernetes`

### Chạy Lobby local (Giai đoạn 3 — chưa cần Kubernetes)
```bash
cd lobby
python -m venv venv
venv\Scripts\activate        # Windows
pip install -r requirements.txt
python lobby.py
```

### Deploy lên Kubernetes (từ Giai đoạn 5)
```bash
minikube start --driver=docker
docker build -t lobby:v1 ./lobby
docker build -t game-session:v1 ./game-session
minikube image load lobby:v1
minikube image load game-session:v1
kubectl apply -f k8s/
```

### Deploy bằng Helm (từ Giai đoạn 8)
```bash
helm install game-platform ./helm/game-platform-chart -n game-platform --create-namespace
```

---

## 5. Quy tắc làm việc nhóm với Git

Giữ nguyên toàn bộ quy tắc đã áp dụng từ đề tài cũ — không đổi gì.

### 5.1. Nguyên tắc cốt lõi
- `main` luôn phải chạy được, không ai được push trực tiếp lên `main`.
- Mỗi người làm việc trên **nhánh riêng**, xong mới tạo Pull Request (PR) để merge vào `main`.
- Luôn `pull` trước khi `push`, và luôn `pull` trước khi bắt đầu code mỗi ngày.

### 5.2. Quy tắc đặt tên nhánh
Format: `<vai-trò>/<mô-tả-ngắn>` — ví dụ `backend/snake-game-engine`, `infra/k8s-rbac-setup`.

### 5.3. Quy trình làm việc chuẩn

```bash
git checkout main
git pull origin main
git checkout -b backend/snake-game-engine

# ... code, commit từng phần nhỏ ...
git add .
git commit -m "feat: implement snake collision logic"

git checkout main
git pull origin main
git checkout backend/snake-game-engine
git merge main

git push origin backend/snake-game-engine
# Tạo Pull Request trên GitHub, nhờ 1 bạn review trước khi merge
```

### 5.4. Quy tắc đặt commit message

| Tiền tố | Khi nào dùng |
|---|---|
| `feat:` | Thêm tính năng mới |
| `fix:` | Sửa lỗi |
| `docs:` | Cập nhật tài liệu, README |
| `chore:` | Việc lặt vặt (cấu hình, dọn dẹp) |
| `test:` | Thêm/sửa test |

### 5.5. Những điều TUYỆT ĐỐI không làm
- ❌ Không `git push --force` lên `main`
- ❌ Không commit thư mục `venv/`, `__pycache__/` — đã có `.gitignore` chặn sẵn
- ❌ Không commit file `.env` chứa mật khẩu/API key
- ❌ Không sửa trực tiếp code người khác đang làm trên nhánh của họ mà không báo trước
- ❌ Không để code lỗi (chưa test) rồi vẫn merge vào `main`

### 5.6. Khi bị conflict
1. Mở file bị conflict, tìm đoạn có dấu `<<<<<<<`, `=======`, `>>>>>>>`
2. Bàn với người liên quan xem giữ đoạn nào, sửa lại cho đúng
3. Xóa hết các dấu phân định sau khi sửa xong
4. `git add .` rồi `git commit` để hoàn tất merge

---

## 6. Các giai đoạn làm

> Chi tiết đầy đủ từng bước nằm trong file kế hoạch chi tiết chia sẻ riêng trong nhóm. Dưới đây là tóm tắt.

### 6.1. Thiết kế giao thức & Game Engine Rắn Săn Mồi
**Người phụ trách:** Lê Cường
- Bàn chơi 20x20, vòng lặp tick ~150ms, giao thức WebSocket move/board state
- Test local bằng 2 client giả lập, chưa cần Kubernetes

### 6.2. Giao diện Web
**Người phụ trách:** Lê Cường
- 3 màn hình: chờ ghép trận, chơi game (Canvas), kết quả
- HTML + CSS + Vanilla JS

### 6.3. Lobby & Ghép trận (giả lập, chưa cần Kubernetes)
**Người phụ trách:** Lê Cường, Hiếu Anh hỗ trợ review
- Hàng chờ bằng Redis, ghép đủ 2 người thì tạo trận
- Tạm chạy Game Session bằng subprocess để test luồng trước khi đụng Kubernetes API

### 6.4. RBAC & Tích hợp Kubernetes API
**Người phụ trách:** Hiếu Anh (hạ tầng) + Lê Cường (code gọi API)
- ServiceAccount, Role, RoleBinding cho phép Lobby tạo/xóa Pod và Service
- Lobby gọi Kubernetes API thật thay cho subprocess

### 6.5. Game Session Pod chạy thật trên Kubernetes
**Người phụ trách:** Hiếu Anh, Lê Cường hỗ trợ
- Dockerize, deploy, test end-to-end qua Kubernetes thật

### 6.6. Cơ chế dọn dẹp (Reaper)
**Người phụ trách:** Hiếu Anh
- Xóa Pod khi trận kết thúc, và tiến trình quét định kỳ xóa Pod treo quá lâu

### 6.7. Ingress
**Người phụ trách:** Hiếu Anh
- Expose Lobby ra ngoài qua 1 route duy nhất

### 6.8. Helm Chart
**Người phụ trách:** Hiếu Anh
- Đóng gói Lobby + RBAC + Ingress, tham số hóa qua `values.yaml`

### 6.9. Giám sát (Prometheus + Grafana)
**Người phụ trách:** Minh Trí
- Dashboard: số Pod đang chạy, số người chờ, tốc độ tạo/xóa Pod, thời gian chờ trung bình

### 6.10. Load test & Chaos test
**Người phụ trách:** Minh Trí chủ trì, cả nhóm hỗ trợ
- Bot giả lập nhiều người chơi cùng lúc
- Xóa Pod giữa trận, xác nhận hệ thống xử lý lỗi hợp lý và dọn dẹp đúng

### 6.11. Viết báo cáo, quay video, hoàn thiện
**Người phụ trách:** Cả nhóm chia phần viết, Minh Trí tổng hợp

**Final report:**
1. Giới thiệu & vấn đề thực tế
2. Cơ sở lý thuyết: Kubernetes API & RBAC, declarative vs imperative, WebSocket, service discovery nội bộ
3. Kiến trúc hệ thống
4. Cài đặt & triển khai
5. Thử nghiệm & kết quả
6. Kết luận & hướng mở rộng

**Video demo (~5-6 phút):**
1. Giới thiệu vấn đề & kiến trúc (45s)
2. Demo 2 người chơi thật, song song xem Pod xuất hiện/biến mất (90s)
3. Demo bot load test — nhiều trận đồng thời (60s)
4. Demo chaos test (45s)
5. Demo Helm 1-lệnh (30s)
6. Tổng kết (30s)

**Deadline nộp:** 12/12/2026
