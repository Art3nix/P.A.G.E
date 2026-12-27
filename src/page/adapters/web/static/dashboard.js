// The dashboard: everything at a glance, and talking to P.A.G.E in writing or aloud.

import { Camera } from "/camera.js";
import { call, newKey, onSignedOut, send } from "/connection.js";
import { Globe } from "/globe.js";
import { Lesson } from "/lesson.js";
import { Voice } from "/voice.js";

const $ = (id) => document.getElementById(id);
const TILES_MS = 5000;
const NOTICES_MS = 10000;
const CHAT_MS = 500;
const SPOKEN_CHAT_MS = 100; // While an answer will be spoken, a wait is noticed.
const FOLLOWING_MS = 8000; // So long after an answer, a reply needs no "Page" in front.
const LONG_ANSWER = 180;
const globe = new Globe($("globe"));
let timezone = "UTC";
let signedIn = false;

function element(tag, text = "", className = "") {
  const made = document.createElement(tag);
  made.textContent = text;
  made.className = className;
  return made;
}

// ---- What P.A.G.E says

let typing = null;

function show(text, { problem = false, slowly = true } = {}) {
  clearInterval(typing);
  const answer = $("answer");
  answer.classList.toggle("long", text.length > LONG_ANSWER || text.split("\n").length > 3);
  answer.classList.toggle("problem", problem);
  $("aloud").textContent = text;
  if (!slowly || globe.still) {
    answer.textContent = text;
    return;
  }
  const step = Math.max(2, Math.round(text.length / 60));
  let shown = 0;
  answer.textContent = "";
  typing = setInterval(() => {
    shown += step;
    answer.textContent = text.slice(0, shown);
    if (shown >= text.length) clearInterval(typing);
  }, 30);
}

function fail(error) {
  if (error.code !== "not_signed_in") show(error.message, { problem: true });
}

// ---- The tiles

const shownTiles = new Map();

function rowOf(row) {
  const item = element("li", "", row.urgent ? "hot" : "");
  item.append(element("span", row.text), element("span", row.value, "value"));
  if (row.button) {
    const button = element("button", row.button.label);
    button.type = "button";
    button.setAttribute("aria-label", `${row.button.label}: ${row.text}`);
    button.addEventListener("click", async () => {
      button.disabled = true;
      await call(`/api/tools/${row.button.tool}`, { input: row.button.input }).catch(fail);
      loadTiles().catch(fail);
    });
    item.append(button);
  }
  if (row.detail) item.append(element("small", row.detail));
  if (row.progress !== null) {
    const bar = element("div", "", "bar");
    const done = element("i");
    done.style.width = `${Math.round(row.progress * 100)}%`;
    bar.append(done);
    item.append(bar);
  }
  return item;
}

// Only what changed is drawn anew, so that nothing jumps under the mouse.
function showTile(tile) {
  let known = shownTiles.get(tile.title);
  if (!known) {
    const section = element("section");
    const list = element("ul");
    section.append(element("h2", tile.title), list);
    known = { section, list, content: "", names: "" };
    shownTiles.set(tile.title, known);
  }
  const content = JSON.stringify(tile.rows);
  if (content !== known.content) {
    known.list.replaceChildren(...tile.rows.map(rowOf));
    const names = JSON.stringify(tile.rows.map((row) => [row.text, row.urgent]));
    if (known.names && names !== known.names) {
      known.section.classList.add("changed");
      setTimeout(() => known.section.classList.remove("changed"), 4000);
    }
    Object.assign(known, { content, names });
  }
  return known.section;
}

function arrange(column, sections) {
  const same = sections.length === column.children.length
    && sections.every((section, index) => column.children[index] === section);
  if (!same) column.replaceChildren(...sections);
}

async function loadTiles() {
  const state = await call("/api/dashboard");
  signedIn = true;
  $("login").hidden = true;
  $("app").hidden = false;
  timezone = state.timezone;
  const place = (where) => state.tiles.filter((tile) => tile.place === where).map(showTile);
  arrange($("you-tiles"), place("you"));
  arrange($("world"), place("world"));
  globe.mark(state.tiles.flatMap((tile) => tile.rows).map((row) => row.spot).filter(Boolean));
  $("talk").hidden = $("know").hidden = !state.voice;
  showModels(state.models);
  showChoices(state);
}

