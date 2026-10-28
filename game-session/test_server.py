"""Integration test cho game_server.py: chạy Session trong cùng process, nối bằng WebSocket thật."""

import asyncio
import json
import unittest
from unittest import mock

import websockets
from websockets import serve
from websockets.exceptions import ConnectionClosedOK

import test_bot_client
from engine import SnakeGame
from game_server import Config, Session, EXIT_OK, EXIT_WAIT_TIMEOUT
from test_bot_client import play


def make_cfg(**kw):
    base = dict(host="127.0.0.1", port=0, match_id="test", wait_timeout=5.0,
                join_timeout=1.0, tick_ms=5, countdown=0, max_ticks=300)
    base.update(kw)
    return Config(**base)


class ServerTestCase(unittest.IsolatedAsyncioTestCase):
    async def start(self, **kw):
        self.session = Session(make_cfg(**kw))
        self.server = await serve(self.session.handler, "127.0.0.1", 0, max_size=4096)
        self.port = self.server.sockets[0].getsockname()[1]
        self.url = f"ws://127.0.0.1:{self.port}"
        self.run_task = asyncio.create_task(self.session.run())
        self.clients = []

    async def asyncTearDown(self):
        for ws in getattr(self, "clients", []):
            await ws.close()
        if hasattr(self, "run_task"):
            self.run_task.cancel()
            await asyncio.gather(self.run_task, return_exceptions=True)
        if hasattr(self, "server"):
            self.server.close()
            await self.server.wait_closed()

    async def client(self, name="X", join=True):
        ws = await websockets.connect(self.url)
        self.clients.append(ws)
        if join:
            await ws.send(json.dumps({"type": "join", "name": name}))
        return ws

    async def recv_until(self, ws, kind, timeout=5.0):
        async def loop():
            while True:
                msg = json.loads(await ws.recv())
                if msg["type"] == kind:
                    return msg
        return await asyncio.wait_for(loop(), timeout)


class TestMatchFlow(ServerTestCase):
    async def test_two_bots_play_full_match(self):
        await self.start()
        a, b = await asyncio.wait_for(
            asyncio.gather(play(self.url, "A"), play(self.url, "B")), 20)
        self.assertEqual(a["type"], "game_over")
        self.assertEqual({a["you"], b["you"]}, {0, 1})
        self.assertEqual(a["winner"], b["winner"])
        self.assertEqual(a["reason"], b["reason"])
        self.assertIn(a["reason"], {"wall", "self", "opponent", "head_on",
                                    "both_crashed", "timeout"})
        await asyncio.wait_for(self.run_task, 5)
        self.assertEqual(self.session.exit_code, EXIT_OK)
        self.assertEqual(self.session.phase, "finished")

    async def test_start_message_assigns_slots_and_names(self):
        await self.start(tick_ms=50)
        a = await self.client("Alice")
        w = await self.recv_until(a, "waiting")
        self.assertEqual(w["players"], 1)
        b = await self.client("Bob")
        sa = await self.recv_until(a, "start")
        sb = await self.recv_until(b, "start")
        self.assertEqual((sa["you"], sb["you"]), (0, 1))
        self.assertEqual(sa["names"], ["Alice", "Bob"])
        self.assertEqual(sa["match_id"], "test")
        self.assertEqual((sa["width"], sa["height"]), (20, 20))

    async def test_input_changes_direction(self):
        await self.start(tick_ms=50)
        a = await self.client("A")
        b = await self.client("B")
        await self.recv_until(a, "start")
        await a.send(json.dumps({"type": "input", "dir": "UP"}))

        async def wait_up():
            while True:
                st = await self.recv_until(a, "state")
                if st["directions"][0] == "UP":
                    return st
        st = await asyncio.wait_for(wait_up(), 5)
        self.assertEqual(st["snakes"][0][0][1], 8)   # đầu P0 từ y=9 lên y=8
        self.assertEqual(st["directions"][1], "LEFT")   # P1 không bị ảnh hưởng

    async def test_countdown_messages_sent(self):
        await self.start(countdown=1, tick_ms=20)
        a = await self.client("A")
        await self.client("B")
        c = await self.recv_until(a, "countdown", timeout=3)
        self.assertEqual(c["value"], 1)


