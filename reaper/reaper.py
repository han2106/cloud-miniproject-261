"""Reaper: chạy 1 lần rồi thoát; CronJob gọi mỗi phút.
Một control loop mini: so trạng thái thực với trạng thái mong muốn rồi dọn phần thừa."""
import datetime as dt, logging, os
from kubernetes import client, config

NS = os.getenv("POD_NAMESPACE", "game-platform")
MAX_AGE = int(os.getenv("MAX_AGE_SECONDS", "900"))
FINISHED_GRACE = int(os.getenv("FINISHED_GRACE_SECONDS", "60"))   # chừa thời gian xem log
DRY_RUN = os.getenv("DRY_RUN", "false").lower() == "true"
SELECTOR = "app=game-session"
log = logging.getLogger("reaper")


def finished_at(pod):
    for cs in pod.status.container_statuses or []:
        if cs.state and cs.state.terminated:
            return cs.state.terminated.finished_at
    return None


def should_reap(pod, now):
    if pod.status.phase in ("Succeeded", "Failed"):
        end = finished_at(pod) or pod.metadata.creation_timestamp
        if (now - end).total_seconds() >= FINISHED_GRACE:
            return f"finished ({pod.status.phase})"
    age = (now - pod.metadata.creation_timestamp).total_seconds()
    if age >= MAX_AGE:
        return f"too old ({int(age)}s)"
    return None


def main():
    try:
        config.load_incluster_config()
    except config.ConfigException:
        config.load_kube_config()
    v1 = client.CoreV1Api()
    now = dt.datetime.now(dt.timezone.utc)
    pods = v1.list_namespaced_pod(NS, label_selector=SELECTOR).items
    pod_names = {p.metadata.name for p in pods}
    n = 0
    for pod in pods:
        reason = should_reap(pod, now)
        if reason:
            log.info("reap pod %s: %s", pod.metadata.name, reason)
            n += 1
            if not DRY_RUN:
                v1.delete_namespaced_pod(pod.metadata.name, NS)
    for svc in v1.list_namespaced_service(NS, label_selector=SELECTOR).items:
        if svc.metadata.name not in pod_names:
            log.info("reap orphan service %s", svc.metadata.name)
            n += 1
            if not DRY_RUN:
                v1.delete_namespaced_service(svc.metadata.name, NS)
    log.info("done: scanned %d pods, reaped %d objects", len(pods), n)


if __name__ == "__main__":
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(message)s")
    main()