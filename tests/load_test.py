"""Load test: nhiều cặp bot cùng vào Lobby, đo thời gian chờ vào trận và lỗi.

    python tests/load_test.py --pairs 10                     # 20 bot, 10 trận cùng lúc
    python tests/load_test.py --pairs 30 --ramp 10           # rải 60 bot trong 10 giây
    python tests/load_test.py --pairs 20 --play-seconds 20   # mỗi bot chơi 20s rồi thoát

Mỗi bot đi đúng đường của người chơi thật: ws://snake.local/ws -> hàng chờ -> Pod mới
-> chơi tới game_over. Kết quả in ra màn hình và lưu CSV vào tests/results/.

Cần: pip install websockets  (đã có trong game-session/requirements.txt)
"""

import argparse
import asyncio
import csv
import json
import os
import statistics
import sys
import time
from collections import Counter
from datetime import datetime

import websockets
from websockets.exceptions import ConnectionClosed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "game-session"))
from test_bot_client import choose_move  # noqa: E402  (AI của bot, dùng lại)


async def run_client(url, name, play_seconds, connect_timeout):
    """Một người chơi ảo. Trả về dict kết quả (không bao giờ ném lỗi)."""
    r = {"name": name, "status": "error", "detail": "", "time_to_start": None,
         "ticks": None, "reason": None}
    t0 = time.monotonic()
    try:
        ws = await asyncio.wait_for(websockets.connect(url, max_size=2 ** 20), connect_timeout)
    except Exception as e:  # noqa: BLE001
        r["detail"] = f"connect: {type(e).__name__}"
        return r
    me = None
    started_at = None
    try:
        await ws.send(json.dumps({"type": "join", "name": name}))
        async for raw in ws:
            msg = json.loads(raw)
            kind = msg.get("type")
            if kind == "start":
                me = msg["you"]
                started_at = time.monotonic()
                r["time_to_start"] = started_at - t0
            elif kind == "state" and me is not None and not msg["over"]:
                if play_seconds and time.monotonic() - started_at >= play_seconds:
                    r["status"], r["detail"] = "left", f"left after {play_seconds}s"
                    return r
                move = choose_move(msg, me)
                if move != msg["directions"][me]:
                    try:
                        await ws.send(json.dumps({"type": "input", "dir": move}))
                    except ConnectionClosed:
                        pass
            elif kind == "game_over":
                r["status"] = "finished"
                r["ticks"], r["reason"] = msg.get("ticks"), msg.get("reason")
                return r
            elif kind == "error":
                r["detail"] = msg.get("code", "error")
                return r
        r["detail"] = "closed before game_over"
    except ConnectionClosed:
        r["detail"] = "connection closed"
    except Exception as e:  # noqa: BLE001
        r["detail"] = f"{type(e).__name__}: {e}"
    finally:
        await ws.close()
    return r


def pct(values, p):
    if not values:
        return float("nan")
    values = sorted(values)
    k = max(0, min(len(values) - 1, round(p / 100 * (len(values) - 1))))
    return values[k]


async def main_async(args):
    n_clients = args.pairs * 2
    delay = args.ramp / n_clients if args.ramp > 0 else 0

    async def delayed(i):
        await asyncio.sleep(i * delay)
        return await run_client(args.url, f"Load-{i + 1:03d}", args.play_seconds,
                                args.connect_timeout)

    print(f"Load test: {n_clients} bot ({args.pairs} cặp) -> {args.url}, ramp {args.ramp}s")
    t0 = time.monotonic()
    results = await asyncio.gather(*(delayed(i) for i in range(n_clients)))
    wall = time.monotonic() - t0
    return results, wall


def main():
    for stream in (sys.stdout, sys.stderr):   # console Windows không in được tiếng Việt
        stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="Load test cho Lobby")
    ap.add_argument("--url", default=os.environ.get("LOBBY_URL", "ws://snake.local/ws"))
    ap.add_argument("--pairs", type=int, default=10, help="số trận muốn tạo cùng lúc")
    ap.add_argument("--ramp", type=float, default=0, help="rải các bot trong N giây")
    ap.add_argument("--play-seconds", type=float, default=0,
                    help="bot thoát sau N giây chơi (0 = chơi tới hết trận)")
    ap.add_argument("--connect-timeout", type=float, default=10)
    ap.add_argument("--out", default=os.path.join(ROOT, "tests", "results"))
    args = ap.parse_args()

    results, wall = asyncio.run(main_async(args))

    status = Counter(r["status"] if r["status"] != "error" else f"error:{r['detail']}"
                     for r in results)
    tts = [r["time_to_start"] for r in results if r["time_to_start"] is not None]
    started = len(tts)

    print("\n=========== KẾT QUẢ ===========")
    print(f"Bot                : {len(results)}")
    print(f"Vào được trận      : {started} ({started / len(results):.0%})")
    for k, v in sorted(status.items()):
        print(f"  {k:<28}: {v}")
    if tts:
        print(f"Time-to-start (s)  : mean {statistics.mean(tts):.2f} | p50 {pct(tts, 50):.2f}"
              f" | p95 {pct(tts, 95):.2f} | max {max(tts):.2f}")
    print(f"Tổng thời gian     : {wall:.1f}s")

    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, f"load_{datetime.now():%Y%m%d_%H%M%S}.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)
    print(f"CSV                : {path}")
    sys.exit(0 if started == len(results) else 1)


if __name__ == "__main__":
    main()
