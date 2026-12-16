// Plain JS client for the Daily Translation API.
const $ = (id) => document.getElementById(id);
let player = null;
let round = null;

async function api(path, opts = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { const j = await res.json(); detail = j.detail || j.error || detail; } catch (_) {}
    const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = res.status;
    throw err;
  }
  return res.json();
}

function showError(msg) { $("error").textContent = msg || ""; }

function renderAccount() {
  const el = $("account");
  el.innerHTML = "";
  if (!player) return;
  const name = document.createElement("span");
  name.className = "muted";
  name.textContent = (player.email || player.authId) + " ";
  const out = document.createElement("button");
  out.textContent = "Sign out";
  out.onclick = async () => {
    const res = await api("/auth/logout", { method: "POST" });
    // In OIDC mode, also end the session at the auth service, which then sends the browser back here.
    if (res.logoutUrl) location.href = res.logoutUrl; else location.reload();
  };
  el.append(name, out);
}

function renderRound() {
  const s = round.sentence;
  $("sentence-text").textContent = s.text;
  $("sentence-lang").textContent = s.languageName;
  $("sentence-date").textContent = s.date;
  const st = $("round-status");
  st.textContent = round.status === "complete" ? "Complete, see you tomorrow" : `Attempts: ${round.attempts}`;
  st.className = round.status === "complete" ? "status-complete" : "";

  const chat = $("chat");
  chat.innerHTML = "";
  for (const m of round.messages) {
    const b = document.createElement("div");
    b.className = `bubble ${m.role}`;
    const k = document.createElement("span");
    k.className = "kind";
    k.textContent = m.role === "host" ? "Host" : (m.kind === "attempt" ? "Your translation" : "Your question");
    b.append(k, document.createTextNode(m.content));
    chat.append(b);
  }
  const attemptBtn = document.querySelector('button[data-kind="attempt"]');
  attemptBtn.disabled = round.status === "complete";
  chat.lastElementChild?.scrollIntoView({ block: "end", behavior: "smooth" });
}

async function loadRound() {
  const today = await api(`/api/today?lang=${encodeURIComponent(player.targetLanguage)}&level=${player.level}`);
  round = await api("/api/rounds", { method: "POST", body: { sentenceId: today.id } });
  renderRound();
}

async function setup() {
  const langs = await api("/api/languages");
  const sel = $("target-language");
  sel.innerHTML = "";
  for (const l of langs.languages) {
    const o = document.createElement("option");
    o.value = l.code; o.textContent = l.name;
    sel.append(o);
  }
  try {
    player = await api("/api/players/me");
  } catch (e) {
    if (e.status === 401) { await showSignIn(); return; }
    throw e;
  }
  startGame();
}

const SIGNIN_ERRORS = {
  cancelled: "Sign-in was cancelled.",
  failed: "Sign-in didn't work. Please try again.",
};

async function showSignIn() {
  const { mode } = await api("/auth/config");
  $(mode === "dev" ? "signin-dev" : "signin-oidc").classList.remove("hidden");
  const err = new URLSearchParams(location.search).get("signin_error");
  if (err) {
    $("signin-error").textContent = SIGNIN_ERRORS[err] || SIGNIN_ERRORS.failed;
    history.replaceState(null, "", "/");
  }
  $("signin").classList.remove("hidden");
}

async function startGame() {
  $("signin").classList.add("hidden");
  $("game").classList.remove("hidden");
  renderAccount();
  const sel = $("target-language");
  if (![...sel.options].some((o) => o.value === player.targetLanguage)) {
    player = await api("/api/players/me", { method: "PATCH", body: { targetLanguage: sel.options[0].value } });
  }
  sel.value = player.targetLanguage;
  $("answers-mode").checked = player.answersMode;
  await loadRound();
}

$("signin-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    player = await api("/auth/dev-login", { method: "POST", body: { email: $("email").value } });
    startGame();
  } catch (err) { showError(err.message); }
});

$("target-language").addEventListener("change", async (e) => {
  showError();
  player = await api("/api/players/me", { method: "PATCH", body: { targetLanguage: e.target.value } });
  await loadRound();
});

$("answers-mode").addEventListener("change", async (e) => {
  showError();
  player = await api("/api/players/me", { method: "PATCH", body: { answersMode: e.target.checked } });
});

$("composer").addEventListener("submit", async (e) => {
  e.preventDefault();
  showError();
  const kind = e.submitter?.dataset.kind || "attempt";
  const text = $("message").value.trim();
  if (!text) return;
  const buttons = document.querySelectorAll("#composer button");
  buttons.forEach((b) => (b.disabled = true));
  try {
    await api(`/api/rounds/${round.id}/messages`, { method: "POST", body: { text, kind } });
    $("message").value = "";
    round = await api(`/api/rounds/${round.id}`);
    renderRound();
  } catch (err) {
    showError(err.message);
  } finally {
    buttons.forEach((b) => (b.disabled = false));
    if (round) renderRound();
  }
});

setup().catch((e) => showError(e.message));
