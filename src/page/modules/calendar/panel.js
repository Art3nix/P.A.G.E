// The calendar panel: the next 7 days, and a form for a new event. The server says what would be
// added, and `page.run` asks the owner before it happens.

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
      <details>
        <summary>Add an event</summary>
        <form data-part="add">
          <label>Title <input name="title" maxlength="200" autocomplete="off" required></label>
          <div class="row">
            <label>Day <input name="day" type="date"></label>
            <label>Time <input name="time" type="time"></label>
            <label>Minutes <input name="minutes" type="number" min="5" max="1440" value="60" required></label>
          </div>
          <p class="muted small">Leave out the day or the time, and P.A.G.E suggests a free one.</p>
          <button class="primary">Add</button>
        </form>
      </details>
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

  part("add").addEventListener("submit", async (event) => {
    event.preventDefault();
    const { title, day, time, minutes } = event.target.elements;
    if (time.value && !day.value) {
      page.say("Choose the day too, or leave out the time.");
      return;
    }
    const input = { title: title.value, minutes: Number(minutes.value) };
    try {
      if (time.value) {
        await page.run("calendar_add", { ...input, day: day.value, time: time.value });
      } else {
        const days = day.value ? { first_day: day.value, last_day: day.value } : {};
        await page.run("calendar_fit", { ...input, ...days });
      }
      event.target.reset();
    } catch (error) {
      page.fail(error);
    } finally {
      await refresh().catch(page.fail);
    }
  });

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
