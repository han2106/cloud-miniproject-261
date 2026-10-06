# Dynamic Multiplayer Snake Game Session Orchestration on Kubernetes

> **Mini Project — Môn Cloud Computing (CO3029)**  
> **Mục tiêu:** Hệ thống ghép trận 1v1 tự động điều phối vòng đời tài nguyên Kubernetes (Pod + Service) theo nhu cầu thực tế (mô hình tương tự Google Agones, PlayFab).  
> **Deadline:** 12/12/2026

---

## 1. Tư tưởng thiết kế

```text
[ Người chơi 1 ] ──WebSocket──┐
                              ▼
[ Người chơi 2 ] ──WebSocket──► [ Lobby Service (Cố định) ]
                                      │
                                (K8s Python API)
                                      ▼
                        ┌───────────────────────────┐
                        │ Game Session Pod (Động)   │
                        │ - Tự sinh khi ghép trận   │
                        │ - Tự xóa khi hết trận     │
                        └───────────────────────────┘
```

- **Lobby Service:** Điểm vào duy nhất (Ingress / ClusterIP), quản lý hàng chờ và gọi Kubernetes API để tạo/xóa tài nguyên.
- **Game Session Pod:** Mỗi trận đấu giữa 2 người chơi là 1 Pod riêng biệt chạy game engine Rắn Săn Mồi 20x20. Pod tự hủy khi có người thắng/thua hoặc ngắt kết nối.

---

## 2. Thành viên & Phân công

| Thành viên | Vai trò | Trách nhiệm chính |
|---|---|---|
| **Lê Cường** | Backend & Game Engine | Game logic Rắn Săn Mồi, WebSocket handler, Giao diện Web (Canvas), matchmaking Lobby |
| **Hiếu Anh** | DevOps & Hạ tầng K8s | RBAC (ServiceAccount, Role), gọi K8s API tạo/xóa Pod, Dockerfile, Helm Chart, Ingress, Reaper dọn dẹp |
| **Minh Trí** | QA, Chaos Test & Giám sát | Bot load test, chaos test (kill Pod giữa trận), Prometheus & Grafana dashboard, tổng hợp báo cáo |

---

## 3. Cấu trúc thư mục

```text
cloud-miniproject-261/
├── game-session/            # Server game Rắn Săn Mồi chạy trong từng Pod tạm thời
├── lobby/                   # Lobby service: ghép trận, gọi K8s API, relay traffic
│   ├── templates/           # Giao diện web (Canvas game)
│   └── static/              # CSS, JS (Canvas engine, WebSocket client)
├── helm/
│   └── game-platform-chart/ # Helm chart đóng gói toàn bộ hệ thống
├── k8s/                     # File YAML tham khảo (RBAC, namespace, CRD nếu có)
├── docs/                    # Sơ đồ kiến trúc, tài liệu, báo cáo
├── tests/                   # Bot load test, chaos test script
├── .gitignore
└── README.md
```

---

## 4. Hướng dẫn chạy thử nghiệm

### Chạy Local (Giai đoạn 1 — Game Engine & Bot)
```bash
# Terminal 1: Chạy game server WebSocket
cd game-session
python game_server.py

# Terminal 2 & 3: Chạy bot giả lập người chơi
python test_bot_client.py "Bot-1"
python test_bot_client.py "Bot-2"
```

### Triển khai lên Kubernetes (Giai đoạn 5+)
```bash
minikube start --driver=docker
eval $(minikube docker-env)

docker build -t lobby:v1 ./lobby
docker build -t game-session:v1 ./game-session

kubectl apply -f k8s/
```

### Triển khai bằng Helm (Giai đoạn 8)
```bash
helm install game-platform ./helm/game-platform-chart -n game-platform --create-namespace
```

---

## 5. Quy tắc Git nhóm

- **Quy tắc nhánh:** Nhánh `main` luôn ổn định. Làm việc trên nhánh riêng `<vai-trò>/<tên-tính-năng>` (ví dụ: `backend/snake-game-engine`).
- **Quy trình:** Tạo PR $\rightarrow$ Ít nhất 1 thành viên review $\rightarrow$ Merge vào `main`.
- **Commit format:** `feat:`, `fix:`, `docs:`, `chore:`, `test:`.
