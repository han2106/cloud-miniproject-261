"""Prometheus metrics của Lobby, phục vụ ở GET /metrics.

Prometheus (helm/.../templates/monitoring.yaml) scrape endpoint này mỗi 5s,
Grafana vẽ dashboard "Snake Lobby" từ các metric dưới đây.
"""

from prometheus_client import (CONTENT_TYPE_LATEST, Counter, Gauge, Histogram,
                               disable_created_metrics, generate_latest)

disable_created_metrics()   # bỏ các series *_created, dashboard không dùng tới

# Thời gian tạo trận: gọi create_match() -> Pod Ready (chính là cold start của một trận).
MATCH_CREATE_SECONDS = Histogram(
    "lobby_match_create_seconds",
    "Time from create_match() call until the game Pod is Ready",
    buckets=(0.5, 1, 1.5, 2, 2.5, 3, 4, 5, 7.5, 10, 15, 30),
)

# Thời gian người chơi chờ: vào hàng chờ -> trận bắt đầu (gồm cả chờ đối thủ và tạo Pod).
TIME_TO_START_SECONDS = Histogram(
    "lobby_time_to_start_seconds",
    "Time from joining the queue until the match starts",
    buckets=(0.5, 1, 2, 3, 4, 5, 7.5, 10, 15, 30, 60, 120),
)

MATCHES_TOTAL = Counter(
    "lobby_matches_total",
    "Matches handled by the Lobby, by outcome",
    ["outcome"],   # finished | aborted | server_full | failed | cancelled | interrupted
)

ACTIVE_MATCHES = Gauge("lobby_active_matches", "Matches currently being created or played")
PLAYERS_CONNECTED = Gauge("lobby_players_connected", "WebSocket clients connected to the Lobby")
QUEUE_LENGTH = Gauge("lobby_queue_length", "Players waiting in the matchmaking queue")

OUTCOMES = ("finished", "aborted", "server_full", "failed", "cancelled", "interrupted")
for _o in OUTCOMES:            # cho các series xuất hiện ngay với giá trị 0
    MATCHES_TOTAL.labels(outcome=_o)


def render():
    """(body, content_type) cho response của /metrics."""
    return generate_latest(), CONTENT_TYPE_LATEST
