import json
import random
import unittest

from engine import SnakeGame, DIRS

FAR1 = [(15, 15), (16, 15), (17, 15)]   # P1 đứng xa, đi sang trái, không ảnh hưởng test


def make_game(s0, d0, s1=None, d1="LEFT", food=None, **kw):
    g = SnakeGame(seed=1, **kw)
    g.snakes = [list(s0), list(s1 if s1 is not None else FAR1)]
    g.direction = [d0, d1]
    g.food = food
    return g


class TestSetup(unittest.TestCase):
    def test_initial_state(self):
        g = SnakeGame(seed=1)
        s = g.get_state()
        self.assertEqual(len(s["snakes"][0]), 3)
        self.assertEqual(len(s["snakes"][1]), 3)
        self.assertEqual(s["snakes"][0][0], [4, 9])
        self.assertEqual(s["snakes"][1][0], [15, 10])
        self.assertFalse(s["over"])
        self.assertEqual(s["scores"], [0, 0])
        all_cells = s["snakes"][0] + s["snakes"][1]
        self.assertEqual(len(all_cells), len({tuple(c) for c in all_cells}))
        self.assertNotIn(s["food"], all_cells)

    def test_start_is_point_symmetric(self):
        g = SnakeGame()
        for (x0, y0), (x1, y1) in zip(g.snakes[0], g.snakes[1]):
            self.assertEqual((x1, y1), (19 - x0, 19 - y0))

    def test_state_is_json_serializable(self):
        json.dumps(SnakeGame(seed=3).get_state())

    def test_seed_is_deterministic(self):
        self.assertEqual(SnakeGame(seed=7).food, SnakeGame(seed=7).food)


class TestMovement(unittest.TestCase):
    def test_moves_one_cell_per_tick_keeps_length(self):
        g = SnakeGame(seed=1)
        g.tick()
        self.assertEqual(g.snakes[0], [(5, 9), (4, 9), (3, 9)])
        self.assertEqual(g.snakes[1], [(14, 10), (15, 10), (16, 10)])

    def test_eating_food_grows_and_scores(self):
        g = make_game([(4, 9), (3, 9), (2, 9)], "RIGHT", food=(5, 9))
        g.tick()
        self.assertEqual(len(g.snakes[0]), 4)
        self.assertEqual(g.snakes[0][0], (5, 9))
        self.assertEqual(g.scores, [1, 0])
        self.assertIsNotNone(g.food)
        self.assertNotEqual(g.food, (5, 9))
        self.assertNotIn(g.food, g.snakes[0] + g.snakes[1])

    def test_food_never_spawns_on_snakes(self):
        for seed in range(200):
            g = SnakeGame(seed=seed)
            self.assertNotIn(g.food, g.snakes[0] + g.snakes[1])


class TestInput(unittest.TestCase):
    def test_reverse_180_rejected(self):
        g = SnakeGame(seed=1)
        self.assertFalse(g.set_direction(0, "LEFT"))
        g.tick()
        self.assertFalse(g.crashed[0])
        self.assertEqual(g.direction[0], "RIGHT")

    def test_one_change_per_tick_prevents_double_input_suicide(self):
        g = SnakeGame(seed=1)                       # P0 đang đi RIGHT, đầu (4,9)
        self.assertTrue(g.set_direction(0, "UP"))
        self.assertFalse(g.set_direction(0, "DOWN"))  # sẽ là quay đầu so với UP
        g.tick()
        self.assertEqual(g.snakes[0][0], (4, 8))
        self.assertFalse(g.crashed[0])

    def test_next_tick_accepts_new_change(self):
        g = SnakeGame(seed=1)
        g.set_direction(0, "UP")
        g.tick()
        self.assertTrue(g.set_direction(0, "LEFT"))

    def test_same_direction_does_not_consume_slot(self):
        g = SnakeGame(seed=1)
        self.assertFalse(g.set_direction(0, "RIGHT"))
        self.assertTrue(g.set_direction(0, "UP"))

    def test_invalid_input_ignored(self):
        g = SnakeGame(seed=1)
        self.assertFalse(g.set_direction(0, "DIAGONAL"))
        self.assertFalse(g.set_direction(5, "UP"))
        self.assertTrue(g.set_direction(0, "up"))   # không phân biệt hoa/thường


