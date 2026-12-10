"""Chaos test: phá hệ thống giữa trận và kiểm tra nó tự phục hồi, không để sót tài nguyên.

    python tests/chaos_test.py                 # chạy cả 3 kịch bản
    python tests/chaos_test.py kill-game       # chỉ 1 kịch bản
    python tests/chaos_test.py --url ws://snake.local/ws -n game-platform

Kịch bản:
  kill-game   Xoá game Pod giữa trận -> 2 người chơi nhận match_aborted, Lobby không restart,
              không còn Pod trận nào sót lại.
  kill-lobby  Xoá Pod Lobby giữa trận -> Lobby cũ tự xoá Pod trận trước khi thoát,
              Deployment tạo Lobby mới và Lobby mới Ready.
  orphan      Tạo một trận "bị bỏ quên" (không ai vào, không ai gọi delete) -> Reaper
              CronJob xoá nó trong vòng ~2-3 phút.

Cần: kubeconfig trỏ vào cluster, Lobby đã deploy, pip install kubernetes websockets
"""

import argparse
import asyncio
import os
import sys
import time

from kubernetes import client, config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from load_test import run_client  # noqa: E402

config.load_kube_config()
v1 = client.CoreV1Api()
NS = "game-platform"


# ----------------------------------------------------------------- tiện ích K8s
def pods(selector):
    return v1.list_namespaced_pod(NS, label_selector=selector).items


def is_ready(p):
    return any(c.type == "Ready" and c.status == "True" for c in p.status.conditions or [])


def live(selector):
    """Pod chưa bị đánh dấu xoá."""
    return [p for p in pods(selector) if p.metadata.deletion_timestamp is None]


def wait_for(cond, timeout, every=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(every)
    return False


def lobby_pod():
    ps = [p for p in live("app=lobby") if is_ready(p)]
    return ps[0] if ps else None


def restarts(p):
    return sum(cs.restart_count for cs in p.status.container_statuses or [])


async def start_match(url):
    """Mở 2 người chơi ảo, chờ tới khi game Pod Ready và trận đã qua đếm ngược."""
    tasks = [asyncio.create_task(run_client(url, f"Chaos-{i}", 0, 10)) for i in (1, 2)]
    ok = await asyncio.to_thread(
        wait_for, lambda: any(is_ready(p) for p in live("app=game-session")), 60, 0.5)
    if not ok:
        raise RuntimeError("game Pod không Ready sau 60s")
    await asyncio.sleep(5)   # đếm ngược 3s + vài tick
    return tasks


def report(name, checks):
    passed = all(ok for _, ok in checks)
    print(f"\n[{'PASS' if passed else 'FAIL'}] {name}")
    for text, ok in checks:
        print(f"    [{'x' if ok else ' '}] {text}")
    return passed


# --------------------------------------------------------------------- kịch bản
async def kill_game(url):
    before = lobby_pod()
    tasks = await start_match(url)
    victims = [p.metadata.name for p in live("app=game-session")]
    print(f"  xoá game Pod {victims}")
    for name in victims:
        v1.delete_namespaced_pod(name, NS)
    results = await asyncio.gather(*tasks)
    cleaned = await asyncio.to_thread(wait_for, lambda: not pods("app=game-session"), 60)
    after = lobby_pod()
    return report("kill-game", [
        (f"2 người chơi nhận match_aborted ({[r['detail'] or r['status'] for r in results]})",
         all(r["detail"] == "match_aborted" for r in results)),
        ("không còn Pod trận nào sau ≤60s", cleaned),
        ("Lobby vẫn là Pod cũ và không restart",
         before is not None and after is not None
         and after.metadata.name == before.metadata.name and restarts(after) == restarts(before)),
    ])


async def kill_lobby(url):
    old = lobby_pod()
    if old is None:
        return report("kill-lobby", [("có Lobby Ready trước khi test", False)])
    tasks = await start_match(url)
    print(f"  xoá Lobby {old.metadata.name}")
    v1.delete_namespaced_pod(old.metadata.name, NS)
    cleaned = await asyncio.to_thread(wait_for, lambda: not pods("app=game-session"), 90)
    new_ready = await asyncio.to_thread(
        wait_for, lambda: (lambda p: p is not None and p.metadata.name != old.metadata.name)(
            lobby_pod()), 90)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    return report("kill-lobby", [
        ("Pod trận được xoá (≤90s), không phải chờ Reaper", cleaned),
        ("Deployment tạo Lobby mới và Lobby mới Ready (≤90s)", new_ready),
    ])


async def orphan(_url):
    os.environ["GAME_WAIT_TIMEOUT"] = "5"
    os.environ["POD_NAMESPACE"] = NS
    sys.path.insert(0, os.path.join(ROOT, "lobby"))
    import k8s_manager as km  # import muộn để nhận GAME_WAIT_TIMEOUT=5

    mid = f"orphan{int(time.time()) % 100000}"
    km.create_match(mid)
    name = f"match-{mid}"
    print(f"  tạo {name} rồi bỏ đó (Lobby không biết tới nó); chờ Reaper...")
    t0 = time.monotonic()
    failed = await asyncio.to_thread(
        wait_for, lambda: any(p.status.phase == "Failed" for p in pods(f"match-id={mid}")), 30)
    gone = await asyncio.to_thread(wait_for, lambda: not pods(f"match-id={mid}"), 240, 2)
    took = time.monotonic() - t0
    return report("orphan", [
        ("Pod chuyển Failed (exit 2) vì không ai vào", failed),
        (f"Reaper xoá Pod trong ≤240s (thực tế {took:.0f}s)", gone),
    ])


SCENARIOS = {"kill-game": kill_game, "kill-lobby": kill_lobby, "orphan": orphan}


def main():
    global NS
    for stream in (sys.stdout, sys.stderr):   # console Windows không in được tiếng Việt
        stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="Chaos test cho game platform")
    ap.add_argument("scenarios", nargs="*", help=f"một hoặc nhiều trong: {', '.join(SCENARIOS)}")
    ap.add_argument("--url", default=os.environ.get("LOBBY_URL", "ws://snake.local/ws"))
    ap.add_argument("-n", "--namespace", default="game-platform")
    args = ap.parse_args()
    NS = args.namespace
    chosen = args.scenarios or list(SCENARIOS)
    unknown = [s for s in chosen if s not in SCENARIOS]
    if unknown:
        ap.error(f"kịch bản không tồn tại: {unknown}")

    if pods("app=game-session"):
        print("Đang có Pod trận khác chạy. Chờ chúng kết thúc rồi chạy lại để kết quả rõ ràng.")
        sys.exit(2)

    results = {}
    for name in chosen:
        print(f"\n=== {name} ===")
        results[name] = asyncio.run(SCENARIOS[name](args.url))
        time.sleep(3)

    print("\n=========== TỔNG KẾT ===========")
    for name, ok in results.items():
        print(f"  {name:<12} {'PASS' if ok else 'FAIL'}")
    sys.exit(0 if all(results.values()) else 1)


if __name__ == "__main__":
    main()