function showModels(models) {
  const names = [models.local && "own model", models.cloud && "cloud"].filter(Boolean);
  const used = models.usage.find((item) => item.limit !== null);
  const usage = used ? `, ${used.used} of ${used.limit} used` : "";
  $("models").textContent = names.length ? names.join(" and ") + usage : "typed commands only";
}

let shownChoices = "";

function showChoices({ shortcuts, examples }) {
  const choices = JSON.stringify([shortcuts, examples]);
  if (choices === shownChoices) return;
  shownChoices = choices;
  $("examples").replaceChildren(...examples.map((text) => new Option(text, text)));
  $("shortcuts").replaceChildren(...shortcuts.map((name) => {
    const button = element("button", name);
    button.type = "button";
    button.addEventListener("click", () => ask(name));
    return button;
  }));
}

// ---- Messages that P.A.G.E sent by itself

let notices = [];
let spokenNotice = 0;

async function loadNotices() {
  notices = await call("/api/notices");
  $("notices").hidden = notices.length === 0;
  const time = new Intl.DateTimeFormat("en-GB", { timeStyle: "short", timeZone: timezone });
  $("notices").querySelector("ul").replaceChildren(...notices.map((notice) => {
    const item = element("li");
    item.append(
      element("span", time.format(new Date(notice.created_at)), "value dim"),
      element("span", notice.text));
    return item;
  }));
  const fresh = notices.find((notice) => notice.id > spokenNotice);
  if (voice && fresh && !busy && !speaking) {
    spokenNotice = fresh.id;
    show(fresh.text);
    await speak(`/api/voice/speech?notice=${fresh.id}`);
  }
}

$("seen").addEventListener("click", () => {
  const last = notices.at(-1);
  if (last) call("/api/notices", { id: last.id }).then(loadNotices).catch(fail);
});

// ---- The conversation

let busy = false;
let shownLine = null;
let polling = null;
let awaited = false; // Whether an answer should be spoken once it is there.

function showChat(chat) {
  clearTimeout(polling);
  const pause = voice && awaited ? SPOKEN_CHAT_MS : CHAT_MS;
  if (chat.busy) polling = setTimeout(() => loadChat().catch(chatFailed), pause);
  busy = chat.busy;
  $("send").hidden = chat.busy;
  $("private").checked = chat.private;
  $("private").disabled = chat.busy || chat.approval !== null;
  $("gate").hidden = chat.approval === null;
  if (chat.approval) {
    $("gate").dataset.id = chat.approval.id;
    $("gate").querySelector("p").textContent = chat.approval.effect;
  }
  const asked = chat.lines.findLast((line) => line.who === "owner");
  $("asked").textContent = asked ? `You: ${asked.text}` : "";
  const last = chat.lines.at(-1);
  if (chat.busy) {
    if (chat.partial) show(chat.partial, { slowly: false });
  } else if (last && last.who !== "owner" && last.who !== "tool") {
    const line = JSON.stringify([chat.lines.length, last.text]);
    if (line !== shownLine) show(last.text, { problem: last.who === "problem", slowly: shownLine !== null });
    shownLine = line;
  }
  setMood();
  if (awaited && !chat.busy) {
    awaited = false;
    speak("/api/voice/speech").catch(fail);
    loadTiles().catch(fail);
  }
}

async function loadChat() {
  showChat(await call("/api/chat"));
}

function chatFailed(error) {
  fail(error);
  if (error.code !== "not_signed_in") {
    polling = setTimeout(() => loadChat().catch(chatFailed), 5 * CHAT_MS);
  }
}

// Kept until it arrives, so that sending it again after a lost answer does nothing twice.
let unsent = { text: "", key: "" };