class TestCollisions(unittest.TestCase):
    def test_wall(self):
        g = make_game([(0, 5), (1, 5), (2, 5)], "LEFT")
        g.tick()
        self.assertTrue(g.over)
        self.assertEqual(g.winner, 1)
        self.assertEqual(g.reason, "wall")
        self.assertEqual(g.snakes[0][0], (0, 5))    # giữ nguyên vị trí, vẫn nằm trong lưới

    def test_self_collision(self):
        g = make_game([(5, 5), (5, 6), (4, 6), (4, 5), (4, 4)], "UP")
        g.set_direction(0, "LEFT")                  # đi vào (4,5) là thân mình
        g.tick()
        self.assertTrue(g.over)
        self.assertEqual(g.winner, 1)
        self.assertEqual(g.reason, "self")

    def test_hit_opponent_body(self):
        g = make_game([(5, 5), (4, 5), (3, 5)], "RIGHT",
                      s1=[(6, 3), (6, 4), (6, 5), (6, 6)], d1="UP")
        g.tick()
        self.assertTrue(g.over)
        self.assertEqual(g.winner, 1)
        self.assertEqual(g.reason, "opponent")

    def test_head_on_is_draw(self):
        g = make_game([(5, 5), (4, 5), (3, 5)], "RIGHT",
                      s1=[(7, 5), (8, 5), (9, 5)], d1="LEFT")
        g.tick()
        self.assertTrue(g.over)
        self.assertIsNone(g.winner)
        self.assertEqual(g.reason, "head_on")

    def test_head_swap_is_draw(self):
        g = make_game([(5, 5), (4, 5), (3, 5)], "RIGHT",
                      s1=[(6, 5), (7, 5), (8, 5)], d1="LEFT")
        g.tick()
        self.assertTrue(g.over)
        self.assertIsNone(g.winner)
        self.assertEqual(g.reason, "both_crashed")

    def test_moving_into_vacated_tail_is_safe(self):
        g = make_game([(5, 5), (5, 6), (4, 6), (4, 5)], "UP")
        g.set_direction(0, "LEFT")                  # (4,5) là đuôi, đuôi sẽ rời đi
        g.tick()
        self.assertFalse(g.over)
        self.assertEqual(g.snakes[0][0], (4, 5))


class TestEnding(unittest.TestCase):
    def test_tick_after_game_over_is_noop(self):
        g = make_game([(0, 5), (1, 5), (2, 5)], "LEFT")
        g.tick()
        n = g.tick_count
        g.tick()
        self.assertEqual(g.tick_count, n)

    def test_forfeit(self):
        g = SnakeGame(seed=1)
        g.forfeit(0)
        self.assertTrue(g.over)
        self.assertEqual(g.winner, 1)
        self.assertEqual(g.reason, "disconnect")

    def test_timeout_higher_score_wins(self):
        g = SnakeGame(seed=1, max_ticks=3)
        g.scores = [1, 0]
        for _ in range(3):
            g.tick()
        self.assertTrue(g.over)
        self.assertEqual(g.winner, 0)
        self.assertEqual(g.reason, "timeout")

    def test_timeout_tie_is_draw(self):
        g = SnakeGame(seed=1, max_ticks=3)
        for _ in range(3):
            g.tick()
        self.assertTrue(g.over)
        self.assertIsNone(g.winner)
        self.assertEqual(g.reason, "timeout")

    def test_reset_restores_initial_state(self):
        g = make_game([(0, 5), (1, 5), (2, 5)], "LEFT")
        g.tick()
        g.reset()
        self.assertFalse(g.over)
        self.assertEqual(g.tick_count, 0)
        self.assertEqual(g.snakes[0][0], (4, 9))


class TestRandomPlay(unittest.TestCase):
    def test_random_games_always_terminate_and_stay_consistent(self):
        rnd = random.Random(0)
        for seed in range(100):
            g = SnakeGame(seed=seed, max_ticks=500)
            while not g.over:
                for p in (0, 1):
                    if rnd.random() < 0.3:
                        g.set_direction(p, rnd.choice(list(DIRS)))
                g.tick()
                for s in g.snakes:
                    for (x, y) in s:
                        self.assertTrue(0 <= x < g.width and 0 <= y < g.height)
                if g.food:
                    self.assertNotIn(g.food, g.snakes[0] + g.snakes[1])
            self.assertIsNotNone(g.reason)


if __name__ == "__main__":
    unittest.main()