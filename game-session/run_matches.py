"""Chạy N trận liên tiếp, mỗi trận = 1 tiến trình game_server.py mới + 2 bot.

Mô phỏng vòng đời Pod: server sinh ra -> 2 bot vào -> chơi -> server tự thoát (mã 0).
Dùng để kiểm tra tiêu chí "xong" của Mốc 2 (50 trận liên tiếp không lỗi).

    python run_matches.py                 # 50 trận, chạy nhanh
    python run_matches.py -n 10 --tick-ms 130 --countdown 3   # tốc độ thật
"""

import argparse
import collections
import os
import re
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RESULT_RE = re.compile(r"^RESULT name=(\S+) you=(\d) outcome=(\w+) reason=(\w+) "
                       r"scores=(\d+),(\d+) ticks=(\d+)$", re.M)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def run_one(i, args):
    port = free_port()
    env = dict(os.environ, HOST="127.0.0.1", PORT=str(port), MATCH_ID=f"run-{i}",
               TICK_MS=str(args.tick_ms), COUNTDOWN=str(args.countdown),
               MAX_TICKS=str(args.max_ticks), WAIT_TIMEOUT="30", LOG_LEVEL="WARNING")
    server = subprocess.Popen([sys.executable, "game_server.py"], cwd=HERE, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    bots = [subprocess.Popen(
                [sys.executable, "test_bot_client.py", f"Bot-{k + 1}",
                 "--url", f"ws://127.0.0.1:{port}"],
                cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for k in range(2)]
    problems, results = [], []
    try:
        for k, b in enumerate(bots):
            out, _ = b.communicate(timeout=args.timeout)
            m = RESULT_RE.search(out)
            if b.returncode != 0 or not m:
                problems.append(f"bot {k + 1} mã thoát {b.returncode}: {out.strip()[-300:]}")
            else:
                results.append(m.groups())
        out, _ = server.communicate(timeout=10)
        if server.returncode != 0:
            problems.append(f"server mã thoát {server.returncode}: {out.strip()[-300:]}")
    except subprocess.TimeoutExpired:
        problems.append("quá thời gian chờ (treo?)")
    finally:
        for p in bots + [server]:
            if p.poll() is None:
                p.kill()
                p.communicate()

    if len(results) == 2:
        outcomes = sorted(r[2] for r in results)
        if outcomes not in (["DRAW", "DRAW"], ["LOSE", "WIN"]):
            problems.append(f"kết quả hai bot không khớp nhau: {outcomes}")
        if results[0][3] != results[1][3]:
            problems.append(f"lý do kết thúc khác nhau: {results[0][3]} vs {results[1][3]}")
    return problems, results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", "--matches", type=int, default=50)
    ap.add_argument("--tick-ms", type=int, default=10)
    ap.add_argument("--countdown", type=int, default=0)
    ap.add_argument("--max-ticks", type=int, default=1500)
    ap.add_argument("--timeout", type=float, default=120)
    args = ap.parse_args()

    reasons, outcomes, ticks, failures = collections.Counter(), collections.Counter(), [], 0
    t0 = time.time()
    for i in range(1, args.matches + 1):
        problems, results = run_one(i, args)
        if problems:
            failures += 1
            print(f"[trận {i}] LỖI:\n  " + "\n  ".join(problems))
            continue
        reasons[results[0][3]] += 1
        outcomes["hoà" if results[0][2] == "DRAW" else "có người thắng"] += 1
        ticks.append(int(results[0][6]))
        print(f"[trận {i}] ok: {results[0][3]}, {results[0][6]} tick", flush=True)

    print("-" * 50)
    print(f"{args.matches - failures}/{args.matches} trận chạy sạch, "
          f"mất {time.time() - t0:.1f}s")
    if ticks:
        print(f"số tick trung bình {sum(ticks) / len(ticks):.0f}, "
              f"ngắn nhất {min(ticks)}, dài nhất {max(ticks)}")
        print("lý do kết thúc:", dict(reasons), "| kết quả:", dict(outcomes))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()