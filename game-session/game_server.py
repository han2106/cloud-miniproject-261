"""Game Session server: chạy trong MỖI Pod, phục vụ đúng 1 trận 1v1 rồi thoát.

Vòng đời (khớp với README: Pod tự sinh khi ghép trận, tự xoá khi hết trận):
    chờ đủ 2 người (có timeout) -> đếm ngược -> chạy tick -> gửi game_over
    -> đóng kết nối -> thoát tiến trình.

Cấu hình qua biến môi trường (đều có mặc định để chạy local):
    HOST          0.0.0.0     địa chỉ lắng nghe
    PORT          8765        cổng WebSocket
    MATCH_ID      local       mã trận, xuất hiện trong mọi dòng log
    WAIT_TIMEOUT  60          giây tối đa chờ đủ 2 người (tính từ lúc server khởi động)
    TICK_MS       130         thời gian mỗi tick (ms)
    COUNTDOWN     3           số giây đếm ngược trước khi bắt đầu
    MAX_TICKS     1500        quá số tick này thì xử theo điểm (tránh Pod treo mãi)
    LOG_LEVEL     INFO

Mã thoát tiến trình:
    0    trận đã diễn ra và kết thúc (kể cả có người ngắt kết nối), hoặc nhận SIGTERM/SIGINT
         (Linux/macOS, tức trong Pod: K8s gửi SIGTERM khi xoá Pod)
    2    hết WAIT_TIMEOUT mà chưa đủ 2 người (không có trận nào được chơi)
    130  Ctrl+C trên Windows (KeyboardInterrupt; Windows không bắt được SIGINT/SIGTERM kiểu trên)

Giao thức WebSocket (JSON, mỗi message là 1 object có trường "type"):

  Client -> Server
    {"type": "join", "name": "Cuong"}        phải là message đầu tiên (trong JOIN_TIMEOUT giây)
    {"type": "input", "dir": "UP"}           UP | DOWN | LEFT | RIGHT (không phân biệt hoa/thường)

  Server -> Client
    {"type": "waiting", "players": 1}
    {"type": "start", "match_id", "you": 0|1, "names": [..], "width", "height",
                      "tick_ms", "countdown"}
    {"type": "countdown", "value": 3}        mỗi giây, đếm ngược về 1
    {"type": "state", "tick", "width", "height", "snakes": [[[x,y],..],[..]],
                      "food": [x,y]|null, "scores": [a,b], "directions": [..],
                      "alive": [bool,bool], "over", "winner", "reason"}
    {"type": "game_over", "winner": 0|1|null, "reason", "scores", "names", "ticks"}
    {"type": "error", "code", "message"}     code: bad_join | join_timeout | match_full
                                                   | wait_timeout

  reason: wall | self | opponent | head_on | both_crashed | timeout | disconnect
"""

import asyncio
import json
import logging
import os
import signal
import sys
from dataclasses import dataclass

from websockets import serve
from websockets.exceptions import ConnectionClosed

from engine import SnakeGame

EXIT_OK = 0
EXIT_WAIT_TIMEOUT = 2

MAX_MESSAGE_BYTES = 4096   # input của client chỉ vài chục byte; chặn message khổng lồ
CLOSE_TIMEOUT = 2.0        # client không trả lời close frame thì tối đa chờ ngần này rồi bỏ
SEND_TIMEOUT = 1.0         # client quá chậm/treo thì bỏ qua, không làm kẹt vòng tick
MAX_NAME_LEN = 20

log = logging.getLogger("game_server")


def _env(name, cast, default):
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return cast(raw)
    except ValueError:
        raise SystemExit(f"Biến môi trường {name}={raw!r} không hợp lệ")


