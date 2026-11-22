"use strict";

// Client Canvas: nói đúng giao thức của Lobby (xem docstring lobby/main.py).
// Server gửi: queued | waiting | start | countdown | state | game_over | error.

const CELL = 24;                       // px mỗi ô; canvas 480x480 = 20x20 ô
const COLORS = ["#3fa7ff", "#ffa63f"]; // P0 xanh, P1 cam
const HEAD_COLORS = ["#b8e0ff", "#ffe0b8"];
const FOOD_COLOR = "#ff5d6c";
const GRID_COLOR = "#1f2535";

const REASONS = {
  wall: "đâm vào tường",
  self: "tự cắn vào thân mình",
  opponent: "đâm vào đối thủ",
  head_on: "đâm đầu trực diện",
  both_crashed: "cả hai cùng đâm",
  timeout: "hết giờ, xử theo điểm",
  disconnect: "ngắt kết nối",
};

const ERRORS = {
  server_full: "Server đã đầy, vui lòng thử lại sau.",
  match_failed: "Không tạo được trận đấu, vui lòng thử lại.",
  match_aborted: "Trận đấu bị gián đoạn.",
  wait_timeout: "Không tìm được đối thủ.",
  match_full: "Trận này đã đủ người.",
  bad_join: "Yêu cầu tham gia không hợp lệ.",
  join_timeout: "Hết thời gian chờ tham gia.",
};

const $ = (id) => document.getElementById(id);
const screenJoin = $("screen-join");
const screenGame = $("screen-game");
const nameInput = $("name");
const btnJoin = $("btn-join");
const btnAgain = $("btn-again");
const statusEl = $("status");
const canvas = $("board");
const ctx = canvas.getContext("2d");
const overlay = $("overlay");

let ws = null;
let me = null;          // 0 | 1 sau khi nhận "start"
let names = ["", ""];
let lastSentDir = null;
let inMatch = false;

function setStatus(text, isError = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("error", isError);
}

function showOverlay(title, detail = "", again = false) {
  $("overlay-title").textContent = title;
  $("overlay-detail").textContent = detail;
  btnAgain.hidden = !again;
  overlay.hidden = false;
}

function hideOverlay() {
  overlay.hidden = true;
}

function showJoin() {
  screenGame.hidden = true;
  screenJoin.hidden = false;
  btnJoin.disabled = false;
  nameInput.disabled = false;
}

function showGame() {
  screenJoin.hidden = true;
  screenGame.hidden = false;
}

function connect() {
  const name = nameInput.value.trim();
  if (!name) {
    setStatus("Hãy nhập tên trước khi tìm trận.", true);
    nameInput.focus();
    return;
  }
  btnJoin.disabled = true;
  nameInput.disabled = true;
  setStatus("Đang kết nối...");

  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  me = null;
  inMatch = false;
  lastSentDir = null;
  const mine = ws;

  mine.onopen = () => mine.send(JSON.stringify({ type: "join", name }));
  mine.onmessage = (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    handle(msg);
  };
  mine.onclose = () => {
    if (ws !== mine) return;
    ws = null;
    if (inMatch) {                        // đứt giữa trận mà chưa có game_over
      inMatch = false;
      showOverlay("Mất kết nối", "Kết nối tới server bị ngắt.", true);
    } else if (screenGame.hidden) {       // đang ở màn hình chờ/nhập tên
      showJoin();
      if (!statusEl.classList.contains("error")) setStatus("Kết nối đã đóng.");
    }
  };
  mine.onerror = () => setStatus("Không kết nối được tới server.", true);
}

function handle(msg) {
  switch (msg.type) {
    case "queued":
      setStatus("Đang tìm đối thủ...");
      break;
    case "waiting":
      setStatus("Đã vào trận, đang chờ đối thủ kết nối...");
      break;
    case "start":
      me = msg.you;
      names = msg.names;
      inMatch = true;
      setStatus("");
      showGame();
      hideOverlay();
      setupHud();
      drawBoard(null, msg.width, msg.height);
      break;
    case "countdown":
      showOverlay(String(msg.value), "Chuẩn bị!");
      break;
    case "state":
      hideOverlay();
      drawBoard(msg);
      updateHud(msg);
      break;
    case "game_over":
      inMatch = false;
      showResult(msg);
      break;
    case "error":
      inMatch = false;
      showError(msg);
      break;
  }
}

