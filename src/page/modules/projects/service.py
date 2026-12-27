"""The logic of projects, their files, and handing work to agents.

Files are text in the database, not on the disk. So a backup holds them, and no file name can lead
anywhere else. What the agents do with a task is in `worker.py` and `agents.py`.
"""

from datetime import datetime, timedelta
from typing import Protocol

from page.core.errors import PageError
from page.core.ports import Clock
from page.core.registry import Button, Row, Signal, Tile
from page.modules.projects.agents import BUILT_IN_ROLES
from page.modules.projects.models import (
    AddRole,
    ArchiveProject,
    ChosenFile,
    ChosenGoal,
    ChosenPlaybook,
    ChosenProject,
    ChosenRole,
    ChosenTask,
    CreateProject,
    Delegate,
    Deleted,
    EditProject,
    FileInfo,
    FileText,
    GoalStatus,
    GoalView,
    NoInput,
    Playbook,
    PlaybookList,
    Project,
    ProjectDetails,
    ProjectFile,
    ProjectList,
    ProjectSummary,
    Pursue,
    ReadFile,
    RenameFile,
    ReplaceFile,
    Role,
    RoleList,
    SaveFile,
    SavePlaybook,
    TaskList,
    TaskView,
)

MOST_OPEN_TASKS = 10
"""How many tasks may wait, so that a confused model cannot keep the agents busy for days."""
MOST_ROLES = 50
MOST_PLAYBOOKS = 30
"""Every playbook costs a line in every task, so there is a limit."""
MOST_OPEN_GOALS = 3
FORGOTTEN_AFTER = timedelta(days=2)
"""From here on, a draft that nobody has read is worth a word."""
_SHOWN_TASKS = 10
_SHOWN_GOALS = 3
_LONGEST_READ = 50_000


class Store(Protocol):
    """Where projects are kept. A method that adds returns the earlier result for a known key."""

    def add_project(self, name: str, goal: str, now: datetime, key: str | None) -> bool:
        """False if the name is taken."""
        ...

    def projects(self) -> list[Project]: ...

    def summaries(self) -> list[ProjectSummary]: ...

    def change_project(self, project_id: int, name: str, goal: str) -> bool:
        """False if the name is taken."""
        ...

    def archive_project(self, project_id: int, archived: bool, now: datetime) -> None:
        """Archiving also cancels the project's open tasks."""
        ...

    def delete_project(self, project_id: int) -> None: ...

    def add_file(
        self, project_id: int, name: str, text: str, now: datetime, key: str | None
    ) -> bool:
        """False if the name is taken."""
        ...

    def files(self, project_id: int) -> list[ProjectFile]: ...

    def file_list(self, project_id: int) -> list[FileInfo]: ...

    def file(self, project_id: int, name: str) -> ProjectFile | None: ...

    def replace_text(self, file_id: int, text: str, now: datetime) -> None: ...

    def rename_file(self, file_id: int, name: str) -> bool:
        """False if the name is taken."""
        ...

    def keep_file(self, file_id: int) -> None: ...

    def delete_file(self, file_id: int) -> None: ...

    def roles(self) -> list[Role]:
        """Those that the owner added."""
        ...

    def add_role(self, name: str, description: str, now: datetime) -> bool:
        """False if the name is taken."""
        ...

    def delete_role(self, name: str) -> None: ...

    def playbooks(self) -> list[Playbook]: ...

    def save_playbook(self, playbook: Playbook, now: datetime) -> None:
        """Also replaces one of the same name."""
        ...

    def delete_playbook(self, name: str) -> None: ...

    def add_task(
        self,
        project_id: int,
        agent: str,
        instructions: str,
        now: datetime,
        key: str | None,
        most_open: int,
    ) -> int | None:
        """The new task's id, or None if too many are open."""
        ...

    def tasks(self, limit: int, project_id: int | None = None) -> list[TaskView]: ...

    def task(self, task_id: int) -> TaskView | None: ...

    def cancel_task(self, task_id: int, now: datetime) -> None: ...

    def add_goal(
        self, project_id: int, goal: str, now: datetime, key: str | None, most_open: int
    ) -> int | None:
        """The new goal's id, or None if too many are open."""
        ...

    def goal_views(
        self, limit: int, project_id: int | None = None, *, working: bool = False
    ) -> list[GoalView]:
        """The latest first. `working` leaves out those that are over."""
        ...

    def goal_view(self, goal_id: int) -> GoalView | None: ...

    def cancel_goal(self, goal_id: int, now: datetime) -> None:
        """Also cancels the task that an agent does for it now."""
        ...


