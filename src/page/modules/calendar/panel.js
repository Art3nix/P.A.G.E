// The calendar panel: the next 7 days. It only shows them; P.A.G.E never changes a calendar.

export function mount(root, page) {
  root.innerHTML = `
    <p class="muted" data-part="setup" hidden></p>
    <div data-part="events" hidden>
      <ul class="list" data-part="list"></ul>
      <p class="muted" data-part="more"></p>
      <div class="row">
        <small class="muted grow" data-part="note"></small>
        <button type="button" data-part="sync">Refresh</button>
      </div>
    </div>`;
  const part = (name) => root.querySelector(`[data-part="${name}"]`);

  async function refresh() {
    let week = null;
    let problem = "";
    try {
      week = await page.run("calendar_week", {});
    } catch (error) {
      // Not being connected yet is no fault, so say it here and not as an error.
      if (!error.code?.startsWith("calendar_")) throw error;
      problem = error.message;
    }
    part("setup").textContent = problem;
    part("setup").hidden = !problem;
    part("events").hidden = !week;
    if (!week) return;
    part("list").replaceChildren(...week.events.map(row));
    part("more").textContent = week.not_shown
      ? `And ${week.not_shown} more in the next 7 days.`
      : week.events.length ? "" : "Nothing in the next 7 days.";
    part("note").textContent = week.note;
  }

  function row(event) {
    const line = document.createElement("li");
    const text = document.createElement("span");
    text.className = "grow";
    text.textContent = event.place ? `${event.title} (${event.place})` : event.title;
    const when = document.createElement("small");
    when.className = "muted";
    when.textContent = event.when;
    line.append(text, when);
    return line;
  }

  part("sync").addEventListener("click", async () => {
    part("sync").disabled = true;
    try {
      await page.run("calendar_sync", {});
    } catch (error) {
      page.fail(error);
    } finally {
      part("sync").disabled = false;
      await refresh().catch(page.fail);
    }
  });

  return { refresh, unmount: () => {} };
}
