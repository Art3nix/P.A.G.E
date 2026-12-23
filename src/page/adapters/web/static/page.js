// The page itself: signing in, the chat, module switches and the panels of the modules.

const $ = (id) => document.getElementById(id);
const panels = new Map();
let timezone = "UTC";

class PageError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

async function call(path, body) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new PageError("offline", "P.A.G.E cannot be reached.");
  }
  const answer = await response.json().catch(() => null);
  if (response.ok && answer !== null) return answer;
  if (response.status === 401) showLogin();
  throw new PageError(answer?.code ?? "crashed", answer?.message ?? "Something went wrong.");
}

function say(text) {
  $("notice").textContent = text;
  $("notice").hidden = !text;
}

function fail(error) {
  if (error.code !== "cancelled") say(error.message);
}

function confirm(text) {
  const dialog = $("approval");
  $("approval-text").textContent = text;
  dialog.returnValue = "no";
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "yes"), { once: true });
  });
}

// Runs a tool. If the owner has to approve it, the server says what it would do, and we ask.
async function run(tool, input) {
  const path = `/api/tools/${tool}`;
  try {
    return await call(path, { input });
  } catch (error) {
    if (error.code !== "approval_required") throw error;
    if (!(await confirm(error.message))) throw new PageError("cancelled", "");
    return call(path, { input, approved: true });
  }
}

function time(moment) {
  return new Intl.DateTimeFormat("en-GB", { timeStyle: "short", timeZone: timezone })
    .format(new Date(moment));
}

function showLogin() {
  $("login").hidden = false;
  $("app").hidden = true;
  $("logout").hidden = true;
}

async function load() {
  await show(await call("/api/state"));
  await loadChat();
  await loadNotices();
}

setInterval(() => {
  if (!document.hidden && !$("app").hidden) loadNotices().catch(() => {});
}, 15000);

async function show(state) {
  $("login").hidden = true;
  $("app").hidden = false;
  $("logout").hidden = false;
  timezone = state.timezone;
  showModels(state.models);
  $("examples").replaceChildren(...state.examples.map(exampleButton));
  $("modules").replaceChildren(...state.modules.map(moduleRow));
  const wanted = new Set(state.modules.filter((item) => item.panel).map((item) => item.name));
  for (const name of panels.keys()) if (!wanted.has(name)) removePanel(name);
  for (const name of wanted) if (!panels.has(name)) await addPanel(name);
  await refreshPanels();
}

function showModels(models) {
  $("mode").hidden = !models.cloud;
  $("mode").value = models.mode;
  const parts = models.usage.map((item) => {
    const limit = item.limit === null ? "" : ` of ${item.limit}`;
    const until = item.blocked_until === null ? "" : `, used up until ${time(item.blocked_until)}`;
    return `${item.model}: ${item.used}${limit} ${item.used === 1 && !limit ? "request" : "requests"} today${until}`;
  });
  if (!models.local) {
    parts.unshift(models.cloud ? "No local model is set up" : "Typed commands only");
  }
  $("usage").textContent = parts.join(" · ");
}

// Messages that P.A.G.E sent by itself, such as reminders. Reading one settles those before it.
async function loadNotices() {
  const notices = await call("/api/notices");
  $("messages").hidden = notices.length === 0;
  $("notices").replaceChildren(...notices.map((notice) => {
    const line = document.createElement("li");
    const text = document.createElement("span");
    text.className = "grow line";
    text.textContent = `${time(notice.created_at)}  ${notice.text}`;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "OK";
    button.addEventListener("click", () => {
      call("/api/notices", { id: notice.id }).then(loadNotices).catch(fail);
    });
    line.append(text, button);
    return line;
  }));
}

function exampleButton(text) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "chip";
  button.textContent = text;
  button.addEventListener("click", () => {
    $("say").elements.text.value = text;
    $("say").elements.text.focus();
  });
  return button;
}

function moduleRow(item) {
  const line = document.createElement("li");
  const text = document.createElement("span");
  text.className = "grow";
  text.textContent = item.name;
  const detail = document.createElement("span");
  detail.className = item.state === "failed" ? "bad" : "muted";
  detail.textContent = ` ${item.error ?? item.state}`;
  text.append(detail);
  const button = document.createElement("button");
  button.type = "button";
  const on = item.state === "off";
  button.textContent = on ? "Switch on" : "Switch off";
  button.setAttribute("aria-label", `${button.textContent} ${item.name}`);
  button.addEventListener("click", () => {
    say("");
    call(`/api/modules/${item.name}`, { on }).then(show).catch(fail);
  });
  line.append(text, button);
  return line;
}

