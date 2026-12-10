"""Lobby service: ghép 2 người chơi, nhờ k8s_manager tạo Pod cho trận, rồi relay WebSocket.

    Browser ──WS /ws──► Lobby ──create_match()──► K8s API ──► Pod match-<id>
                          └──────── 2 kết nối WS relay ──────────►┘

Endpoint:
    GET /         trang chơi game (templates/index.html)
    GET /healthz  200 (readiness/liveness probe)
    GET /metrics  Prometheus metrics (xem metrics.py)
    WS  /ws       kết nối của người chơi

Giao thức /ws (JSON, trường "type"):
    Client -> Lobby   {"type":"join","name":"..."}   rồi {"type":"input","dir":"UP"} (relay)
    Lobby  -> Client  {"type":"queued"}              đã vào hàng chờ
                      {"type":"error","code":...}    server_full | match_failed | match_aborted
                                                     | bad_join | join_timeout
                      ... còn lại là message của game server, relay nguyên văn
                      (waiting / start / countdown / state / game_over / error), xem
                      docstring đầu game-session/game_server.py.

Biến môi trường:
    PORT          8000   cổng lắng nghe (0.0.0.0)
    DEV_GAME_URL  (trống) vd ws://localhost:8765: bỏ qua create_match/delete_match và nối
                          thẳng tới URL này, để test local không cần Kubernetes.
    Namespace, image, cấu hình Pod... do k8s_manager tự đọc từ env (POD_NAMESPACE, GAME_IMAGE...).
"""

import asyncio
import json
import logging
import os
import sys
import time
import uuid
from collections import deque
from pathlib import Path

import aiohttp
from aiohttp import WSMsgType, web
from aiohttp.abc import AbstractAccessLogger

import metrics

BASE_DIR = Path(__file__).resolve().parent
PORT = int(os.getenv("PORT", "8000"))
DEV_GAME_URL = os.getenv("DEV_GAME_URL", "").strip()

JOIN_TIMEOUT = 10.0       # giây tối đa chờ message join đầu tiên của client
UPSTREAM_RETRY = 15.0     # Pod mới sinh cần vài giây mới nhận kết nối -> thử lại có giới hạn
CONNECT_ATTEMPT_TIMEOUT = 2.0   # tối đa cho MỖI lần thử (xem _connect)
UPSTREAM_FIRST_MSG = 5.0  # giây tối đa chờ game server trả lời join của người đầu tiên
MAX_CLIENT_MSG = 4096     # khớp MAX_MESSAGE_BYTES của game server

log = logging.getLogger("lobby")

if DEV_GAME_URL:
    # Chế độ dev: không import k8s_manager (nó load kubeconfig ngay lúc import).
    class CapacityError(Exception):
        pass

    def create_match(match_id):
        raise RuntimeError("create_match không dùng ở chế độ DEV_GAME_URL")

    def delete_match(match_id):
        raise RuntimeError("delete_match không dùng ở chế độ DEV_GAME_URL")
else:
    from k8s_manager import CapacityError, create_match, delete_match


class Client:
    """Một người chơi đang kết nối vào /ws."""

    def __init__(self, ws):
        self.ws = ws
        self.name = ""
        self.join_raw = ""        # message join gốc, gửi lại nguyên văn cho game server
        self.state = "new"        # new -> queued -> matched
        self.upstream = None      # kết nối tới game Pod
        self.gone = False         # client đã đóng kết nối
        self.queued_at = None     # lúc vào hàng chờ lần đầu (đo time-to-start)

    async def send(self, payload):
        """Gửi JSON (dict) hoặc chuỗi thô cho client; client đã đi rồi thì bỏ qua."""
        if self.gone or self.ws.closed:
            return False
        try:
            if isinstance(payload, str):
                await self.ws.send_str(payload)
            else:
                await self.ws.send_json(payload)
            return True
        except (ConnectionError, RuntimeError):
            return False

    async def send_error(self, code, message):
        await self.send({"type": "error", "code": code, "message": message})