// `interrupts` tells P.A.G.E that this was said before its last answer was over.
async function ask(text, interrupts = false) {
  hush();
  if (text !== unsent.text) unsent = { text, key: newKey(), interrupts };
  awaited = true;
  try {
    const chat = await call("/api/chat", unsent);
    unsent = { text: "", key: "" };
    showChat(chat);
    return true;
  } catch (error) {
    awaited = false;
    // A command that could not be done is an answer too, and it is in the conversation.
    await loadChat().catch(() => {});
    fail(error);
    setMood();
    return false;
  }
}

$("ask").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (await ask($("words").value)) $("words").value = "";
});
$("stop").addEventListener("click", () => {
  if (speaking) hush();
  else call("/api/chat/stop", {}).then(showChat).catch(fail);
});
$("private").addEventListener("change", (event) => {
  call("/api/chat/private", { on: event.target.checked }).then(showChat).catch((error) => {
    fail(error);
    loadChat().catch(fail);
  });
});

function decide(approved) {
  awaited = true;
  call("/api/chat/approval", { id: $("gate").dataset.id, approved }).then((chat) => {
    showChat(chat);
    loadTiles().catch(fail);
  }).catch((error) => {
    awaited = false;
    fail(error);
    loadChat().catch(fail);
  });
}

$("yes").addEventListener("click", () => decide(true));
$("no").addEventListener("click", () => decide(false));

// ---- Voice

let voice = null;
let speaking = null; // What is being read out, and whether that is an answer to the owner.
let hearing = false;
let followUntil = 0;

function setMood() {
  const thinking = busy || hearing;
  globe.mood = thinking ? "thinking" : "idle";
  voice?.setDeaf(thinking && !speaking);
  $("stop").hidden = !busy && !speaking;
  const idle = voice ? "listening for “Page”" : "ready";
  $("doing").textContent = speaking ? "speaking" : thinking ? "thinking" : idle;
}

// Ends what is being read out, also if its sound is still on the way.
function hush() {
  if (speaking) speaking.hushed = true;
  speaking = null;
  voice?.hush();
  setMood();
}

// Plays what the server says. Without voice, the text on the screen is enough.
async function speak(path) {
  if (!voice) return;
  const speech = speaking = { isAnswer: !path.includes("?"), hushed: false };
  setMood();
  try {
    const answer = await send(path, {}, async (response) => response);
    if (speech.hushed) return void answer.body.cancel();
    await voice?.play(answer);
    followUntil = performance.now() + FOLLOWING_MS;
  } catch (error) {
    if (error.code !== "not_found") throw error;
  } finally {
    if (speaking === speech) speaking = null; // Otherwise the next one has begun already.
    setMood();
  }
}

async function heard({ samples, rate }) {
  if (hearing || (busy && !speaking)) return;
  const during = speaking;
  const over = voice.playing;
  const began = performance.now() - (1000 * samples.byteLength) / 2 / rate;
  hearing = true;
  setMood();
  try {
    const following = during !== null || performance.now() < followUntil;
    const photo = await camera?.photo();
    const overlapped = began < voice.spokeUntil;
    const about = new URLSearchParams({ rate, following, over, overlapped, photo: photo?.size ?? 0 });
    const path = `/api/voice/heard?${about}`;
    const body = photo ? new Blob([samples, photo]) : samples;
    const options = { method: "POST", headers: { "Content-Type": "audio/l16" }, body };
    const { said } = await send(path, options, (response) => response.json());
    hearing = false;
    if (said === null) voice?.resume(); // It was no interruption, so nothing is left out.
    else hush();
    if (said) {
      await ask(said, during?.isAnswer);
    } else if (said === "") {
      // Only the name was said, so what comes next is meant for P.A.G.E.
      followUntil = performance.now() + FOLLOWING_MS;
      show("Yes?");
    }
  } catch (error) {
    voice?.resume();
    // Others may talk in the room. That must not wipe the last answer from the screen.
    const quietly = ["not_recognised", "not_understood"];
    if (quietly.includes(error.code)) $("asked").textContent = error.message;
    else fail(error);
  } finally {
    hearing = false;
    setMood();
  }
}

