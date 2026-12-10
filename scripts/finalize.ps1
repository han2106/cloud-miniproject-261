# One-shot script: sync git, build images, deploy with Helm, run every test and save the results.
# Run from the repository root in a normal PowerShell window:
#     powershell -ExecutionPolicy Bypass -File scripts\finalize.ps1
# Results go to submission\results\ (ignored by git). Takes about 20-25 minutes.

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$NS = "game-platform"
$Out = Join-Path $Root "submission\results"
New-Item -ItemType Directory -Force $Out | Out-Null
$Summary = Join-Path $Out "00-summary.txt"
"Run started $(Get-Date -Format s)" | Out-File -Encoding utf8 $Summary

function Log($msg) {
    Write-Host "`n=== $msg" -ForegroundColor Cyan
    "=== $msg  [$(Get-Date -Format HH:mm:ss)]" | Out-File -Append -Encoding utf8 $Summary
}
function Note($msg) { Write-Host $msg -ForegroundColor Yellow; $msg | Out-File -Append -Encoding utf8 $Summary }

# Run a native command, show its output and save it to submission\results\<name>.txt
function Run($name, $exe, [string[]]$argv) {
    $file = Join-Path $Out "$name.txt"
    Write-Host "> $exe $($argv -join ' ')" -ForegroundColor DarkGray
    $lines = & $exe @argv 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    $lines | ForEach-Object { Write-Host $_ }
    $lines | Out-File -Encoding utf8 $file
    "$name -> exit $code" | Out-File -Append -Encoding utf8 $Summary
    return $code
}

function WaitNoMatchPods($timeout = 240) {
    $t0 = Get-Date
    while (((Get-Date) - $t0).TotalSeconds -lt $timeout) {
        $n = (kubectl get pods -n $NS -l app=game-session --no-headers 2>$null | Measure-Object).Count
        if ($n -eq 0) { return }
        Start-Sleep 3
    }
    Note "WARNING: match Pods still present after ${timeout}s"
}

function PortForward($svc, $ports) {
    return Start-Process kubectl -ArgumentList "port-forward -n $NS svc/$svc $ports" -WindowStyle Hidden -PassThru
}

function WaitHttp($url, $timeout = 60) {
    $t0 = Get-Date
    while (((Get-Date) - $t0).TotalSeconds -lt $timeout) {
        try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3 | Out-Null; return $true } catch { Start-Sleep 1 }
    }
    return $false
}