// A panel that breaks shows a message in its own card. The rest of the page carries on.
async function addPanel(name) {
  const card = document.createElement("section");
  card.className = "card";
  const title = document.createElement("h2");
  title.textContent = name;
  const body = document.createElement("div");
  card.append(title, body);
  $("panels").append(card);
  const panel = { card, refresh: async () => {}, unmount: () => {} };
  panels.set(name, panel);
  try {
    const script = await import(`/modules/${name}/panel.js`);
    Object.assign(panel, script.mount(body, { run, say, fail, time }));
  } catch {
    body.textContent = "This panel does not work.";
  }
}

function removePanel(name) {
  const panel = panels.get(name);
  panels.delete(name);
  panel.card.remove();
  try {
    panel.unmount();
  } catch {
    // It is gone from the page, which is all that matters.
  }
}

async function refreshPanels() {
  for (const panel of panels.values()) {
    try {
      await panel.refresh();
    } catch (error) {
      fail(error);
    }
  }
}

const POLL_MS = 700;
let shownChat = "";
let changes = 0;
let polling = null;
let wasBusy = false;

function chatLine(line) {
  const item = document.createElement("p");
  item.className = `line ${line.who}`;
  item.textContent = line.text;
  if (line.route) {
    const route = document.createElement("small");
    route.textContent = line.reason ? `${line.route} (${line.reason})` : line.route;
    item.append(route);
  }
  return item;
}

function showChat(chat) {
  clearTimeout(polling);
  if (chat.busy) polling = setTimeout(() => loadChat().catch(chatFailed), POLL_MS);
  $("send").hidden = chat.busy;
  $("stop").hidden = !chat.busy;
  $("ask").hidden = !chat.approval;
  $("ask-cloud").hidden = !chat.can_ask_cloud;
  $("private").checked = chat.private;
  $("private").disabled = chat.busy || chat.approval !== null;
  if (wasBusy && !chat.busy) call("/api/models").then(showModels).catch(fail);
  wasBusy = chat.busy;
  if (chat.approval) {
    $("ask").dataset.id = chat.approval.id;
    $("ask-text").textContent = chat.approval.effect;
  }
  const text = JSON.stringify([chat.lines, chat.partial, chat.busy]);
  if (text !== shownChat) {
    shownChat = text;
    const lines = chat.lines.map(chatLine);
    if (chat.busy) lines.push(chatLine({ who: "page waiting", text: chat.partial || "Thinking..." }));
    $("talk").replaceChildren(...lines);
    $("talk").scrollTop = $("talk").scrollHeight;
  }
  if (chat.changes !== changes) {
    changes = chat.changes;
    refreshPanels();
  }
}

async function loadChat() {
  showChat(await call("/api/chat"));
}

// The answer goes on without this page, so keep asking until it can be reached again.
function chatFailed(error) {
  fail(error);
  if (error.code !== "not_signed_in") {
    polling = setTimeout(() => loadChat().then(() => say("")).catch(chatFailed), 5 * POLL_MS);
  }
}

function decide(approved) {
  call("/api/chat/approval", { id: $("ask").dataset.id, approved }).then(showChat).catch((error) => {
    fail(error);
    loadChat().catch(fail);
  });
}

$("login").addEventListener("submit", async (event) => {
  event.preventDefault();
  const field = event.target.elements.key;
  say("");
  try {
    await call("/api/login", { key: field.value });
    field.value = "";
    await load();
  } catch (error) {
    fail(error);
  }
});

$("logout").addEventListener("click", () => {
  call("/api/logout", {}).then(() => location.reload()).catch(fail);
});

// Kept until the message arrives, so sending it again after a lost answer does nothing twice.
let unsent = { text: "", key: "" };

$("say").addEventListener("submit", async (event) => {
  event.preventDefault();
  const field = event.target.elements.text;
  if (field.value !== unsent.text) {
    unsent = {
      text: field.value,
      key: crypto.getRandomValues(new Uint32Array(4)).join("-"),
    };
  }
  say("");
  try {
    showChat(await call("/api/chat", unsent));
    unsent = { text: "", key: "" };
    field.value = "";
  } catch (error) {
    fail(error);
  }
});

$("stop").addEventListener("click", () => call("/api/chat/stop", {}).then(showChat).catch(fail));
$("clear").addEventListener("click", () => call("/api/chat/clear", {}).then(showChat).catch(fail));
$("ask-cloud").addEventListener("click", () => {
  call("/api/chat/cloud", {}).then(showChat).catch(fail);
});
$("mode").addEventListener("change", (event) => {
  call("/api/models", { mode: event.target.value }).then(showModels).catch(fail);
});
$("private").addEventListener("change", (event) => {
  call("/api/chat/private", { on: event.target.checked }).then(showChat).catch((error) => {
    fail(error);
    loadChat().catch(fail);
  });
});
$("ask-yes").addEventListener("click", () => decide(true));
$("ask-no").addEventListener("click", () => decide(false));

document.addEventListener("visibilitychange", () => {
  // Another device may have changed something while this one was in a pocket.
  if (!document.hidden && !$("app").hidden) load().catch(fail);
});

load().catch((error) => {
  if (error.code !== "not_signed_in") fail(error);
});
