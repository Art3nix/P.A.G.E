// The page itself: signing in, typed commands, module switches and the panels of the modules.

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
}

async function show(state) {
  $("login").hidden = true;
  $("app").hidden = false;
  $("logout").hidden = false;
  timezone = state.timezone;
  $("examples").replaceChildren(...state.examples.map(exampleButton));
  $("modules").replaceChildren(...state.modules.map(moduleRow));
  const wanted = new Set(state.modules.filter((item) => item.panel).map((item) => item.name));
  for (const name of panels.keys()) if (!wanted.has(name)) removePanel(name);
  for (const name of wanted) if (!panels.has(name)) await addPanel(name);
  await refreshPanels();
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

function addLine(who, text) {
  const line = document.createElement("p");
  line.className = who;
  line.textContent = text;
  $("talk").append(line);
  line.scrollIntoView({ block: "nearest" });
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

$("say").addEventListener("submit", async (event) => {
  event.preventDefault();
  const field = event.target.elements.text;
  const text = field.value;
  field.value = "";
  addLine("me", text);
  try {
    const requestKey = crypto.getRandomValues(new Uint32Array(4)).join("-");
    const reply = await call("/api/say", { text, request_key: requestKey });
    addLine("page", reply.text);
    if (reply.tool) await refreshPanels();
  } catch (error) {
    addLine("page", error.message);
  }
});

document.addEventListener("visibilitychange", () => {
  // Another device may have changed something while this one was in a pocket.
  if (!document.hidden && !$("app").hidden) load().catch(fail);
});

load().catch((error) => {
  if (error.code !== "not_signed_in") fail(error);
});