class TestDisconnects(ServerTestCase):
    async def test_disconnect_during_play_forfeits(self):
        await self.start(tick_ms=30)
        a = await self.client("A")
        b = await self.client("B")
        await self.recv_until(a, "start")
        await self.recv_until(b, "start")
        await a.close()
        over = await self.recv_until(b, "game_over")
        self.assertEqual(over["winner"], 1)
        self.assertEqual(over["reason"], "disconnect")
        await asyncio.wait_for(self.run_task, 5)
        self.assertEqual(self.session.exit_code, EXIT_OK)

    async def test_disconnect_during_countdown_forfeits(self):
        await self.start(countdown=2, tick_ms=30)
        a = await self.client("A")
        b = await self.client("B")
        await self.recv_until(b, "start")
        await b.close()
        over = await self.recv_until(a, "game_over", timeout=6)
        self.assertEqual(over["winner"], 0)
        self.assertEqual(over["reason"], "disconnect")

    async def test_leaving_while_waiting_frees_the_slot(self):
        await self.start(tick_ms=50)
        a = await self.client("A")
        await self.recv_until(a, "waiting")
        await a.close()
        await asyncio.sleep(0.1)
        self.assertEqual(self.session.players, [])
        b = await self.client("B")
        c = await self.client("C")
        sb = await self.recv_until(b, "start")
        sc = await self.recv_until(c, "start")
        self.assertEqual((sb["you"], sc["you"]), (0, 1))
        self.assertEqual(sb["names"], ["B", "C"])


class TestRejections(ServerTestCase):
    async def test_wait_timeout_exits_with_code_2(self):
        await self.start(wait_timeout=0.3)
        a = await self.client("A")
        err = await self.recv_until(a, "error")
        self.assertEqual(err["code"], "wait_timeout")
        await asyncio.wait_for(self.run_task, 3)
        self.assertEqual(self.session.exit_code, EXIT_WAIT_TIMEOUT)

    async def test_wait_timeout_with_nobody(self):
        await self.start(wait_timeout=0.2)
        await asyncio.wait_for(self.run_task, 3)
        self.assertEqual(self.session.exit_code, EXIT_WAIT_TIMEOUT)

    async def test_third_client_rejected(self):
        await self.start(tick_ms=50)
        await self.client("A")
        await self.client("B")
        c = await self.client("C")
        err = await self.recv_until(c, "error")
        self.assertEqual(err["code"], "match_full")

    async def test_bad_first_message_rejected_and_not_counted(self):
        await self.start()
        ws = await self.client(join=False)
        await ws.send("xin chao")
        err = await self.recv_until(ws, "error")
        self.assertEqual(err["code"], "bad_join")
        self.assertEqual(self.session.players, [])

    async def test_non_join_first_message_rejected(self):
        await self.start()
        ws = await self.client(join=False)
        await ws.send(json.dumps({"type": "input", "dir": "UP"}))
        err = await self.recv_until(ws, "error")
        self.assertEqual(err["code"], "bad_join")

    async def test_join_timeout(self):
        await self.start(join_timeout=0.2)
        ws = await self.client(join=False)
        err = await self.recv_until(ws, "error")
        self.assertEqual(err["code"], "join_timeout")

    async def test_garbage_and_oversized_input_do_not_crash_server(self):
        await self.start(tick_ms=30)
        a = await self.client("A")
        b = await self.client("B")
        await self.recv_until(a, "start")
        await a.send("không phải json")
        await a.send(json.dumps([1, 2, 3]))
        await a.send(json.dumps({"type": "input", "dir": "SIDEWAYS"}))
        await b.send("x" * 10000)   # vượt max_size -> server đóng kết nối của b -> b bị xử thua
        over = await self.recv_until(a, "game_over", timeout=10)
        self.assertIn(over["reason"], {"disconnect", "wall", "self", "opponent",
                                       "head_on", "both_crashed", "timeout"})


