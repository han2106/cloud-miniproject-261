"""Đo cold start của một trận: gọi create_match() -> Pod Ready.

    python tests/measure_cold_start.py              # 10 lần, tuần tự
    python tests/measure_cold_start.py -n 20
    python tests/measure_cold_start.py --burst 10   # tạo 10 trận CÙNG LÚC (xem scheduler/quota)

Chạy trên máy có kubeconfig trỏ vào cluster (minikube). Dùng đúng k8s_manager mà Lobby
dùng nên con số giống thời gian người chơi phải chờ Pod. Kết quả lưu CSV vào tests/results/.
Cần: pip install kubernetes
"""

import argparse
import csv
import os
import statistics
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("GAME_WAIT_TIMEOUT", "30")   # Pod tự thoát nếu không ai vào
sys.path.insert(0, os.path.join(ROOT, "lobby"))
import k8s_manager as km  # noqa: E402


def one(tag):
    mid = f"cs{tag}{uuid.uuid4().hex[:4]}"
    t0 = time.perf_counter()
    try:
        km.create_match(mid)
        return time.perf_counter() - t0, None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"
    finally:
        try:
            km.delete_match(mid)
        except Exception:  # noqa: BLE001
            pass


def pct(values, p):
    values = sorted(values)
    return values[max(0, min(len(values) - 1, round(p / 100 * (len(values) - 1))))]


def main():
    for stream in (sys.stdout, sys.stderr):   # console Windows không in được tiếng Việt
        stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="Đo cold start của game Pod")
    ap.add_argument("-n", type=int, default=10, help="số lần đo tuần tự")
    ap.add_argument("--burst", type=int, default=0, help="tạo N trận cùng lúc thay vì tuần tự")
    ap.add_argument("--out", default=os.path.join(ROOT, "tests", "results"))
    args = ap.parse_args()

    rows = []
    if args.burst:
        print(f"Burst: tạo {args.burst} trận cùng lúc trong namespace {km.NAMESPACE}...")
        with ThreadPoolExecutor(max_workers=args.burst) as ex:
            for i, (sec, err) in enumerate(ex.map(one, range(args.burst))):
                rows.append({"run": i + 1, "seconds": sec, "error": err})
    else:
        print(f"Tuần tự: {args.n} lần trong namespace {km.NAMESPACE}...")
        for i in range(args.n):
            sec, err = one(i)
            rows.append({"run": i + 1, "seconds": sec, "error": err})
            print(f"  {i + 1:>3}/{args.n}: " + (f"{sec:.2f}s" if sec else f"LỖI {err}"))
            time.sleep(1)   # cho Pod trước kịp xoá, tránh chồng lên nhau

    ok = [r["seconds"] for r in rows if r["seconds"] is not None]
    print("\n=========== COLD START ===========")
    print(f"Thành công : {len(ok)}/{len(rows)}")
    if ok:
        print(f"mean {statistics.mean(ok):.2f}s | p50 {pct(ok, 50):.2f}s | p95 {pct(ok, 95):.2f}s"
              f" | min {min(ok):.2f}s | max {max(ok):.2f}s")
    for r in rows:
        if r["error"]:
            print(f"  run {r['run']}: {r['error']}")

    os.makedirs(args.out, exist_ok=True)
    mode = f"burst{args.burst}" if args.burst else f"seq{args.n}"
    path = os.path.join(args.out, f"cold_start_{mode}_{datetime.now():%Y%m%d_%H%M%S}.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["run", "seconds", "error"])
        w.writeheader()
        w.writerows(rows)
    print(f"CSV: {path}")


if __name__ == "__main__":
    main()
