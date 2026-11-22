import logging, os, sys, time
from kubernetes import client, config, watch
from kubernetes.client.rest import ApiException

log = logging.getLogger("k8s_manager")
NAMESPACE = os.getenv("POD_NAMESPACE", "game-platform")
GAME_IMAGE = os.getenv("GAME_IMAGE", "game-session:v1")
GAME_PORT = int(os.getenv("GAME_PORT", "8765"))
WAIT_TIMEOUT = os.getenv("GAME_WAIT_TIMEOUT", "60")
TICK_MS = os.getenv("GAME_TICK_MS", "130")
CPU_REQ, CPU_LIM = os.getenv("GAME_CPU_REQUEST", "50m"), os.getenv("GAME_CPU_LIMIT", "250m")
MEM_REQ, MEM_LIM = os.getenv("GAME_MEM_REQUEST", "64Mi"), os.getenv("GAME_MEM_LIMIT", "128Mi")
READY_TIMEOUT = int(os.getenv("GAME_READY_TIMEOUT", "30"))
MAX_LIFETIME = int(os.getenv("GAME_MAX_LIFETIME", "600"))
LABELS = {"app": "game-session", "app.kubernetes.io/managed-by": "lobby"}


class CapacityError(Exception):
    """Hết ResourceQuota -> lobby báo 'server đầy, vui lòng chờ'."""


try:
    config.load_incluster_config()      # chạy trong Pod: dùng token của ServiceAccount
except config.ConfigException:
    config.load_kube_config()           # chạy trên laptop: dùng ~/.kube/config
v1 = client.CoreV1Api()


def _name(match_id):
    return f"match-{match_id}"


def build_pod(match_id):
    c = client.V1Container(
        name="game", image=GAME_IMAGE, image_pull_policy="IfNotPresent",
        ports=[client.V1ContainerPort(container_port=GAME_PORT, name="ws")],
        env=[client.V1EnvVar(name=k, value=str(v)) for k, v in {
            "MATCH_ID": match_id, "PORT": GAME_PORT,
            "WAIT_TIMEOUT": WAIT_TIMEOUT, "TICK_MS": TICK_MS}.items()],
        resources=client.V1ResourceRequirements(
            requests={"cpu": CPU_REQ, "memory": MEM_REQ},
            limits={"cpu": CPU_LIM, "memory": MEM_LIM}),
        readiness_probe=client.V1Probe(
            tcp_socket=client.V1TCPSocketAction(port=GAME_PORT),
            period_seconds=1, failure_threshold=3),
        security_context=client.V1SecurityContext(
            run_as_non_root=True, allow_privilege_escalation=False,
            read_only_root_filesystem=True, capabilities=client.V1Capabilities(drop=["ALL"])))
    return client.V1Pod(
        metadata=client.V1ObjectMeta(name=_name(match_id), labels={**LABELS, "match-id": match_id}),
        spec=client.V1PodSpec(
            containers=[c], restart_policy="Never",
            active_deadline_seconds=MAX_LIFETIME,      # lưới an toàn: K8s tự kill nếu treo
            termination_grace_period_seconds=5,
            automount_service_account_token=False, enable_service_links=False))


def build_service(match_id, pod):
    return client.V1Service(
        metadata=client.V1ObjectMeta(
            name=_name(match_id), labels={**LABELS, "match-id": match_id},
            # Service "thuộc về" Pod -> xoá Pod thì Garbage Collector tự xoá Service
            owner_references=[client.V1OwnerReference(
                api_version="v1", kind="Pod", name=pod.metadata.name, uid=pod.metadata.uid)]),
        spec=client.V1ServiceSpec(
            type="ClusterIP", selector={"app": "game-session", "match-id": match_id},
            ports=[client.V1ServicePort(port=GAME_PORT, target_port=GAME_PORT, name="ws")]))


def _wait_ready(name, timeout):
    w = watch.Watch()
    for ev in w.stream(v1.list_namespaced_pod, NAMESPACE,
                       field_selector=f"metadata.name={name}", timeout_seconds=timeout):
        pod = ev["object"]
        if pod.status.phase in ("Failed", "Succeeded"):
            w.stop(); raise RuntimeError(f"{name} kết thúc sớm: {pod.status.phase}")
        if any(c.type == "Ready" and c.status == "True" for c in pod.status.conditions or []):
            w.stop(); return
    raise TimeoutError(f"{name} không Ready sau {timeout}s")


def create_match(match_id):
    t0 = time.monotonic()
    try:
        pod = v1.create_namespaced_pod(NAMESPACE, build_pod(match_id))
    except ApiException as e:
        if e.status == 403 and "exceeded quota" in (e.body or ""):
            raise CapacityError("Đã đạt số trận tối đa") from e
        raise
    try:
        v1.create_namespaced_service(NAMESPACE, build_service(match_id, pod))
        _wait_ready(pod.metadata.name, READY_TIMEOUT)
    except Exception:
        delete_match(match_id)          # không để lại rác nếu tạo dở
        raise
    log.info("match %s ready sau %.2fs", match_id, time.monotonic() - t0)   # = cold start
    return f"ws://{_name(match_id)}.{NAMESPACE}.svc.cluster.local:{GAME_PORT}"


def delete_match(match_id):
    try:
        v1.delete_namespaced_pod(_name(match_id), NAMESPACE, grace_period_seconds=5)
    except ApiException as e:
        if e.status != 404:
            raise


def list_matches():
    return [(p.metadata.name, p.status.phase) for p in
            v1.list_namespaced_pod(NAMESPACE, label_selector="app=game-session").items]


if __name__ == "__main__":
    logging.basicConfig(level="INFO")
    cmd, *args = sys.argv[1:] or ["list"]
    if cmd == "create":   print(create_match(args[0]))
    elif cmd == "delete": delete_match(args[0])
    else:                 [print(*r) for r in list_matches()]