function setupHud() {
  for (const i of [0, 1]) {
    const el = $(`hud-p${i}`);
    el.querySelector(".pname").textContent = names[i] + (i === me ? " (bạn)" : "");
    el.querySelector(".score").textContent = "0";
    el.classList.toggle("me", i === me);
    el.classList.remove("dead");
  }
}

function updateHud(state) {
  for (const i of [0, 1]) {
    const el = $(`hud-p${i}`);
    el.querySelector(".score").textContent = state.scores[i];
    el.classList.toggle("dead", !state.alive[i]);
  }
}

function showResult(msg) {
  let title, detail;
  const why = REASONS[msg.reason] || msg.reason || "";
  if (msg.winner === null || msg.winner === undefined) {
    title = "Hoà";
    detail = why;
  } else if (msg.winner === me) {
    title = "Bạn thắng!";
    detail = `${names[1 - me]}: ${why}`;
  } else {
    title = "Bạn thua";
    detail = `Bạn: ${why}`;
  }
  detail += `  |  Điểm ${msg.scores[0]} - ${msg.scores[1]}  |  ${msg.ticks} lượt`;
  if (screenGame.hidden) showGame();
  showOverlay(title, detail, true);
}

function showError(msg) {
  const text = ERRORS[msg.code] || msg.message || "Có lỗi xảy ra.";
  if (!screenGame.hidden) {
    showOverlay("Lỗi", text, true);
  } else {
    showJoin();
    setStatus(text, true);
  }
}

// ------------------------------------------------------------------ vẽ
function drawBoard(state, w = 20, h = 20) {
  const width = state ? state.width : w;
  const height = state ? state.height : h;
  canvas.width = width * CELL;
  canvas.height = height * CELL;

  ctx.fillStyle = "#12151c";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = GRID_COLOR;
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = 0; x <= width; x++) { ctx.moveTo(x * CELL + 0.5, 0); ctx.lineTo(x * CELL + 0.5, canvas.height); }
  for (let y = 0; y <= height; y++) { ctx.moveTo(0, y * CELL + 0.5); ctx.lineTo(canvas.width, y * CELL + 0.5); }
  ctx.stroke();
  if (!state) return;

  if (state.food) {
    const [fx, fy] = state.food;
    ctx.fillStyle = FOOD_COLOR;
    ctx.beginPath();
    ctx.arc(fx * CELL + CELL / 2, fy * CELL + CELL / 2, CELL * 0.35, 0, Math.PI * 2);
    ctx.fill();
  }

  state.snakes.forEach((cells, i) => {
    const dead = !state.alive[i];
    cells.forEach(([x, y], idx) => {
      ctx.globalAlpha = dead ? 0.4 : 1;
      ctx.fillStyle = idx === 0 ? HEAD_COLORS[i] : COLORS[i];
      ctx.fillRect(x * CELL + 1, y * CELL + 1, CELL - 2, CELL - 2);
    });
    ctx.globalAlpha = 1;
    if (i === me && cells.length) {          // viền trắng quanh đầu rắn của bạn
      const [hx, hy] = cells[0];
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2;
      ctx.strokeRect(hx * CELL + 2, hy * CELL + 2, CELL - 4, CELL - 4);
    }
  });
}

// ------------------------------------------------------------ điều khiển
const KEYS = {
  ArrowUp: "UP", ArrowDown: "DOWN", ArrowLeft: "LEFT", ArrowRight: "RIGHT",
  w: "UP", s: "DOWN", a: "LEFT", d: "RIGHT",
  W: "UP", S: "DOWN", A: "LEFT", D: "RIGHT",
};

document.addEventListener("keydown", (ev) => {
  const dir = KEYS[ev.key];
  if (!dir || !inMatch || !ws || ws.readyState !== WebSocket.OPEN) return;
  if (ev.target === nameInput) return;
  ev.preventDefault();                       // không cho mũi tên cuộn trang
  if (dir === lastSentDir) return;
  lastSentDir = dir;
  ws.send(JSON.stringify({ type: "input", dir }));
});

btnJoin.addEventListener("click", connect);
nameInput.addEventListener("keydown", (ev) => { if (ev.key === "Enter") connect(); });
btnAgain.addEventListener("click", () => {
  if (ws) { const old = ws; ws = null; old.close(); }
  hideOverlay();
  setStatus("");
  showJoin();
  connect();                                 // giữ nguyên tên đã nhập
});