class ProjectService:
    def __init__(self, store: Store, clock: Clock, *, can_delegate: bool) -> None:
        self._store = store
        self._clock = clock
        self._can_delegate = can_delegate

    # Projects

    def create(self, request: CreateProject) -> ProjectDetails:
        _refuse_private(request.private)
        if not self._store.add_project(
            request.name, request.goal, self._clock.now(), request.request_key
        ):
            raise _name_taken(request.name)
        return self._details(self._project(request.name))

    def overview(self, request: NoInput) -> ProjectList:
        del request
        return ProjectList(projects=self._store.summaries())

    def show(self, request: ChosenProject) -> ProjectDetails:
        return self._details(self._project(request.project))

    def edit(self, request: EditProject) -> ProjectDetails:
        _refuse_private(request.private)
        project = self._project(request.project, exact=True)
        name, goal = _edited(project, request)
        if not self._store.change_project(project.id, name, goal):
            raise _name_taken(name)
        return self._details(self._project(name, exact=True))

    def describe_edit(self, request: EditProject) -> str:
        _refuse_private(request.private)
        project = self._project(request.project, exact=True)
        name, goal = _edited(project, request)
        changes: list[str] = []
        if name != project.name:
            changes.append(f"Rename the project “{project.name}” to “{name}”.")
        if goal != project.goal:
            changes.append(
                f"Change the goal of “{project.name}” from “{project.goal}” to “{goal}”."
            )
        return " ".join(changes) or f"Change nothing in “{project.name}”."

    def archive(self, request: ArchiveProject) -> ProjectDetails:
        project = self._project(request.project)
        self._store.archive_project(project.id, request.archived, self._clock.now())
        return self._details(self._project(project.name, exact=True))

    def delete(self, request: ChosenProject) -> Deleted:
        project = self._project(request.project, exact=True)
        self._store.delete_project(project.id)
        return Deleted(deleted=project.name)

    def describe_delete(self, request: ChosenProject) -> str:
        project = self._project(request.project, exact=True)
        count = len(self._store.file_list(project.id))
        files = "1 file" if count == 1 else f"{count} files"
        return (
            f"Delete the project “{project.name}” with its {files} and everything its agents did."
            " This cannot be undone."
        )

    # Files

    def save_file(self, request: SaveFile) -> FileText:
        _refuse_private(request.private)
        project = self._open_project(request.project)
        if not self._store.add_file(
            project.id, request.file, request.text, self._clock.now(), request.request_key
        ):
            raise PageError(
                "projects_file_exists",
                f"{project.name} already has a file {request.file}. Use another name.",
            )
        return self.read_file(ReadFile(project=project.name, file=request.file))

    def read_file(self, request: ReadFile) -> FileText:
        project, file = self._file(request)
        return FileText(
            project=project.name,
            name=file.name,
            draft=file.draft,
            characters=len(file.text),
            start=request.start,
            text=file.text[request.start : request.start + _LONGEST_READ],
        )

    def replace_file(self, request: ReplaceFile) -> FileText:
        _refuse_private(request.private)
        project, file = self._file(request, exact=True)
        self._store.replace_text(file.id, request.text, self._clock.now())
        return self.read_file(ReadFile(project=project.name, file=file.name))

    def describe_replace(self, request: ReplaceFile) -> str:
        _refuse_private(request.private)
        project, file = self._file(request, exact=True)
        return (
            f"Replace the text of “{file.name}” in “{project.name}” ({len(file.text)} characters)"
            f" with this ({len(request.text)} characters). The old text is lost.\n\n{request.text}"
        )

    def rename_file(self, request: RenameFile) -> ProjectDetails:
        _refuse_private(request.private)
        project, file = self._file(request)
        if not self._store.rename_file(file.id, request.new_name):
            raise PageError(
                "projects_file_exists", f"{project.name} already has a file {request.new_name}."
            )
        return self._details(project)

    def keep_file(self, request: ChosenFile) -> ProjectDetails:
        """Accept an agent's draft. Accepting it again is fine."""
        project, file = self._file(request)
        self._store.keep_file(file.id)
        return self._details(project)

    def delete_file(self, request: ChosenFile) -> Deleted:
        _, file = self._file(request, exact=True)
        self._store.delete_file(file.id)
        return Deleted(deleted=file.name)

    def describe_delete_file(self, request: ChosenFile) -> str:
        project, file = self._file(request, exact=True)
        return (
            f"Delete the file “{file.name}” ({len(file.text)} characters) from “{project.name}”."
            " This cannot be undone."
        )

    def all_files(self, project: str) -> list[ProjectFile]:
        """Every file with its text, to copy them out of the database."""
        return self._store.files(self._project(project).id)

    # Agents

    def delegate(self, request: Delegate) -> TaskView:
        """Put a task in the queue. An agent takes it within seconds, if none is busy."""
        _refuse_private(request.private)
        project = self._open_project(request.project)
        self._require_model()
        self._learn(request)
        task_id = self._store.add_task(
            project.id,
            request.agent,
            request.instructions,
            self._clock.now(),
            request.request_key,
            MOST_OPEN_TASKS,
        )
        if task_id is None:
            raise PageError(
                "projects_too_many_tasks",
                f"{MOST_OPEN_TASKS} tasks are waiting already. Cancel one or wait.",
            )
        return self._task(task_id)

    def pursue(self, request: Pursue) -> GoalView:
        """Give a goal to a team. It makes its own plan, and starts within seconds."""
        _refuse_private(request.private)
        project = self._open_project(request.project)
        self._require_model()
        goal_id = self._store.add_goal(
            project.id, request.goal, self._clock.now(), request.request_key, MOST_OPEN_GOALS
        )
        if goal_id is None:
            raise PageError(
                "projects_too_many_goals",
                f"Teams work on {MOST_OPEN_GOALS} goals already. Stop one or wait.",
            )
        return self._goal(goal_id)

    def stop_goal(self, request: ChosenGoal) -> GoalView:
        """End the work on a goal. What was written stays. One that is over stays as it is."""
        self._goal(request.goal_id)
        self._store.cancel_goal(request.goal_id, self._clock.now())
        return self._goal(request.goal_id)

    def roles(self, request: NoInput) -> RoleList:
        """Every role that an agent can take. Any other can be described."""
        del request
        return RoleList(roles=[*BUILT_IN_ROLES, *self._store.roles()])

    def add_role(self, request: AddRole) -> Role:
        """Describe a new role. Doing it again with the same words is fine."""
        _refuse_private(request.private)
        role = Role(name=request.role, description=request.description)
        known = self.roles(NoInput()).roles
        same = next((item for item in known if item.name == role.name), None)
        if same is not None:
            if same.description == role.description:
                return same
            raise PageError(
                "projects_role_exists",
                f"There is already a role {role.name}. Use another name, or delete it first.",
            )
        if len(known) >= MOST_ROLES:
            raise PageError("projects_too_many_roles", f"There are {MOST_ROLES} roles already.")
        self._store.add_role(role.name, role.description, self._clock.now())
        return role

    def delete_role(self, request: ChosenRole) -> Deleted:
        """Delete a role. Deleting it again is fine."""
        if any(role.name == request.role for role in BUILT_IN_ROLES):
            raise PageError("projects_role_built_in", f"The {request.role} comes with P.A.G.E.")
        self._store.delete_role(request.role)
        return Deleted(deleted=request.role)

    def describe_delete_role(self, request: ChosenRole) -> str:
        role = next((item for item in self._store.roles() if item.name == request.role), None)
        if role is None:
            raise PageError("projects_role_unknown", f"You have added no role {request.role}.")
        return f"Delete the role “{role.name}”: {role.description}"

    def playbooks(self, request: NoInput) -> PlaybookList:
        del request
        return PlaybookList(playbooks=self._store.playbooks())

    def read_playbook(self, request: ChosenPlaybook) -> Playbook:
        found = self._playbook(request.playbook)
        if found is None:
            names = ", ".join(item.name for item in self._store.playbooks()) or "none yet"
            raise PageError(
                "projects_playbook_unknown",
                f"There is no playbook {request.playbook}. There are: {names}.",
            )
        return found

    def save_playbook(self, request: SavePlaybook) -> Playbook:
        """Write down how a kind of work is done. The same name replaces the old text."""
        self._check_playbook(request)
        playbook = Playbook(name=request.playbook, purpose=request.purpose, text=request.text)
        self._store.save_playbook(playbook, self._clock.now())
        return playbook

    def describe_save_playbook(self, request: SavePlaybook) -> str:
        self._check_playbook(request)
        old = self._playbook(request.playbook)
        start = "Save the new playbook" if old is None else "Replace the text of the playbook"
        lost = "" if old is None else " The old text is lost."
        return (
            f"{start} “{request.playbook}”, for {request.purpose}. Agents will follow it.{lost}"
            f"\n\n{request.text}"
        )

    def delete_playbook(self, request: ChosenPlaybook) -> Deleted:
        """Delete a playbook. Deleting it again is fine."""
        self._store.delete_playbook(request.playbook)
        return Deleted(deleted=request.playbook)

    def describe_delete_playbook(self, request: ChosenPlaybook) -> str:
        found = self.read_playbook(request)
        return f"Delete the playbook “{found.name}”. This cannot be undone.\n\n{found.text}"

    def agents(self, request: NoInput) -> TaskList:
        """The latest tasks of all projects, newest first, and the goals that teams work on."""
        del request
        return TaskList(
            tasks=self._store.tasks(_SHOWN_TASKS),
            goals=self._store.goal_views(MOST_OPEN_GOALS, working=True),
        )

    def cancel(self, request: ChosenTask) -> TaskView:
        """Stop a task. One that is already over stays as it is."""
        self._task(request.task_id)
        self._store.cancel_task(request.task_id, self._clock.now())
        return self._task(request.task_id)

    def briefing(self) -> list[str]:
        """What is worth mentioning in the daily briefing."""
        return [
            f"{item.name}: {'1 draft' if item.drafts == 1 else f'{item.drafts} drafts'} to read"
            for item in self._store.summaries()
            if item.drafts and not item.archived
        ]

    def signals(self) -> list[Signal]:
        """New drafts, for schedules only, and drafts that have been waiting for a while."""
        now = self._clock.now()
        tasks = self._store.tasks(_SHOWN_TASKS)
        finished = [
            # The owner gets a message about it from the worker already.
            Signal(
                f"draft-{task.id}",
                f"The {task.agent} finished {task.file} in {task.project}.",
                event="draft",
                silent=True,
            )
            for task in tasks
            if task.finished_at is not None and task.file is not None
        ]
        finished += [
            Signal(
                f"goal-{goal.id}",
                f"The team is done with “{goal.goal}” in {goal.project}.",
                event="goal",
                silent=True,
            )
            for goal in self._store.goal_views(_SHOWN_TASKS)
            if goal.status is GoalStatus.DONE
        ]
        return finished + [
            Signal(
                f"unread-{task.id}",
                f"The draft {task.file} in {task.project} is still waiting for you.",
            )
            for task in tasks
            if task.finished_at is not None
            and task.file is not None
            and now - task.finished_at > FORGOTTEN_AFTER
            and self._is_draft(task)
        ]

    def tile(self) -> Tile:
        """What the agents do now."""
        rows = [
            Row(
                f"{task.agent.capitalize()} in {task.project}",
                task.instructions[:120],
                task.step or task.status.value,
            )
            for task in self._store.tasks(_SHOWN_TASKS)
            if task.finished_at is None
        ]
        rows += [
            Row(
                f"Team in {goal.project}",
                goal.goal[:120],
                f"{goal.steps_done} of {goal.steps}" if goal.steps else "planning",
                goal.steps_done / goal.steps if goal.steps else 0,
            )
            for goal in self._store.goal_views(MOST_OPEN_GOALS, working=True)
        ]
        return Tile("Agents", rows or [Row("All agents are free")])

    def waiting(self) -> list[Row]:
        """The drafts that the owner has not accepted yet, the oldest first."""
        drafts = [
            (file, project)
            for project in self._store.projects()
            if not project.archived
            for file in self._store.file_list(project.id)
            if file.draft
        ]
        drafts.sort(key=lambda draft: draft[0].updated_at)
        return [
            Row(
                file.name,
                f"A draft in {project.name}",
                button=Button(
                    "Keep", "projects_keep_file", {"project": project.name, "file": file.name}
                ),
            )
            for file, project in drafts
        ]

    # Helpers

    def _require_model(self) -> None:
        if not self._can_delegate:
            raise PageError("projects_no_model", "Agents need a model, and none is set up.")

    def _playbook(self, name: str) -> Playbook | None:
        return next((item for item in self._store.playbooks() if item.name == name), None)

    def _check_playbook(self, request: SavePlaybook) -> None:
        _refuse_private(request.private)
        others = [item for item in self._store.playbooks() if item.name != request.playbook]
        if len(others) >= MOST_PLAYBOOKS:
            raise PageError(
                "projects_too_many_playbooks", f"There are {MOST_PLAYBOOKS} playbooks already."
            )

    def _goal(self, goal_id: int) -> GoalView:
        goal = self._store.goal_view(goal_id)
        if goal is None:
            raise PageError("projects_goal_unknown", "There is no such goal.")
        return goal

    def _learn(self, request: Delegate) -> None:
        """Make sure that the role exists, and keep a new one for the next time."""
        roles = self.roles(NoInput()).roles
        if any(role.name == request.agent for role in roles):
            return
        if request.role_description is None:
            names = ", ".join(role.name for role in roles)
            raise PageError(
                "projects_role_unknown",
                f"There is no {request.agent} yet. Say in role_description what this role is good"
                f" at, or use one of these: {names}.",
            )
        self.add_role(AddRole(role=request.agent, description=request.role_description))

    def _is_draft(self, task: TaskView) -> bool:
        project = next((item for item in self._store.projects() if item.name == task.project), None)
        if project is None or project.archived:
            return False
        return any(
            file.draft and file.name == task.file for file in self._store.file_list(project.id)
        )

    def _details(self, project: Project) -> ProjectDetails:
        return ProjectDetails(
            name=project.name,
            goal=project.goal,
            archived=project.archived,
            files=self._store.file_list(project.id),
            tasks=self._store.tasks(_SHOWN_TASKS, project.id),
            goals=self._store.goal_views(_SHOWN_GOALS, project.id),
        )

    def _project(self, name: str, *, exact: bool = False) -> Project:
        """Find a project by name. Part of a name is enough, except for what cannot be undone."""
        projects = self._store.projects()
        wanted = name.casefold()
        for project in projects:
            if project.name.casefold() == wanted:
                return project
        similar = [project for project in projects if wanted in project.name.casefold()]
        if len(similar) == 1 and not exact:
            return similar[0]
        names = ", ".join(project.name for project in (similar or projects)[:10])
        hint = f"Did you mean one of these: {names}?" if names else "There are no projects yet."
        raise PageError("projects_unknown", f"There is no project called {name}. {hint}")

    def _open_project(self, name: str) -> Project:
        project = self._project(name)
        if project.archived:
            raise PageError(
                "projects_archived", f"{project.name} is archived. Bring it back first."
            )
        return project

    def _file(self, request: ChosenFile, *, exact: bool = False) -> tuple[Project, ProjectFile]:
        project = self._project(request.project, exact=exact)
        file = self._store.file(project.id, request.file)
        if file is None:
            raise PageError(
                "projects_file_unknown", f"{project.name} has no file called {request.file}."
            )
        return project, file

    def _task(self, task_id: int) -> TaskView:
        task = self._store.task(task_id)
        if task is None:
            raise PageError("projects_task_unknown", "There is no such task.")
        return task


def _refuse_private(private: bool) -> None:
    """Agents and the chat may use a cloud model, so nothing private may end up in a project."""
    if private:
        raise PageError(
            "projects_private",
            "This conversation is private, and cloud models can read projects. Nothing"
            " was saved. Switch Private off to do this, or use the Projects card on the page.",
        )


def _edited(project: Project, request: EditProject) -> tuple[str, str]:
    return (
        project.name if request.new_name is None else request.new_name,
        project.goal if request.new_goal is None else request.new_goal,
    )


def _name_taken(name: str) -> PageError:
    return PageError("projects_name_taken", f"There is already a project called {name}.")