class Lobby:
    def __init__(self):
        self.waiting = deque()    # hàng chờ FIFO trong RAM (Lobby chạy 1 replica)
        self.matches = set()      # các task run_match đang chạy
        self.http = None          # aiohttp.ClientSession dùng để mở kết nối tới game Pod

    # ------------------------------------------------------------ hàng chờ
    def enqueue(self, client, front=False):
        client.state = "queued"
        if client.queued_at is None:
            client.queued_at = time.monotonic()
        (self.waiting.appendleft if front else self.waiting.append)(client)

    def dequeue(self, client):
        try:
            self.waiting.remove(client)
            return True
        except ValueError:
            return False

    def try_match(self):
        while len(self.waiting) >= 2:
            pair = [self.waiting.popleft(), self.waiting.popleft()]
            alive = [c for c in pair if not c.gone]
            if len(alive) < 2:                 # có người vừa thoát: trả người còn lại về đầu hàng
                for c in reversed(alive):
                    self.waiting.appendleft(c)
                continue
            for c in pair:
                c.state = "matched"
            task = asyncio.create_task(self.run_match(pair))
            self.matches.add(task)
            task.add_done_callback(self.matches.discard)

    # ---------------------------------------------------------------- trận
    async def run_match(self, clients):
        match_id = uuid.uuid4().hex[:8]
        tag = f"[match={match_id}]"
        created = False
        requeue = []
        outcome = "interrupted"   # bị cancel (Lobby đang tắt) nếu không gán gì khác
        metrics.ACTIVE_MATCHES.inc()
        try:
            log.info("%s ghép %s vs %s", tag, clients[0].name, clients[1].name)
            try:
                if DEV_GAME_URL:
                    url = DEV_GAME_URL
                else:
                    t0 = time.monotonic()
                    url = await asyncio.to_thread(create_match, match_id)
                    metrics.MATCH_CREATE_SECONDS.observe(time.monotonic() - t0)
                    created = True
            except CapacityError:
                log.warning("%s hết quota", tag)
                outcome = "server_full"
                await self._error_all(clients, "server_full",
                                      "Server đã đầy, vui lòng thử lại sau")
                return
            except Exception:
                log.exception("%s create_match lỗi", tag)
                outcome = "failed"
                await self._error_all(clients, "match_failed", "Không tạo được trận đấu")
                return
            log.info("%s created -> %s", tag, url)

            # Trong lúc Pod được tạo, có người có thể đã thoát: không bắt người còn lại
            # chờ một trận không bao giờ đủ người, trả họ về đầu hàng chờ.
            if any(c.gone for c in clients):
                requeue = [c for c in clients if not c.gone]
                outcome = "cancelled"
                log.info("%s có người thoát trước khi bắt đầu -> huỷ", tag)
                return

            try:
                await self._connect_and_join(url, clients, tag)
            except Exception:
                log.exception("%s không nối được game server", tag)
                outcome = "failed"
                await self._error_all(clients, "match_failed", "Không kết nối được trận đấu")
                return
            log.info("%s started", tag)
            now = time.monotonic()
            for c in clients:
                if c.queued_at is not None:
                    metrics.TIME_TO_START_SECONDS.observe(now - c.queued_at)

            results = await asyncio.gather(*(self._pump(c, tag) for c in clients))
            # Có ít nhất một phía nhận game_over/error từ game server -> trận kết thúc đúng
            # luật (kể cả khi một người thoát giữa chừng và bị xử thua).
            outcome = "finished" if any(results) else "aborted"
            log.info("%s finished (%s)", tag, outcome)
        finally:
            metrics.ACTIVE_MATCHES.dec()
            metrics.MATCHES_TOTAL.labels(outcome=outcome).inc()
            if created:
                try:
                    await asyncio.shield(asyncio.to_thread(delete_match, match_id))
                    log.info("%s deleted", tag)
                except asyncio.CancelledError:
                    raise          # thread delete vẫn chạy tiếp tới xong
                except Exception:
                    log.exception("%s delete_match lỗi (Reaper sẽ dọn)", tag)
            for c in clients:
                if c.upstream is not None and not c.upstream.closed:
                    await c.upstream.close()
                if c in requeue:
                    continue
                if not c.ws.closed:
                    await c.ws.close()
            for c in reversed(requeue):
                self.enqueue(c, front=True)
                await c.send({"type": "queued"})
            if requeue:
                self.try_match()

    async def _error_all(self, clients, code, message):
        await asyncio.gather(*(c.send_error(code, message) for c in clients))

    async def _connect_and_join(self, url, clients, tag):
        """Mở kết nối tới game Pod và join LẦN LƯỢT từng người.

        Game server gán slot (P0/P1) theo thứ tự join tới, nên join người thứ nhất, đợi
        server trả lời 'waiting' rồi mới join người thứ hai: thứ tự slot luôn xác định.
        """
        for i, c in enumerate(clients):
            c.upstream = await self._connect(url)
            await c.upstream.send_str(c.join_raw)
            if i == 0:
                msg = await c.upstream.receive(timeout=UPSTREAM_FIRST_MSG)
                if msg.type != WSMsgType.TEXT:
                    raise RuntimeError(f"game server đóng kết nối khi join ({msg.type})")
                reply = json.loads(msg.data)
                if reply.get("type") != "waiting":
                    raise RuntimeError(f"game server từ chối join: {msg.data}")
                await c.send(msg.data)

    async def _connect(self, url):
        """Kết nối tới game Pod, thử lại tới UPSTREAM_RETRY giây.

        Mỗi lần thử bị giới hạn CONNECT_ATTEMPT_TIMEOUT giây. Lý do: ngay sau khi Pod Ready,
        kube-proxy có thể chưa lập xong quy tắc cho Service mới; gói SYN đầu tiên bị nuốt và
        các lần gửi lại của cùng một kết nối vẫn không được chuyển hướng, nên một lần thử
        không giới hạn có thể treo hàng chục giây. Bỏ lần thử đó và mở kết nối MỚI (cổng
        nguồn mới) thì sẽ đi qua quy tắc đã sẵn sàng.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + UPSTREAM_RETRY
        attempt = 0
        while True:
            attempt += 1
            try:
                return await asyncio.wait_for(self.http.ws_connect(url), CONNECT_ATTEMPT_TIMEOUT)
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as e:
                if loop.time() >= deadline:
                    raise
                if attempt == 1 or attempt % 5 == 0:   # tránh tràn log khi bị từ chối liên tục
                    log.info("nối %s lần %d chưa được (%s), thử lại", url, attempt, type(e).__name__)
                await asyncio.sleep(0.3)

    async def _pump(self, client, tag):
        """Chuyển message game Pod -> client tới khi game_over, lỗi, hoặc Pod đóng kết nối.

        Trả về True nếu đã nhận message kết thúc (game_over/error) từ game server.
        """
        finished = False
        try:
            async for msg in client.upstream:
                if msg.type != WSMsgType.TEXT:
                    continue
                await client.send(msg.data)
                if _is_terminal(msg.data):
                    finished = True
                    break
        except Exception:
            log.exception("%s relay lỗi (%s)", tag, client.name)
        if not finished and not client.gone:
            # Pod bị kill giữa trận (chaos test): kết nối đóng mà không có game_over
            log.warning("%s game server đóng kết nối không gửi game_over (%s)", tag, client.name)
            await client.send_error("match_aborted", "Trận đấu bị gián đoạn")
        if client.upstream is not None and not client.upstream.closed:
            await client.upstream.close()
        return finished


def _is_terminal(raw):
    """game_over hoặc error của game server: sau đó server đóng kết nối."""
    if '"game_over"' not in raw and '"error"' not in raw:
        return False
    try:
        return json.loads(raw).get("type") in ("game_over", "error")
    except (ValueError, AttributeError):
        return False


# ------------------------------------------------------------------- HTTP/WS
async def index(request):
    return web.FileResponse(BASE_DIR / "templates" / "index.html")


async def healthz(request):
    return web.Response(text="ok")


async def metrics_handler(request):
    body, content_type = metrics.render()
    return web.Response(body=body, headers={"Content-Type": content_type})


class AccessLogger(AbstractAccessLogger):
    """Access log của aiohttp nhưng bỏ /healthz và /metrics (probe + scrape mỗi vài giây)."""

    QUIET = ("/healthz", "/metrics")

    def log(self, request, response, time):
        if request.path in self.QUIET:
            return
        self.logger.info('%s "%s %s" %s %.3fs', request.remote, request.method,
                         request.path_qs, response.status, time)


async def read_join(ws):
    """Trả về (name, raw) của message join đầu tiên, hoặc None nếu đã từ chối client."""
    try:
        msg = await ws.receive(timeout=JOIN_TIMEOUT)
    except asyncio.TimeoutError:
        await ws.send_json({"type": "error", "code": "join_timeout",
                            "message": "Không nhận được message join"})
        return None
    if msg.type != WSMsgType.TEXT:
        return None
    try:
        data = json.loads(msg.data)
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get("type") != "join":
        await ws.send_json({"type": "error", "code": "bad_join",
                            "message": 'Message đầu tiên phải là {"type":"join"}'})
        return None
    return str(data.get("name") or "").strip()[:20], msg.data


async def ws_handler(request):
    lobby = request.app["lobby"]
    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=MAX_CLIENT_MSG)
    await ws.prepare(request)
    client = Client(ws)
    metrics.PLAYERS_CONNECTED.inc()
    try:
        joined = await read_join(ws)
        if joined is None:
            return ws
        client.name, client.join_raw = joined
        lobby.enqueue(client)
        log.info("%r vào hàng chờ (%d người chờ)", client.name, len(lobby.waiting))
        await client.send({"type": "queued"})
        lobby.try_match()

        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            up = client.upstream
            if client.state == "matched" and up is not None and not up.closed:
                try:
                    await up.send_str(msg.data)     # relay nguyên văn
                except (ConnectionError, RuntimeError):
                    pass
    finally:
        client.gone = True
        metrics.PLAYERS_CONNECTED.dec()
        if lobby.dequeue(client):
            log.info("%r thoát khi đang chờ (%d người chờ)", client.name, len(lobby.waiting))
        elif client.upstream is not None and not client.upstream.closed:
            # Thoát giữa trận: ngắt upstream của người này, game server tự xử thua và
            # gửi game_over cho người còn lại; run_match dọn Pod khi trận xong.
            log.info("%r thoát giữa trận", client.name)
            await client.upstream.close()
    return ws


async def on_startup(app):
    app["lobby"].http = aiohttp.ClientSession()


async def on_cleanup(app):
    lobby = app["lobby"]
    tasks = list(lobby.matches)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)   # để finally xoá Pod
    await lobby.http.close()


def create_app():
    app = web.Application()
    lobby = Lobby()
    app["lobby"] = lobby
    metrics.QUEUE_LENGTH.set_function(lambda: len(lobby.waiting))
    app.router.add_get("/", index)
    app.router.add_get("/healthz", healthz)
    app.router.add_get("/metrics", metrics_handler)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/static", BASE_DIR / "static")
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


def _tolerate_unencodable_output():
    """Windows + pipe dùng codepage hệ thống: log tiếng Việt không mã hoá được sẽ ném lỗi."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def main():
    _tolerate_unencodable_output()
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(),
                        format="%(asctime)s %(levelname)s %(message)s")
    if DEV_GAME_URL:
        log.info("chế độ DEV: nối thẳng tới %s, không dùng Kubernetes", DEV_GAME_URL)
    web.run_app(create_app(), host="0.0.0.0", port=PORT, print=None,
                access_log_class=AccessLogger)


if __name__ == "__main__":
    main()