# ------------------------------------------------------------------ 1. git
Log "1. Git: move the new files onto a fresh branch from main"
git stash push -u -m "final-polish" | Out-Host
git fetch origin --prune | Out-Host
git checkout main | Out-Host
git pull --ff-only origin main | Out-Host
$hasHelm = git ls-tree -r --name-only HEAD | Select-String -SimpleMatch "helm/game-platform-chart/Chart.yaml"
if (-not $hasHelm) {
    Note "Helm chart not on main yet -> merging origin/infra/helm-chart locally"
    git merge --no-edit origin/infra/helm-chart | Out-Host
}
git checkout -B chore/final-polish | Out-Host
git stash pop | Out-Host
if ($LASTEXITCODE -ne 0) {
    Note "ERROR: 'git stash pop' failed. Your files are safe in 'git stash list'. Fix the conflict, then run the script again."
    exit 1
}
git rm -q --ignore-unmatch k8s/10-game-session-manual.yaml game-session/.gitkeep k8s/.gitkeep `
    helm/game-platform-chart/.gitkeep lobby/static/.gitkeep lobby/templates/.gitkeep docs/.gitkeep tests/.gitkeep | Out-Host
if (Test-Path ".github\workflows\ci.yml") { git add .github | Out-Host } else { Note "NOTE: .github\workflows\ci.yml not found (CI not added)" }
git add docs helm k8s lobby tests scripts README.md .gitignore | Out-Host
git commit -q -m "feat: monitoring, tests, CI and docs for the final submission" `
    -m "- Lobby /metrics (Prometheus) and quieter access log" `
    -m "- Helm: Prometheus + Grafana with a provisioned dashboard, quota sized for ~33 matches" `
    -m "- tests/: smoke, load, cold start and chaos scripts" `
    -m "- GitHub Actions CI, new README and architecture diagram" | Out-Host
Run "git-log" git @("log", "--oneline", "-5") | Out-Null

# ------------------------------------------------------------------ 2. cluster
Log "2. Docker Desktop and minikube"
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    $dd = @("D:\Docker\Docker\Docker Desktop.exe", "C:\Program Files\Docker\Docker\Docker Desktop.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($dd) { Start-Process $dd }
    Write-Host "Waiting for Docker Desktop..."
    for ($i = 0; $i -lt 60; $i++) { docker info *> $null; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep 5 }
}
minikube status *> $null
if ($LASTEXITCODE -ne 0) { minikube start | Out-Host }
Run "versions" kubectl @("version") | Out-Null

# ------------------------------------------------------------------ 3. python deps
Log "3. Python environment"
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { python -m venv .venv }
& $Py -m pip install -q -r game-session/requirements.txt -r lobby/requirements.txt -r tests/requirements.txt | Out-Host

# ------------------------------------------------------------------ 4. images + helm
Log "4. Build images inside minikube"
Run "build-game-session" minikube @("image", "build", "-t", "game-session:v1", "./game-session") | Out-Null
Run "build-lobby" minikube @("image", "build", "-t", "lobby:v2", "./lobby") | Out-Null
Run "build-reaper" minikube @("image", "build", "-t", "reaper:v1", "./reaper") | Out-Null

Log "5. Deploy with Helm"
helm status game-platform -n $NS *> $null
if ($LASTEXITCODE -ne 0) {
    kubectl get namespace $NS *> $null
    if ($LASTEXITCODE -eq 0) {
        Note "Namespace was created with kubectl apply -> deleting it so Helm can own everything"
        kubectl delete namespace $NS --wait=true | Out-Host
    }
}
$code = Run "helm-install" helm @("upgrade", "--install", "game-platform", "./helm/game-platform-chart", "-n", $NS,
    "--create-namespace", "--set", "lobby.image.tag=v2", "--wait", "--timeout", "15m")
if ($code -ne 0) { Note "ERROR: helm install failed, see submission\results\helm-install.txt"; exit 1 }
kubectl rollout restart deploy/lobby -n $NS | Out-Host
kubectl rollout status deploy/lobby -n $NS --timeout=180s | Out-Host
Run "helm-list" helm @("list", "-n", $NS) | Out-Null
Run "k8s-resources" kubectl @("get", "all,cm,ingress,networkpolicy,resourcequota,limitrange", "-n", $NS) | Out-Null
Run "quota-before" kubectl @("describe", "resourcequota", "game-capacity", "-n", $NS) | Out-Null

$pfLobby = PortForward "lobby" "8080:80"
$pfProm = PortForward "prometheus" "9090:9090"
$pfGraf = PortForward "grafana" "3000:3000"
if (-not (WaitHttp "http://localhost:8080/healthz")) { Note "ERROR: Lobby not reachable on localhost:8080"; exit 1 }
$WS = "ws://localhost:8080/ws"
$env:LOBBY_URL = $WS

# ------------------------------------------------------------------ 6. tests
Log "6a. Smoke test (no cluster)"
Run "test-smoke" $Py @("tests/smoke_local.py") | Out-Null

Log "6b. Cold start, 20 runs one after another"
Run "test-cold-start-seq" $Py @("tests/measure_cold_start.py", "-n", "20", "--out", $Out) | Out-Null
WaitNoMatchPods
Log "6c. Cold start, 10 matches at once"
Run "test-cold-start-burst" $Py @("tests/measure_cold_start.py", "--burst", "10", "--out", $Out) | Out-Null
WaitNoMatchPods

$tStart = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - 30
$sampler = Start-Job -ArgumentList $NS -ScriptBlock {
    param($ns)
    while ($true) {
        $n = (kubectl get pods -n $ns -l app=game-session --no-headers 2>$null | Measure-Object).Count
        "$(Get-Date -Format HH:mm:ss),$n"
        Start-Sleep 2
    }
}

Log "6d. Load test: 20 pairs (40 bots), ramp 10 s, play 45 s"
Run "test-load-20" $Py @("tests/load_test.py", "--url", $WS, "--pairs", "20", "--ramp", "10", "--play-seconds", "45", "--out", $Out) | Out-Null
WaitNoMatchPods
Start-Sleep 20

Log "6e. Capacity test: 38 pairs at once (quota allows ~33)"
Run "test-capacity-38" $Py @("tests/load_test.py", "--url", $WS, "--pairs", "38", "--ramp", "4", "--play-seconds", "60", "--out", $Out) | Out-Null
Run "quota-at-end-of-capacity" kubectl @("describe", "resourcequota", "game-capacity", "-n", $NS) | Out-Null
WaitNoMatchPods
Start-Sleep 20

Stop-Job $sampler
Receive-Job $sampler | Out-File -Encoding utf8 (Join-Path $Out "match-pods-over-time.csv")
Remove-Job $sampler
$tEnd = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()

Log "7. Export Prometheus series and a Grafana screenshot"
$queries = @{
    "active_matches"  = "lobby_active_matches"
    "players"         = "lobby_players_connected"
    "queue"           = "lobby_queue_length"
    "matches_by_outcome" = "sum by (outcome) (lobby_matches_total)"
    "create_p50"      = "histogram_quantile(0.50, sum by (le) (rate(lobby_match_create_seconds_bucket[1m])))"
    "create_p95"      = "histogram_quantile(0.95, sum by (le) (rate(lobby_match_create_seconds_bucket[1m])))"
    "start_p95"       = "histogram_quantile(0.95, sum by (le) (rate(lobby_time_to_start_seconds_bucket[1m])))"
}
foreach ($k in $queries.Keys) {
    $q = [uri]::EscapeDataString($queries[$k])
    $url = "http://localhost:9090/api/v1/query_range?query=$q&start=$tStart&end=$tEnd&step=5"
    try { Invoke-WebRequest $url -UseBasicParsing -OutFile (Join-Path $Out "prom-$k.json") } catch { Note "Prometheus query $k failed: $_" }
}
$browser = @("C:\Program Files\Google\Chrome\Application\chrome.exe", "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "C:\Program Files\Microsoft\Edge\Application\msedge.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if ($browser -and (WaitHttp "http://localhost:3000/api/health")) {
    $from = $tStart * 1000; $to = $tEnd * 1000
    $shot = Join-Path $Out "grafana.png"
    & $browser --headless=new --disable-gpu --hide-scrollbars --window-size=1600,1000 --virtual-time-budget=20000 `
        "--screenshot=$shot" "http://localhost:3000/d/snake-lobby/snake-lobby?orgId=1&from=$from&to=$to&kiosk&theme=light" 2>&1 | Out-Null
    $shot2 = Join-Path $Out "grafana-dark.png"
    & $browser --headless=new --disable-gpu --hide-scrollbars --window-size=1600,1000 --virtual-time-budget=20000 `
        "--screenshot=$shot2" "http://localhost:3000/d/snake-lobby/snake-lobby?orgId=1&from=$from&to=$to&kiosk" 2>&1 | Out-Null
}

Log "8. Chaos tests"
Run "test-chaos" $Py @("tests/chaos_test.py", "kill-game", "orphan", "kill-lobby", "--url", $WS) | Out-Null
Run "pods-after-chaos" kubectl @("get", "pods", "-n", $NS) | Out-Null

# ------------------------------------------------------------------ 9. push branch
Log "9. Push branch chore/final-polish"
Run "git-push" git @("push", "-u", "origin", "chore/final-polish") | Out-Null

foreach ($p in @($pfLobby, $pfProm, $pfGraf)) { if ($p -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force } }
Log "DONE. Results are in submission\results\. Tell Claude the script has finished."
