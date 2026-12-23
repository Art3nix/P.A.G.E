"""The logic of projects, their files, and handing work to agents.

Files are text in the database, not on the disk. So a backup holds them, and no file name can lead
anywhere else. What the agents do with a task is in `worker.py` and `agents.py`.
"""

from datetime import datetime
from typing import Protocol

from page.core.errors import PageError
from page.core.ports import Clock
from page.modules.projects.models import (
    AgentName,
    ArchiveProject,
    ChosenFile,
    ChosenProject,
    ChosenTask,
    CreateProject,
    Delegate,
    Deleted,
    EditProject,
    FileInfo,
    FileText,
    NoInput,
    Project,
    ProjectDetails,
    ProjectFile,
    ProjectList,
    ProjectSummary,
    ReadFile,
    RenameFile,
    ReplaceFile,
    SaveFile,
    TaskList,
    TaskView,
)

MOST_OPEN_TASKS = 10
"""How many tasks may wait, so that a confused model cannot keep the agents busy for days."""
_SHOWN_TASKS = 10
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

    def add_task(
        self,
        project_id: int,
        agent: AgentName,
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
        if not self._can_delegate:
            raise PageError("projects_no_model", "Agents need a model, and none is set up.")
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

    def agents(self, request: NoInput) -> TaskList:
        """The latest tasks of all projects, newest first."""
        del request
        return TaskList(tasks=self._store.tasks(_SHOWN_TASKS))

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

    # Helpers

    def _details(self, project: Project) -> ProjectDetails:
        return ProjectDetails(
            name=project.name,
            goal=project.goal,
            archived=project.archived,
            files=self._store.file_list(project.id),
            tasks=self._store.tasks(_SHOWN_TASKS, project.id),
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
