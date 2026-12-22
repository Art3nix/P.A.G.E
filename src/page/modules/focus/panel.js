// The focus panel. `page.run(tool, input)` runs a tool, after asking the owner where needed.

export function mount(root, page) {
  root.innerHTML = `
    <form class="row" data-part="start">
      <label class="grow">Task <input name="task" maxlength="200" autocomplete="off"></label>
      <label>Minutes <input name="minutes" type="number" min="1" max="180" value="50" required></label>
      <button class="primary">Start</button>
    </form>
    <div data-part="open" hidden>
      <p class="muted" data-part="task"></p>
      <p class="clock" data-part="clock" role="timer"></p>
      <div class="bar"><div data-part="bar"></div></div>
      <div class="row">
        <button type="button" class="primary" data-part="toggle"></button>
        <button type="button" data-part="finish">Finish</button>
      </div>
    </div>
    <h3>Today <span class="muted" data-part="total"></span></h3>
    <ul class="list" data-part="list"></ul>`;
  const part = (name) => root.querySelector(`[data-part="${name}"]`);
  let session = null;
  let loadedAt = 0;
  // Kept until a start succeeds, so pressing Start again after a lost answer starts only once.
  let requestKey = crypto.getRandomValues(new Uint32Array(4)).join("-");

  function remaining() {
    const passed = session.status === "running" ? (performance.now() - loadedAt) / 1000 : 0;
    return Math.max(0, session.remaining_seconds - passed);
  }

  function tick() {
    if (!session) return;
    const left = Math.ceil(remaining());
    part("clock").textContent =
      `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
    part("bar").style.width = `${100 - (100 * left) / session.planned_seconds}%`;
    if (left === 0 && session.status === "running") {
      session = null;
      page.say("The focus session is finished.");
      refresh().catch(page.fail);
    }
  }

  async function refresh() {
    const [status, today] = await Promise.all([
      page.run("focus_status", {}),
      page.run("focus_today", {}),
    ]);
    session = status.session;
    loadedAt = performance.now();
    part("start").hidden = session !== null;
    part("open").hidden = session === null;
    if (session) {
      part("task").textContent =
        (session.task || "No task") + (session.status === "paused" ? " (paused)" : "");
      part("toggle").textContent = session.status === "paused" ? "Resume" : "Pause";
    }
    const total = Math.round(today.worked_seconds / 60);
    part("total").textContent = today.sessions.length ? `${total} min` : "nothing yet";
    part("list").replaceChildren(...today.sessions.map(row));
    tick();
  }

  function row(item) {
    const line = document.createElement("li");
    const text = document.createElement("span");
    text.className = "grow";
    text.textContent =
      `${page.time(item.started_at)}  ${item.task || "No task"}, ` +
      `${Math.round(item.worked_seconds / 60)} of ${item.planned_seconds / 60} min`;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Delete";
    button.addEventListener("click", () => act("focus_delete", { session_id: item.id }));
    line.append(text, button);
    return line;
  }

  async function act(tool, input) {
    try {
      await page.run(tool, input);
    } catch (error) {
      page.fail(error);
      return false;
    } finally {
      await refresh().catch(page.fail);
    }
    return true;
  }

  part("start").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const started = await act("focus_start", {
      task: form.elements.task.value,
      minutes: Number(form.elements.minutes.value),
      request_key: requestKey,
    });
    if (started) {
      form.elements.task.value = "";
      requestKey = crypto.getRandomValues(new Uint32Array(4)).join("-");
    }
  });
  part("toggle").addEventListener("click", () =>
    act(session?.status === "paused" ? "focus_resume" : "focus_pause", { session_id: session?.id }));
  part("finish").addEventListener("click", () =>
    act("focus_finish", { session_id: session?.id }));

  const ticking = setInterval(tick, 500);
  return { refresh, unmount: () => clearInterval(ticking) };
}
