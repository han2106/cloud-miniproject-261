"""Smoke test không cần Kubernetes: game server + Lobby (chế độ DEV) + 2 bot.

Kiểm tra cả đường đi chính của hệ thống trên một máy:
    bot -> Lobby /ws -> hàng chờ -> relay -> game server -> game_over -> bot

    python tests/smoke_local.py

Chạy trong CI (.github/workflows/ci.yml). Mã thoát 0 = đạt.
"""

import os
import re
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME_DIR = os.path.join(ROOT, "game-session")
LOBBY_DIR = os.path.join(ROOT, "lobby")
BOT = os.path.join(GAME_DIR, "test_bot_client.py")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                return r.status, r.read().decode()
        except OSError:
            time.sleep(0.2)
    raise RuntimeError(f"{url} không phản hồi sau {timeout}s")


def main():
    for stream in (sys.stdout, sys.stderr):   # console Windows không in được tiếng Việt
        stream.reconfigure(errors="replace")
    game_port, lobby_port = free_port(), free_port()
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    procs = []
    ok = True
    try:
        procs.append(subprocess.Popen(
            [sys.executable, "game_server.py"], cwd=GAME_DIR,
            env=dict(env, HOST="127.0.0.1", PORT=str(game_port), WAIT_TIMEOUT="60",
                     TICK_MS="10", COUNTDOWN="0", MATCH_ID="smoke", LOG_LEVEL="WARNING")))
        procs.append(subprocess.Popen(
            [sys.executable, "main.py"], cwd=LOBBY_DIR,
            env=dict(env, PORT=str(lobby_port), LOG_LEVEL="WARNING",
                     DEV_GAME_URL=f"ws://127.0.0.1:{game_port}")))

        base = f"http://127.0.0.1:{lobby_port}"
        status, _ = wait_http(base + "/healthz")
        print(f"[1] /healthz -> {status}")
        ok &= status == 200

        url = f"ws://127.0.0.1:{lobby_port}/ws"
        bots = [subprocess.Popen([sys.executable, BOT, f"Smoke-{i}", "--url", url],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, env=env, encoding="utf-8")
                for i in (1, 2)]
        results = []
        for b in bots:
            out, _ = b.communicate(timeout=90)
            m = re.search(r"^RESULT .*$", out, re.M)
            results.append(m.group(0) if m else None)
            print(f"[2] bot exit={b.returncode}: {m.group(0) if m else out.strip()[-200:]}")
            ok &= b.returncode == 0 and m is not None

        time.sleep(0.5)
        _, text = wait_http(base + "/metrics")
        m = re.search(r'^lobby_matches_total\{outcome="finished"\} (\S+)$', text, re.M)
        finished = float(m.group(1)) if m else 0
        print(f"[3] /metrics lobby_matches_total{{finished}} = {finished}")
        ok &= finished == 1.0
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()

    print("SMOKE TEST:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
