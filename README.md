# Dynamic Game Sessions on Kubernetes

A 1v1 Snake game where **every match gets its own Pod**. When two players are matched, the Lobby creates a Pod for that match through the Kubernetes API. When the match ends, the Pod is deleted. Nothing runs when nobody plays.

Mini-project for *Cloud Computing* (HCMUT, semester 261). The idea is a simplified version of [Agones](https://agones.dev/) / Azure PlayFab, built from Kubernetes primitives.

![Architecture](docs/architecture.png)

## How it works

1. Players open `http://snake.local`. The **Ingress** forwards them to the **Lobby**, which keeps a matchmaking queue.
2. When two players are waiting, the Lobby calls the Kubernetes API (`lobby/k8s_manager.py`) to create a **Pod + Service** for the match and waits until the Pod is Ready (about 2–4 s on minikube).
3. The Lobby relays WebSocket traffic between the two browsers and the game Pod.
4. On `game_over` the Lobby deletes the Pod. The Service is owned by the Pod, so Kubernetes garbage-collects it.

Safety layers: a **Reaper CronJob** removes Pods left behind after a crash, a **ResourceQuota** caps total capacity (~33 matches), **NetworkPolicies** (Calico) only allow the Lobby to reach game Pods, and **Prometheus + Grafana** chart Lobby metrics. Everything is packaged as one **Helm chart**.

## Repository layout

| Path | What it is |
|---|---|
| `game-session/` | Snake engine + WebSocket game server. One process = one match, exits when the match ends (exit 0) or nobody joins (exit 2). Also a test bot. |
| `lobby/` | aiohttp Lobby: queue, WebSocket relay, web UI (`templates/`, `static/`), `k8s_manager.py` (creates/deletes match Pods), `/metrics`. |
| `reaper/` | CronJob that deletes finished or stuck match Pods and orphan Services. |
| `helm/game-platform-chart/` | The Helm chart (RBAC, Lobby, Ingress, Reaper, quota, network policies, monitoring). |
| `k8s/` | The same resources as plain YAML (reference only; `k8s/examples/` has a hand-made match Pod). |
| `tests/` | Smoke test, load test, cold-start measurement, chaos test. |
| `.github/workflows/ci.yml` | CI: Python tests, image builds, `helm lint`. |

## Quick start (Windows, minikube)

**Requirements:** Docker Desktop, [minikube](https://minikube.sigs.k8s.io/), kubectl, Helm 3, Python 3.12. About 8 GB free RAM.

```powershell
# 1. Cluster: Calico is needed for NetworkPolicy, ingress for snake.local
minikube start --driver=docker --cni=calico --cpus=4 --memory=6144
minikube addons enable ingress

# 2. Build the three images inside minikube
minikube image build -t game-session:v1 ./game-session
minikube image build -t lobby:v1 ./lobby
minikube image build -t reaper:v1 ./reaper

# 3. Install everything
helm install game-platform ./helm/game-platform-chart -n game-platform --create-namespace
kubectl rollout status deploy/lobby -n game-platform
```

4. Add `127.0.0.1 snake.local` to `C:\Windows\System32\drivers\etc\hosts` (edit as Administrator).
5. In an **Administrator** terminal run `minikube tunnel` and keep it open.
6. Open **http://snake.local** in two browser tabs and play. Watch the Pods come and go:

```powershell
kubectl get pods -n game-platform -w
```

> On Linux/macOS the steps are the same; the hosts file is `/etc/hosts`.

## Tests

```powershell
python -m venv .venv; .venv\Scripts\activate
pip install -r game-session/requirements.txt -r lobby/requirements.txt -r tests/requirements.txt
```

| Command | Needs cluster | What it checks |
|---|---|---|
| `python tests/smoke_local.py` | no | 2 bots → Lobby → game server → `game_over`, plus `/healthz` and `/metrics`. Runs in CI. |
| `python game-session/run_matches.py -n 20` | no | 20 matches in a row, one server process per match. |
| `python tests/measure_cold_start.py -n 10` | yes | Time from `create_match()` to Pod Ready: mean / p50 / p95. Add `--burst 10` for 10 at once. |
| `python tests/load_test.py --pairs 20 --ramp 10` | yes | 40 bots through `ws://snake.local/ws`: how many got a match, time-to-start, errors. |
| `python tests/chaos_test.py` | yes | Kill a game Pod, kill the Lobby, leave an orphan Pod; checks recovery and cleanup. |

Results are saved as CSV in `tests/results/` (git-ignored).

## Monitoring

```powershell
kubectl port-forward -n game-platform svc/grafana 3000:3000
```

Open http://localhost:3000 (no login, local demo only). The **Snake Lobby** dashboard shows active matches, players in queue, matches per minute by outcome, and match cold start p50/p95. Raw metrics: http://snake.local/metrics.

## Configuration

All settings are in `helm/game-platform-chart/values.yaml`. Examples:

```powershell
helm upgrade game-platform ./helm/game-platform-chart -n game-platform --set gameSession.tickMs=100
helm upgrade game-platform ./helm/game-platform-chart -n game-platform --set monitoring.enabled=false
helm uninstall game-platform -n game-platform
```

| Key | Default | Meaning |
|---|---|---|
| `gameSession.tickMs` | `130` | Game speed (ms per tick) |
| `gameSession.waitTimeout` | `60` | Seconds a match Pod waits for 2 players before exiting |
| `quota.limitsCpu` / `quota.pods` | `10` / `40` | Namespace capacity (~33 concurrent matches) |
| `reaper.schedule` | `*/1 * * * *` | How often leftovers are cleaned |
| `networkPolicy.enabled`, `monitoring.enabled`, `ingress.enabled` | `true` | Optional features |

`helm uninstall` does not delete running match Pods, because the Lobby creates them, not Helm. Remove leftovers with `kubectl delete pod -l app=game-session -n game-platform`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Pod stuck in `ErrImageNeverPull` / `ImagePullBackOff` | Build the image inside minikube (step 2). After code changes use a new tag, e.g. `lobby:v2`, and `--set lobby.image.tag=v2`. |
| `snake.local` does not open | `minikube tunnel` must be running in an Administrator terminal, and the hosts entry must exist. |
| `server_full` in the game | The quota is full. Raise `quota.limitsCpu` / `quota.pods`. |
| Vietnamese text looks broken in `kubectl logs` | Run `[Console]::OutputEncoding = [Text.Encoding]::UTF8` first. |

## Team

| Member | Role |
|---|---|
| Lê Cường | Game engine, WebSocket game server, Lobby and web UI |
| Hiếu Anh | Kubernetes infrastructure: images, RBAC, `k8s_manager`, Reaper, quota, network policies, Helm, CI |
| Minh Trí | Load and chaos testing, monitoring, report |

Git workflow: `main` is protected by review. Work on `<role>/<feature>` branches, open a PR, get one review, merge. Commit prefixes: `feat:`, `fix:`, `docs:`, `chore:`, `test:`.
