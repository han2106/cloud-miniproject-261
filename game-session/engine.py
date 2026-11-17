import random

WIDTH = 20
HEIGHT = 20
INITIAL_LENGTH = 3
DEFAULT_MAX_TICKS = 1500

DIRS = {
    "UP": (0, -1),
    "DOWN": (0, 1),
    "LEFT": (-1, 0),
    "RIGHT": (1, 0),
}
OPPOSITE = {"UP": "DOWN", "DOWN": "UP", "LEFT": "RIGHT", "RIGHT": "LEFT"}


class SnakeGame:
    def __init__(self, width=WIDTH, height=HEIGHT, seed=None,
                 max_ticks=DEFAULT_MAX_TICKS):
        self.width = width
        self.height = height
        self.max_ticks = max_ticks
        self.rng = random.Random(seed)
        self.reset()

    # ------------------------------------------------------------------ setup
    def reset(self):
        w, h = self.width, self.height
        y0 = h // 2 - 1
        # P0 ở bên trái hướng sang phải; P1 đối xứng tâm (xoay 180°) nên công bằng
        p0 = [(INITIAL_LENGTH + 1 - i, y0) for i in range(INITIAL_LENGTH)]
        p1 = [(w - 1 - x, h - 1 - y) for (x, y) in p0]

        self.snakes = [p0, p1]
        self.direction = ["RIGHT", "LEFT"]   # hướng đã áp dụng ở tick trước
        self.pending = [None, None]          # hướng chờ áp dụng ở tick tới
        self.scores = [0, 0]
        self.tick_count = 0
        self.over = False
        self.winner = None                   # 0 | 1 | None (hoà)
        self.reason = None
        self.crashed = [False, False]
        self.food = None
        self._spawn_food()

    def _free_cells(self):
        taken = set(self.snakes[0]) | set(self.snakes[1])
        return [(x, y)
                for x in range(self.width)
                for y in range(self.height)
                if (x, y) not in taken]

    def _spawn_food(self):
        free = self._free_cells()
        self.food = self.rng.choice(free) if free else None

    # ------------------------------------------------------------------ input
    def set_direction(self, player, direction):
        if self.over or player not in (0, 1):
            return False
        direction = str(direction).upper()
        if direction not in DIRS:
            return False
        current = self.direction[player]
        if direction == current or direction == OPPOSITE[current]:
            return False
        if self.pending[player] is not None:
            return False
        self.pending[player] = direction
        return True

    # ------------------------------------------------------------------- tick
    def tick(self):
        if self.over:
            return self.get_state()

        self.tick_count += 1

        for p in (0, 1):
            if self.pending[p] is not None:
                self.direction[p] = self.pending[p]
                self.pending[p] = None

        # Tính đầu mới và thân mới (giả định cả hai cùng di chuyển đồng thời)
        new_heads, grew, new_snakes = [], [], []
        for p in (0, 1):
            dx, dy = DIRS[self.direction[p]]
            hx, hy = self.snakes[p][0]
            head = (hx + dx, hy + dy)
            ate = head == self.food
            body = self.snakes[p] if ate else self.snakes[p][:-1]  # ăn thì giữ đuôi
            new_heads.append(head)
            grew.append(ate)
            new_snakes.append([head] + body)

        # Kiểm tra va chạm trên trạng thái SAU khi di chuyển
        # (nên đi vào ô đuôi vừa rời đi là hợp lệ)
        reasons = [None, None]
        if new_heads[0] == new_heads[1]:
            reasons = ["head_on", "head_on"]
        else:
            for p in (0, 1):
                hx, hy = new_heads[p]
                if not (0 <= hx < self.width and 0 <= hy < self.height):
                    reasons[p] = "wall"
                elif new_heads[p] in new_snakes[p][1:]:
                    reasons[p] = "self"
                elif new_heads[p] in new_snakes[1 - p][1:]:
                    reasons[p] = "opponent"

        ate_food = False
        for p in (0, 1):
            if reasons[p]:
                self.crashed[p] = True      # rắn chết giữ nguyên vị trí cũ để vẫn vẽ được
            else:
                self.snakes[p] = new_snakes[p]
                if grew[p]:
                    self.scores[p] += 1
                    ate_food = True
        if ate_food:
            self._spawn_food()

        if self.crashed[0] and self.crashed[1]:
            self._finish(None, "head_on" if new_heads[0] == new_heads[1]
                         else "both_crashed")
        elif self.crashed[0]:
            self._finish(1, reasons[0])
        elif self.crashed[1]:
            self._finish(0, reasons[1])
        elif self.tick_count >= self.max_ticks:
            if self.scores[0] > self.scores[1]:
                self._finish(0, "timeout")
            elif self.scores[1] > self.scores[0]:
                self._finish(1, "timeout")
            else:
                self._finish(None, "timeout")

        return self.get_state()

    def forfeit(self, player):
        """Người chơi `player` bỏ cuộc/ngắt kết nối -> đối thủ thắng."""
        if self.over:
            return
        self._finish(1 - player, "disconnect")

    def _finish(self, winner, reason):
        self.over = True
        self.winner = winner
        self.reason = reason

    # ------------------------------------------------------------------ state
    def get_state(self):
        """Trạng thái dạng dict, serialize được bằng json.dumps."""
        return {
            "tick": self.tick_count,
            "width": self.width,
            "height": self.height,
            "snakes": [[list(c) for c in s] for s in self.snakes],
            "food": list(self.food) if self.food else None,
            "scores": list(self.scores),
            "directions": list(self.direction),
            "alive": [not c for c in self.crashed],
            "over": self.over,
            "winner": self.winner,
            "reason": self.reason,
        }