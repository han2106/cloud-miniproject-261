# cloud-miniproject-261

## Xây dựng hệ thống đặt vé phân tán chống quá tải và chống xung đột dữ liệu trên Kubernetes
### Building a Distributed Ticket Booking System Resilient to Traffic Overload and Data Race Conditions on Kubernetes

Mini project môn Cloud Computing — Demo chống sập hệ thống & chống oversell vé khi có traffic tăng đột biến, sử dụng Kubernetes autoscaling, Prometheus/Grafana, và Redis (StatefulSet).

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
| Backend | Lê Cường | App booking, xử lý Redis chống oversell |
| Hạ tầng | Hiếu Anh | Docker, Kubernetes, HPA, Ingress |
| Kiểm thử & Giám sát | Minh Trí | Load test, Prometheus/Grafana, tổng hợp báo cáo |

---

## 3. Cấu trúc thư mục

```
cloud-miniproject-261/
├── app/              # Source code Flask app (app.py, requirements.txt, Dockerfile)
├── k8s/              # File cấu hình Kubernetes (deployment, service, hpa, ingress)
├── docs/             # Sơ đồ kiến trúc, ảnh chụp kết quả, ghi chú kỹ thuật
├── tests/            # Script load test (k6) và script test race condition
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

### 6.1. Xây dựng ứng dụng nền
**Người phụ trách chính:** Lê Cường, Hiếu Anh hỗ trợ review

**Mục tiêu:** Có 1 app bán vé đơn giản, đủ để demo cả 2 vấn đề (quá tải + oversell).

- Thiết kế API tối thiểu
- Cài đặt phiên bản đầu tiên (chưa cần Redis vội)
- Test local

**Deliverable:** App chạy local được, có Dockerfile nháp, đẩy code lên GitHub.

### 6.2. Container hóa & Deploy Kubernetes
**Người phụ trách chính:** Hiếu Anh

- Viết Dockerfile
- Tạo namespace riêng (đúng lý thuyết Namespace — logical isolation)
- Viết file YAML Kubernetes
- Deploy & kiểm tra

**Deliverable:** App chạy được trên Kubernetes local, ít nhất 1 pod đang `Running`, gọi API thành công từ ngoài cluster.

### 6.3. Cấu hình Autoscaling + Load test
**Người phụ trách chính:** Hiếu Anh (HPA), Minh Trí (load test script)

- Cài Metrics Server (bắt buộc để HPA hoạt động)
- Tạo HPA
- Viết script load test bằng k6
- So sánh có/không HPA

**Deliverable:** Có bộ số liệu so sánh before/after HPA, script k6 lưu trong repo.

### 6.4. Setup Monitoring
**Người phụ trách chính:** Minh Trí

- Cài Prometheus + Grafana bằng Helm
- Cấu hình dashboard
- Test trực quan

**Deliverable:** Dashboard Grafana chạy được, có ảnh/video chụp lúc pod tự scale.

### 6.5. Giải quyết Oversell / Race condition
**Người phụ trách chính:** Lê Cường

- **Chứng minh vấn đề:** viết script gửi 50-100 request đồng thời cùng mua "vé cuối cùng" (dùng k6 hoặc script Python với `asyncio`/`threading`), chạy với bản app cũ → ghi lại số vé bị bán vượt tồn kho (ví dụ: chỉ còn 10 vé nhưng bán được 15)
- **Thêm Redis để sửa lỗi:**
  - Deploy Redis dưới dạng StatefulSet + PersistentVolumeClaim (không dùng Deployment thường)
  - Sửa code `/book`: dùng lệnh atomic của Redis (ví dụ `DECRBY`, kiểm tra kết quả không âm) thay vì đọc-kiểm tra-ghi tách rời
  - Có thể tìm hiểu thêm `Redis SETNX` hoặc Lua script để đảm bảo atomic hoàn toàn
- **Test lại:** chứng minh không còn oversell

**Deliverable:** Có số liệu so sánh trước/sau khi thêm Redis atomic lock.

### 6.6. Thử nghiệm tổng hợp & thu thập số liệu
**Người phụ trách chính:** Minh Trí tổng hợp, Hiếu Anh & Lê Cường hỗ trợ chạy lại test

- Chạy lại toàn bộ kịch bản test (traffic spike có/không HPA, oversell có/không Redis)
- Xuất biểu đồ từ Grafana hoặc vẽ lại bằng Excel/Python (matplotlib) cho báo cáo
- Chụp ảnh màn hình dashboard ở các thời điểm quan trọng (trước spike, đang scale, sau khi ổn định)
- Note lại các thông số cấu hình đã dùng (CPU target %, min/max pod...) để giải thích trong báo cáo

**Deliverable:** Bộ số liệu, biểu đồ, ảnh chụp hoàn chỉnh.

### 6.7. Viết báo cáo, quay video, hoàn thiện
**Người phụ trách chính:** Cả nhóm chia phần viết, Trí tổng hợp

**Final report:**
1. Giới thiệu & vấn đề thực tế
2. Cơ sở lý thuyết: Container isolation, Stateless vs Stateful, Kubernetes declarative model & control loop, Health Probes
3. Kiến trúc hệ thống
4. Cài đặt & triển khai
5. Thử nghiệm & kết quả
6. Kết luận & hướng mở rộng

**Video demo:**
1. Giới thiệu nhanh vấn đề (30s)
2. Demo traffic spike KHÔNG có HPA → app lỗi (45s)
3. Demo traffic spike CÓ HPA → dashboard Grafana show pod tăng, ổn định (60s)
4. Demo oversell trước/sau khi sửa bằng Redis (60s)
5. Tổng kết (30s)

**Deadline nộp:** 12/12/2026