// Whether what was said last is reason enough to stop speaking.
async function interrupts({ samples, rate }) {
  const options = { method: "POST", headers: { "Content-Type": "audio/l16" }, body: samples };
  const answer = await send(`/api/voice/interrupts?rate=${rate}`, options, (response) => response.json());
  return answer.interrupts;
}

// The camera helps to tell who speaks. Without it, the voice has to be enough.
let camera = null;

async function watch() {
  const { face } = await call("/api/owner").catch(() => ({ face: false }));
  if (!voice || !face || camera) return;
  const started = new Camera();
  camera = started;
  try {
    await started.start();
  } catch {
    if (camera === started) camera = null;
  }
  if (camera !== started) started.stop();
  $("watching").hidden = camera === null;
}

function endWatch() {
  camera?.stop();
  camera = null;
  $("watching").hidden = true;
}

const lesson = new Lesson();
$("know").addEventListener("click", () => {
  // Otherwise the sentences of the lesson would count as questions.
  endVoice();
  lesson.open();
});

function endVoice() {
  voice?.stop();
  voice = null;
  endWatch();
  $("talk").setAttribute("aria-pressed", "false");
  setMood();
}

$("talk").addEventListener("click", async () => {
  if (voice) return endVoice();
  $("talk").disabled = true;
  $("doing").textContent = "waking my voice";
  const started = new Voice(heard, (level) => { globe.loudness = level; }, interrupts);
  try {
    await call("/api/voice", {});
    await started.start();
    voice = started;
    // What was there before is on the screen already.
    spokenNotice = notices.at(-1)?.id ?? 0;
    $("talk").setAttribute("aria-pressed", "true");
    watch();
  } catch (error) {
    started.stop();
    const refused = error.name === "NotAllowedError" || error.name === "NotFoundError";
    fail(refused ? new Error("The browser gave me no microphone.") : error);
  } finally {
    $("talk").disabled = false;
    setMood();
  }
});
addEventListener("keydown", (event) => {
  if (event.key === "Escape") hush();
});

// ---- Signing in, the clock and the start

function showLogin() {
  signedIn = false;
  endVoice();
  $("app").hidden = true;
  $("login").hidden = false;
}

$("login").addEventListener("submit", async (event) => {
  event.preventDefault();
  const field = event.target.elements.key;
  $("login-problem").textContent = "";
  try {
    await call("/api/login", { key: field.value });
    field.value = "";
    await load();
  } catch (error) {
    $("login-problem").textContent = error.message;
  }
});

function tick() {
  const now = new Date();
  const part = (options) => new Intl.DateTimeFormat("en-GB", { timeZone: timezone, ...options });
  const time = part({ timeStyle: "short" }).format(now);
  const [hour, minute] = time.split(":").map(Number);
  $("clock").textContent = time;
  $("date").textContent = part({ weekday: "long", day: "numeric", month: "long" }).format(now);
  globe.day = (hour + minute / 60) / 24;
  return hour;
}

function greet() {
  const hour = tick();
  const time = hour < 5 ? "evening" : hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening";
  const count = notices.length;
  const news = count === 0 ? "" : count === 1 ? " There is one message for you." : ` There are ${count} messages for you.`;
  show(`Good ${time}.${news}`);
}

async function load() {
  await loadTiles();
  await loadNotices();
  await loadChat();
  greet();
  setMood();
}

function every(milliseconds, work) {
  setInterval(() => {
    // Voice goes on in the background. Nothing else needs to.
    if (signedIn && (!document.hidden || voice)) work().catch(fail);
  }, milliseconds);
}

every(TILES_MS, loadTiles);
every(NOTICES_MS, loadNotices);
setInterval(tick, 1000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && signedIn) loadTiles().then(loadNotices).then(loadChat).catch(fail);
});
onSignedOut(showLogin);
load().catch((error) => {
  if (error.code !== "not_signed_in") {
    $("app").hidden = false;
    fail(error);
  }
});