@dataclass
class Config:
    host: str = "0.0.0.0"
    port: int = 8765
    match_id: str = "local"
    wait_timeout: float = 60.0
    join_timeout: float = 10.0
    tick_ms: int = 130
    countdown: int = 3
    max_ticks: int = 1500

    @classmethod
    def from_env(cls):
        return cls(
            host=_env("HOST", str, cls.host),
            port=_env("PORT", int, cls.port),
            match_id=_env("MATCH_ID", str, cls.match_id),
            wait_timeout=_env("WAIT_TIMEOUT", float, cls.wait_timeout),
            tick_ms=_env("TICK_MS", int, cls.tick_ms),
            countdown=_env("COUNTDOWN", int, cls.countdown),
            max_ticks=_env("MAX_TICKS", int, cls.max_ticks),
        )


class Player:
    def __init__(self, slot, ws, name):
        self.slot = slot
        self.ws = ws
        self.name = name


class Session:
    """Một trận đấu. Mọi thứ chạy trên 1 event loop nên không cần khoá."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.game = SnakeGame(max_ticks=cfg.max_ticks)
        self.players = []
        self.phase = "waiting"        # waiting -> countdown -> playing -> finished
        self.full = asyncio.Event()   # đủ 2 người
        self.exit_code = EXIT_OK

    # ------------------------------------------------------------ gửi/nhận
    async def _send(self, ws, payload):
        try:
            await asyncio.wait_for(
                ws.send(json.dumps(payload, separators=(",", ":"))), SEND_TIMEOUT)
            return True
        except (ConnectionClosed, asyncio.TimeoutError, OSError):
            return False

    async def broadcast(self, payload):
        await asyncio.gather(*(self._send(p.ws, payload) for p in self.players))

    async def _close(self, ws):
        try:
            await asyncio.wait_for(ws.close(), 2.0)
        except Exception:
            pass

    async def _reject(self, ws, code, message):
        await self._send(ws, {"type": "error", "code": code, "message": message})
        await self._close(ws)

    # -------------------------------------------------------------- handler
    async def handler(self, ws, path=None):
        """Một kết nối. `path` để tương thích websockets bản cũ (handler 2 tham số)."""
        player = None
        try:
            name = await self._read_join(ws)
            if name is None:
                return
            if self.phase != "waiting" or len(self.players) >= 2:
                await self._reject(ws, "match_full", "Trận này đã đủ người")
                return

            slot = len(self.players)
            player = Player(slot, ws, name or f"Player{slot + 1}")
            self.players.append(player)
            log.info("player %d joined: %r (%d/2)", slot, player.name, len(self.players))

            if len(self.players) == 2:
                self.phase = "countdown"   # đặt đồng bộ để disconnect sau đó được tính là forfeit
                self.full.set()
            else:
                await self._send(ws, {"type": "waiting", "players": len(self.players)})

            async for raw in ws:
                self._on_message(player, raw)
        except ConnectionClosed:
            pass
        finally:
            if player is not None:
                self._on_disconnect(player)

    async def _read_join(self, ws):
        """Trả về tên (có thể rỗng), hoặc None nếu đã từ chối kết nối."""
        try:
            raw = await asyncio.wait_for(ws.recv(), self.cfg.join_timeout)
        except asyncio.TimeoutError:
            await self._reject(ws, "join_timeout", "Không nhận được message join")
            return None
        try:
            msg = json.loads(raw)
        except ValueError:
            msg = None
        if not isinstance(msg, dict) or msg.get("type") != "join":
            await self._reject(ws, "bad_join", 'Message đầu tiên phải là {"type":"join"}')
            return None
        return str(msg.get("name") or "").strip()[:MAX_NAME_LEN]

    def _on_message(self, player, raw):
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        if msg.get("type") == "input" and self.phase == "playing":
            self.game.set_direction(player.slot, msg.get("dir"))

    def _on_disconnect(self, player):
        if self.phase == "waiting":
            if player in self.players:
                self.players.remove(player)
                for i, p in enumerate(self.players):
                    p.slot = i
                log.info("player %r left while waiting (%d/2)", player.name, len(self.players))
        elif self.phase in ("countdown", "playing") and not self.game.over:
            log.warning("player %d (%r) disconnected -> forfeit", player.slot, player.name)
            self.game.forfeit(player.slot)

    # ---------------------------------------------------------------- trận
    async def run(self):
        """Chạy cả đời của Session. Trả về khi trận kết thúc hoặc hết thời gian chờ."""
        try:
            await asyncio.wait_for(self.full.wait(), self.cfg.wait_timeout)
        except asyncio.TimeoutError:
            log.warning("hết %gs mà chưa đủ 2 người -> thoát", self.cfg.wait_timeout)
            self.phase = "finished"
            self.exit_code = EXIT_WAIT_TIMEOUT
            for p in list(self.players):
                await self._send(p.ws, {"type": "error", "code": "wait_timeout",
                                        "message": "Không tìm được đối thủ"})
                await self._close(p.ws)
            return
        await self.run_match()

    async def run_match(self):
        cfg, game = self.cfg, self.game
        names = [p.name for p in self.players]
        log.info("trận bắt đầu: %s vs %s", names[0], names[1])

        for p in self.players:
            await self._send(p.ws, {
                "type": "start", "match_id": cfg.match_id, "you": p.slot, "names": names,
                "width": game.width, "height": game.height,
                "tick_ms": cfg.tick_ms, "countdown": cfg.countdown})
        await self.broadcast({"type": "state", **game.get_state()})

        for n in range(cfg.countdown, 0, -1):
            if game.over:
                break
            await self.broadcast({"type": "countdown", "value": n})
            await asyncio.sleep(1)

        if not game.over:
            self.phase = "playing"
        loop = asyncio.get_running_loop()
        interval = cfg.tick_ms / 1000
        next_at = loop.time()
        while True:
            next_at += interval   # lịch cố định: tick không bị trôi dần do thời gian xử lý
            await asyncio.sleep(max(0.0, next_at - loop.time()))
            state = game.tick()
            await self.broadcast({"type": "state", **state})
            if game.over:
                break

        await self._finish(names)

    async def _finish(self, names):
        g = self.game
        await self.broadcast({"type": "game_over", "winner": g.winner, "reason": g.reason,
                              "scores": list(g.scores), "names": names, "ticks": g.tick_count})
        self.phase = "finished"
        log.info("trận kết thúc: winner=%s reason=%s scores=%s ticks=%d",
                 g.winner, g.reason, g.scores, g.tick_count)
        await asyncio.gather(*(self._close(p.ws) for p in self.players))


async def run_server(cfg):
    session = Session(cfg)
    async with serve(session.handler, cfg.host, cfg.port, max_size=MAX_MESSAGE_BYTES,
                     close_timeout=CLOSE_TIMEOUT):
        log.info("lắng nghe ws://%s:%d (chờ tối đa %gs)", cfg.host, cfg.port, cfg.wait_timeout)

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)   # K8s gửi SIGTERM khi xoá Pod
            except (NotImplementedError, RuntimeError):
                pass   # Windows không hỗ trợ; Ctrl+C được xử lý ở main()

        run_task = asyncio.create_task(session.run())
        stop_task = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait({run_task, stop_task},
                                     return_when=asyncio.FIRST_COMPLETED)
        stop_task.cancel()
        if run_task in done:
            run_task.result()   # nếu session.run() lỗi thì ném ra ở đây
        else:
            log.info("nhận tín hiệu dừng -> tắt server")
            run_task.cancel()
            await asyncio.gather(run_task, return_exceptions=True)
    return session.exit_code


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
    cfg = Config.from_env()
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format=f"%(asctime)s %(levelname)s [match={cfg.match_id}] %(message)s")
    logging.getLogger("websockets").setLevel(logging.WARNING)   # bớt dòng 'connection open/closed'
    try:
        code = asyncio.run(run_server(cfg))
    except KeyboardInterrupt:
        code = 130
    log.info("thoát với mã %d", code)
    sys.exit(code)


if __name__ == "__main__":
    main()