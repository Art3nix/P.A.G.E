// The projects panel. `page.run(tool, input)` runs a tool, after asking the owner where needed.

const POLL_MS = 3000;
const newKey = () => crypto.getRandomValues(new Uint32Array(4)).join("-");

export function mount(root, page) {
  root.innerHTML = `
    <label data-part="choice">Project <select data-part="projects"></select></label>
    <p class="muted" data-part="goal"></p>
    <details data-part="new">
      <summary>New project</summary>
      <form class="row" data-part="create">
        <label class="grow">Name <input name="name" maxlength="80" required autocomplete="off"></label>
        <label class="grow">Goal <input name="goal" maxlength="1000" autocomplete="off"></label>
        <button>Create</button>
      </form>
    </details>
    <div data-part="open" hidden>
      <h3>Files</h3>
      <ul class="list" data-part="files"></ul>
      <div data-part="reader" hidden>
        <pre data-part="text" tabindex="0"></pre>
        <div class="row">
          <button type="button" data-part="keep">Keep draft</button>
          <button type="button" data-part="download">Download</button>
          <button type="button" data-part="remove">Delete</button>
          <button type="button" data-part="close">Close</button>
        </div>
      </div>
      <label>Add text files <input type="file" data-part="upload" multiple
        accept=".md,.txt,.csv,.json,text/*"></label>
      <form data-part="delegate">
        <h3>Hand work to an agent</h3>
        <label>Task <textarea name="instructions" maxlength="4000" rows="3" required></textarea></label>
        <div class="row">
          <label class="grow">Role, or a new one <input name="agent" list="projects-roles"
            value="analyst" maxlength="40" required autocomplete="off"></label>
          <datalist id="projects-roles" data-part="roles"></datalist>
          <button class="primary">Start</button>
        </div>
        <label data-part="describe" hidden>What is this role good at?
          <textarea name="description" maxlength="1500" rows="2"
            placeholder="You are a … who …"></textarea></label>
      </form>
      <h3>Agents</h3>
      <ul class="list" data-part="tasks"></ul>
    </div>
    <details data-part="playbooks">
      <summary>Playbooks</summary>
      <p class="muted">Write down once how you want a kind of work done. Agents follow it in every project.</p>
      <ul class="list" data-part="shelf"></ul>
      <form data-part="write">
        <div class="row">
          <label class="grow">Name <input name="playbook" maxlength="60" required autocomplete="off"
            placeholder="business plan"></label>
          <label class="grow">For which work <input name="purpose" maxlength="150" required
            autocomplete="off"></label>
        </div>
        <label>How to do it <textarea name="text" minlength="10" maxlength="4000" rows="6"
          required></textarea></label>
        <button>Save playbook</button>
      </form>
    </details>`;
  const part = (name) => root.querySelector(`[data-part="${name}"]`);
  let current = null; // The name of the chosen project.
  let reading = null; // The file that is open.
  let polling = null;
  // Kept until the request succeeds, so pressing again after a lost answer does nothing twice.
  const keys = { create: newKey(), delegate: newKey() };

  let roles = []; // The names of the roles that exist.
  const isNewRole = () =>
    !roles.includes(part("delegate").elements.agent.value.trim().toLowerCase());
  const askAboutRole = () => {
    const wanted = roles.length > 0 && isNewRole();
    part("describe").hidden = !wanted;
    part("delegate").elements.description.required = wanted;
  };

  async function loadRoles() {
    const found = await page.run("projects_roles", {});
    roles = found.roles.map((role) => role.name);
    part("roles").replaceChildren(
      ...found.roles.map((role) => new Option(role.description.slice(0, 80), role.name)));
    askAboutRole();
  }

  async function loadPlaybooks() {
    const { playbooks } = await page.run("projects_playbooks", {});
    part("shelf").replaceChildren(
      ...(playbooks.length ? playbooks.map(playbookRow) : [none("No playbooks yet.")]));
  }

  function playbookRow(playbook) {
    const edit = button("Edit", () => {
      const fields = part("write").elements;
      fields.playbook.value = playbook.name;
      fields.purpose.value = playbook.purpose;
      fields.text.value = playbook.text;
      fields.text.focus();
    });
    const remove = button("Delete", async () => {
      await act("projects_delete_playbook", { playbook: playbook.name });
      loadPlaybooks().catch(page.fail);
    });
    return row(playbook.name, playbook.purpose, edit, remove);
  }

  function button(text, action) {
    const made = document.createElement("button");
    made.type = "button";
    made.textContent = text;
    made.addEventListener("click", action);
    return made;
  }

  function row(text, detail, ...buttons) {
    const line = document.createElement("li");
    const label = document.createElement("span");
    label.className = "grow";
    label.textContent = text;
    const small = document.createElement("small");
    small.className = "muted";
    small.textContent = ` ${detail}`;
    label.append(small);
    line.append(label, ...buttons);
    return line;
  }

  function none(text) {
    const line = document.createElement("li");
    line.className = "muted";
    line.textContent = text;
    return line;
  }

  function fileRow(file) {
    const detail = `${file.draft ? "draft, " : ""}${file.characters} characters`;
    return row(file.name, detail, button("Read", () => read(file.name).catch(page.fail)));
  }

  function taskRow(task) {
    const open = task.status === "waiting" || task.status === "working";
    const detail = [task.status, task.step, task.problem, task.file].filter(Boolean).join(": ");
    const cancel = button("Cancel", () => act("projects_cancel", { task_id: task.id }));
    return row(`${task.agent}: ${task.instructions}`, detail, ...(open ? [cancel] : []));
  }

  async function refresh() {
    clearTimeout(polling);
    const { projects } = await page.run("projects_list", {});
    if (!projects.some((item) => item.name === current)) {
      current = projects.find((item) => !item.archived)?.name ?? null;
      closeFile();
    }
    part("projects").replaceChildren(...projects.map((item) => {
      const title = item.archived ? `${item.name} (archived)` : item.name;
      return new Option(title, item.name, false, item.name === current);
    }));
    part("choice").hidden = projects.length === 0;
    part("open").hidden = current === null;
    if (current === null) {
      part("goal").textContent = "A project holds files, and agents can work on them.";
      part("new").open = true;
      return;
    }
    const project = await page.run("projects_show", { project: current });
    part("goal").textContent = project.goal || "No goal written down.";
    part("files").replaceChildren(
      ...(project.files.length ? project.files.map(fileRow) : [none("No files yet.")]));
    part("tasks").replaceChildren(
      ...(project.tasks.length ? project.tasks.map(taskRow) : [none("Nothing yet.")]));
    if (project.tasks.some((task) => task.status === "waiting" || task.status === "working")) {
      polling = setTimeout(() => refresh().catch(page.fail), POLL_MS);
    }
  }

  async function read(name) {
    reading = await page.run("projects_read_file", { project: current, file: name });
    part("text").textContent = reading.text;
    part("keep").hidden = !reading.draft;
    part("reader").hidden = false;
  }

  function closeFile() {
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

  part("projects").addEventListener("change", (event) => {
    current = event.target.value;
    closeFile();
    refresh().catch(page.fail);
  });
  part("create").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const name = form.elements.name.value.trim();
    const input = { name, goal: form.elements.goal.value, request_key: keys.create };
    if (await act("projects_create", input)) {
      keys.create = newKey();
      form.reset();
      part("new").open = false;
      current = name;
      closeFile();
      refresh().catch(page.fail);
    }
  });
  part("delegate").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const input = {
      project: current,
      instructions: form.elements.instructions.value,
      agent: form.elements.agent.value,
      request_key: keys.delegate,
    };
    if (isNewRole()) input.role_description = form.elements.description.value;
    if (await act("projects_delegate", input)) {
      keys.delegate = newKey();
      form.reset();
      loadRoles().catch(page.fail);
    }
  });
  part("write").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const { playbook, purpose, text } = form.elements;
    const input = { playbook: playbook.value, purpose: purpose.value, text: text.value };
    if (await act("projects_save_playbook", input)) {
      form.reset();
      loadPlaybooks().catch(page.fail);
    }
  });
  part("playbooks").addEventListener("toggle", () => loadPlaybooks().catch(page.fail));
  part("delegate").elements.agent.addEventListener("input", askAboutRole);
  part("upload").addEventListener("change", async (event) => {
    const chosen = [...event.target.files];
    const project = current;
    for (const file of chosen) {
      const input = { project, file: file.name, text: await file.text() };
      if (!(await act("projects_save_file", input))) break;
    }
    event.target.value = "";
  });
  part("keep").addEventListener("click", async () => {
    if (await act("projects_keep_file", { project: reading.project, file: reading.name })) {
      part("keep").hidden = true;
    }
  });
  part("remove").addEventListener("click", async () => {
    const input = { project: reading.project, file: reading.name };
    if (await act("projects_delete_file", input)) closeFile();
  });
  part("download").addEventListener("click", () => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([reading.text], { type: "text/plain" }));
    link.download = reading.name.split("/").pop();
    link.click();
    URL.revokeObjectURL(link.href);
  });
  part("close").addEventListener("click", closeFile);
  loadRoles().catch(page.fail);

  return { refresh, unmount: () => clearTimeout(polling) };
}
