"""Bot tự chơi Rắn Săn Mồi qua WebSocket (giả lập người chơi).

Dùng cho: chạy thử Giai đoạn 1, và load test của Minh Trí (file này không import
engine nên có thể copy sang thư mục tests/ dùng độc lập).

    python test_bot_client.py "Bot-1"
    python test_bot_client.py "Bot-2" --url ws://localhost:8765

Tuỳ chọn:
    --url URL            mặc định lấy biến môi trường GAME_URL, hoặc ws://localhost:8765
    --retry-seconds N    thử kết nối lại tối đa N giây nếu server chưa sẵn sàng (mặc định 10)
    --verbose            in từng sự kiện

Mã thoát: 0 = chơi hết trận (thắng/thua/hoà đều là 0), 1 = lỗi (không kết nối được,
server báo lỗi, bị ngắt giữa chừng).
Dòng cuối stdout luôn có dạng, để script khác phân tích:
    RESULT name=Bot-1 you=0 outcome=WIN reason=wall scores=3,1 ticks=88
"""

import argparse
import asyncio
import json
import os
import sys
from collections import deque

import websockets
from websockets.exceptions import ConnectionClosed, InvalidHandshake

DIRS = {"UP": (0, -1), "DOWN": (0, 1), "LEFT": (-1, 0), "RIGHT": (1, 0)}
OPPOSITE = {"UP": "DOWN", "DOWN": "UP", "LEFT": "RIGHT", "RIGHT": "LEFT"}


class BotError(Exception):
    pass


def choose_move(state, me):
    """Chọn hướng đi cho người chơi `me` từ một state của server. Hàm thuần.

    Với mỗi hướng hợp lệ (không quay đầu 180°, không đâm tường/thân) ta chạy một BFS
    từ ô kế tiếp để biết (1) còn bao nhiêu ô trống đi tới được, (2) cách mồi bao xa.
    Ưu tiên theo thứ tự: không bị nhốt > không đi vào ô đối thủ có thể bước tới
    > gần mồi nhất > nhiều chỗ trống > giữ nguyên hướng.
    """
    w, h = state["width"], state["height"]
    mine = [tuple(c) for c in state["snakes"][me]]
    opp = [tuple(c) for c in state["snakes"][1 - me]]
    food = tuple(state["food"]) if state["food"] else None
    cur = state["directions"][me]
    head, opp_head = mine[0], opp[0]

    blocked = set(mine) | set(opp)
    blocked.discard(mine[-1])   # đuôi mình sẽ rời đi (ta không ăn mồi khi bước vào ô đuôi)
    opp_may_eat = food is not None and \
        abs(opp_head[0] - food[0]) + abs(opp_head[1] - food[1]) == 1
    if not opp_may_eat:
        blocked.discard(opp[-1])   # đuôi đối thủ cũng rời đi, trừ khi nó sắp ăn mồi
    opp_next = {(opp_head[0] + dx, opp_head[1] + dy) for dx, dy in DIRS.values()}

    def inside(c):
        return 0 <= c[0] < w and 0 <= c[1] < h

    best_key, best_dir = None, cur
    for name, (dx, dy) in DIRS.items():
        if name == OPPOSITE[cur]:
            continue
        nxt = (head[0] + dx, head[1] + dy)
        if not inside(nxt) or nxt in blocked:
            continue

        area, dist = 0, None
        seen = {nxt}
        queue = deque([(nxt, 0)])
        while queue:
            cell, d = queue.popleft()
            area += 1
            if cell == food and dist is None:
                dist = d
            for ddx, ddy in DIRS.values():
                nb = (cell[0] + ddx, cell[1] + ddy)
                if inside(nb) and nb not in blocked and nb not in seen:
                    seen.add(nb)
                    queue.append((nb, d + 1))

        trapped = area < len(mine)
        risky = nxt in opp_next
        if food is None:
            dist = 0
        elif dist is None:
            dist = 10 ** 6
        key = (trapped, risky, dist, -area, 0 if name == cur else 1)
        if best_key is None or key < best_key:
            best_key, best_dir = key, name
    return best_dir


async def connect_with_retry(url, retry_seconds):
    """Pod mới sinh cần vài giây mới nhận kết nối nên phải thử lại có giới hạn."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + retry_seconds
    while True:
        try:
            return await websockets.connect(url)
        except (OSError, InvalidHandshake, asyncio.TimeoutError) as e:
            if loop.time() >= deadline:
                raise BotError(f"không kết nối được {url}: {e!r}")
            await asyncio.sleep(0.3)


async def play(url, name, retry_seconds=10.0, verbose=False):
    """Chơi trọn một trận. Trả về message game_over (dict) kèm trường "you"."""
    def say(*a):
        if verbose:
            print(f"[{name}]", *a, flush=True)

    ws = await connect_with_retry(url, retry_seconds)
    me = None
    try:
        await ws.send(json.dumps({"type": "join", "name": name}))
        async for raw in ws:
            msg = json.loads(raw)
            kind = msg.get("type")
            if kind == "start":
                me = msg["you"]
                say(f"bắt đầu, mình là P{me}, đối thủ: {msg['names'][1 - me]}")
            elif kind == "state":
                if me is not None and not msg["over"]:
                    move = choose_move(msg, me)
                    if move != msg["directions"][me]:
                        try:
                            await ws.send(json.dumps({"type": "input", "dir": move}))
                        except ConnectionClosed:
                            # Bot xử lý chậm hơn server: kết nối đã đóng nhưng game_over
                            # vẫn nằm trong hàng đợi nhận. Bỏ qua input, đọc tiếp cho hết.
                            pass
            elif kind == "game_over":
                say("kết thúc", msg)
                return {**msg, "you": me}
            elif kind == "error":
                raise BotError(f"server báo lỗi: {msg.get('code')}: {msg.get('message')}")
            else:
                say(kind, msg)
        raise BotError("kết nối bị đóng trước khi trận kết thúc")
    except ConnectionClosed as e:
        raise BotError(f"kết nối bị ngắt: {e}")
    finally:
        await ws.close()


def outcome_of(result):
    if result["winner"] is None:
        return "DRAW"
    return "WIN" if result["winner"] == result["you"] else "LOSE"


def _tolerate_unencodable_output():
    """Windows + pipe dùng codepage hệ thống: chữ tiếng Việt không mã hoá được sẽ làm
    print/log ném lỗi. Đổi sang thay thế ký tự thay vì lỗi (không đổi encoding)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def main():
    _tolerate_unencodable_output()
    ap = argparse.ArgumentParser(description="Bot Rắn Săn Mồi")
    ap.add_argument("name", nargs="?", default="Bot")
    ap.add_argument("--url", default=os.environ.get("GAME_URL", "ws://localhost:8765"))
    ap.add_argument("--retry-seconds", type=float, default=10.0)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    try:
        r = asyncio.run(play(args.url, args.name, args.retry_seconds, args.verbose))
    except BotError as e:
        print(f"[{args.name}] LỖI: {e}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
    print(f"RESULT name={args.name} you={r['you']} outcome={outcome_of(r)} "
          f"reason={r['reason']} scores={r['scores'][0]},{r['scores'][1]} ticks={r['ticks']}")


if __name__ == "__main__":
    main()