class FakeWS:
    """Kết nối giả: input gửi đi từ lần thứ 2 trở đi bị báo 'đã đóng', nhưng các
    message còn trong hàng đợi (kể cả game_over) vẫn đọc được - đúng như khi bot
    xử lý chậm hơn server."""

    def __init__(self, messages):
        self.messages = messages
        self.sent = []

    async def send(self, data):
        self.sent.append(data)
        if len(self.sent) > 1:   # sent[0] là join
            raise ConnectionClosedOK(None, None)

    async def _gen(self):
        for m in self.messages:
            yield json.dumps(m)

    def __aiter__(self):
        return self._gen()

    async def close(self):
        pass


class TestBotRobustness(unittest.IsolatedAsyncioTestCase):
    async def test_bot_survives_send_on_closed_connection_and_reads_game_over(self):
        g = SnakeGame(seed=1)
        g.snakes[0] = [(19, 5), (18, 5), (17, 5)]   # đang đâm vào tường phải -> bot phải rẽ
        stale = {"type": "state", **g.get_state()}
        over = {"type": "game_over", "winner": 1, "reason": "wall",
                "scores": [0, 0], "names": ["a", "b"], "ticks": 7}
        ws = FakeWS([{"type": "start", "you": 0, "names": ["a", "b"]}, stale, stale, over])

        async def fake_connect(url, retry_seconds):
            return ws

        with mock.patch.object(test_bot_client, "connect_with_retry", fake_connect):
            result = await test_bot_client.play("ws://x", "Bot", verbose=False)
        self.assertEqual(result["reason"], "wall")
        self.assertEqual(result["you"], 0)
        self.assertEqual(test_bot_client.outcome_of(result), "LOSE")
        self.assertGreaterEqual(len(ws.sent), 2)   # đã thử gửi input và bị từ chối


class TestBotLogic(unittest.TestCase):
    def state(self, s0, d0, s1=None, d1="LEFT", food=None):
        g = SnakeGame(seed=1)
        g.snakes = [list(s0), list(s1 or [(15, 15), (16, 15), (17, 15)])]
        g.direction = [d0, d1]
        g.food = food
        return g.get_state()

    def test_turns_away_from_wall(self):
        st = self.state([(19, 5), (18, 5), (17, 5)], "RIGHT")
        self.assertIn(test_bot_client.choose_move(st, 0), {"UP", "DOWN"})

    def test_never_reverses(self):
        st = self.state([(5, 5), (4, 5), (3, 5)], "RIGHT", food=(0, 5))
        self.assertNotEqual(test_bot_client.choose_move(st, 0), "LEFT")

    def test_heads_for_food(self):
        st = self.state([(5, 5), (4, 5), (3, 5)], "RIGHT", food=(5, 1))
        self.assertEqual(test_bot_client.choose_move(st, 0), "UP")

    def test_avoids_opponent_body(self):
        # phía trước (6,5) là thân đối thủ; mồi ở bên phải để bot bị cám dỗ đi thẳng
        st = self.state([(5, 5), (4, 5), (3, 5)], "RIGHT",
                        s1=[(6, 3), (6, 4), (6, 5), (6, 6)], d1="UP", food=(8, 5))
        self.assertIn(test_bot_client.choose_move(st, 0), {"UP", "DOWN"})

    def test_prefers_open_space_over_dead_end(self):
        # ngõ cụt bên dưới: chỉ 1 ô trống, bên trên là cả sân
        body = [(5, 5), (4, 5), (3, 5)]
        wall = [(5, 7), (4, 7), (6, 7), (4, 6), (6, 6)]   # chặn quanh ô (5,6)
        st = self.state(body, "RIGHT", s1=wall + [(15, 15)], food=(5, 6))
        self.assertNotEqual(test_bot_client.choose_move(st, 0), "DOWN")


if __name__ == "__main__":
    unittest.main()