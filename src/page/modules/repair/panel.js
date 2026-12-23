// The repair panel: what went wrong, what is missing, and the drafts to review. Nothing here changes
// P.A.G.E's code. `page.run(tool, input)` runs a tool, after asking the owner where needed.

const POLL_MS = 4000;
const STATES = {
  open: "new", waiting: "waiting for an agent", working: "an agent is at work",
  drafted: "draft ready", failed: "no draft", fixed: "fixed", ignored: "ignored",
};

export function mount(root, page) {
  root.innerHTML = `
    <ul class="list" data-part="list"></ul>
    <p class="muted" data-part="note"></p>
    <div data-part="reader" hidden>
      <h3 data-part="title"></h3>
      <p data-part="summary"></p>
      <p class="bad" data-part="warning" hidden></p>
      <pre class="code" data-part="patch" tabindex="0"></pre>
      <p class="muted">Nobody has run this draft yet. Download it, apply it on a new branch with
        “git apply”, and let the tests run there.</p>
      <div class="row">
        <button type="button" class="primary" data-part="download">Download</button>
        <button type="button" data-part="again">Draft again</button>
        <button type="button" data-part="fixed">Mark as fixed</button>
        <button type="button" data-part="close">Close</button>
      </div>
    </div>
    <h3>Something missing?</h3>
    <form class="row" data-part="wish">
      <label class="grow">What should P.A.G.E be able to do?
        <input name="wish" minlength="3" maxlength="500" required autocomplete="off"></label>
      <button>Add</button>
    </form>`;
  const part = (name) => root.querySelector(`[data-part="${name}"]`);
  let reading = null; // The issue whose draft is open.
  let polling = null;

  function button(text, action) {
    const made = document.createElement("button");
    made.type = "button";
    made.textContent = text;
    made.addEventListener("click", action);
    return made;
  }

  function row(issue) {
    const line = document.createElement("li");
    const label = document.createElement("span");
    label.className = "grow";
    label.textContent = issue.title;
    const small = document.createElement("small");
    small.className = "muted";
    const times = issue.count > 1 ? `${issue.count} times` : "";
    const detail = [STATES[issue.status], times, issue.file && `in ${issue.file}`, issue.step, issue.problem];
    small.textContent = ` ${detail.filter(Boolean).join(", ")}`;
    label.append(small);
    line.append(label);
    const chosen = { issue_id: issue.id };
    if (issue.private) {
      line.append(button("Reword", () => reword(issue)));
    } else if (issue.own_words && issue.status === "open") {
      line.append(button("Reword", () => reword(issue)),
        button("Draft a fix", () => act("repair_draft", chosen)));
    } else if (issue.status === "drafted") {
      line.append(button("Review", () => read(issue.id).catch(page.fail)));
    } else if (issue.status === "open" || issue.status === "failed") {
      line.append(button("Draft a fix", () => act("repair_draft", chosen)));
    }
    line.append(button("Ignore", () => act("repair_close", { ...chosen, outcome: "ignored" })));
    return line;
  }

  async function refresh() {
    clearTimeout(polling);
    const [open, hidden] = await Promise.all([
      page.run("repair_list", {}), page.run("repair_list_private", {}),
    ]);
    const issues = [...open.issues, ...hidden.issues];
    part("list").replaceChildren(...issues.map(row));
    part("note").textContent = open.more ? `And ${open.more} more.`
      : issues.length ? "" : "Nothing has gone wrong, and nothing is missing.";
    if (issues.some((issue) => issue.status === "waiting" || issue.status === "working")) {
      polling = setTimeout(() => refresh().catch(page.fail), POLL_MS);
    }
  }

  async function read(id) {
    const { issue, draft, sensitive } = await page.run("repair_show", { issue_id: id });
    if (!draft) return;
    reading = { id, patch: draft.patch };
    part("title").textContent = issue.title;
    part("summary").textContent = draft.summary;
    part("patch").textContent = draft.patch;
    part("warning").textContent =
      `Look closely at these, they keep P.A.G.E safe or private: ${sensitive.join(", ")}`;
    part("warning").hidden = sensitive.length === 0;
    part("reader").hidden = false;
  }

  function closeReader() {
    reading = null;
    part("reader").hidden = true;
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

  // Puts a wish into the field, so that the owner can take out what is private.
  function reword(issue) {
    const field = part("wish").elements.wish;
    part("wish").dataset.issue = issue.id;
    field.value = issue.title;
    field.focus();
  }

  part("wish").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const wish = form.elements.wish.value;
    const { issue } = form.dataset;
    const done = issue
      ? await act("repair_reword", { issue_id: Number(issue), wish })
      : await act("repair_missing", { wish });
    if (done) {
      delete form.dataset.issue;
      form.reset();
    }
  });
  part("download").addEventListener("click", () => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([reading.patch], { type: "text/plain" }));
    link.download = `page-issue-${reading.id}.patch`;
    link.click();
    URL.revokeObjectURL(link.href);
  });
  part("again").addEventListener("click", async () => {
    if (await act("repair_draft", { issue_id: reading.id })) closeReader();
  });
  part("fixed").addEventListener("click", async () => {
    if (await act("repair_close", { issue_id: reading.id, outcome: "fixed" })) closeReader();
  });
  part("close").addEventListener("click", closeReader);

  return { refresh, unmount: () => clearTimeout(polling) };
}
