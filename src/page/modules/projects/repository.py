"""The only code that reads or writes the projects tables."""

import sqlite3
from collections.abc import Sequence
from datetime import datetime

from pydantic import TypeAdapter

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.projects.models import (
    FileInfo,
    Goal,
    GoalStatus,
    GoalTask,
    GoalView,
    Playbook,
    Project,
    ProjectFile,
    ProjectSummary,
    Role,
    Step,
    Task,
    TaskKind,
    TaskStatus,
    TaskView,
)

_SHOWN_INSTRUCTIONS = 200
_STEPS = TypeAdapter(list[Step])
_MINE = "id = ? AND worker = ? AND status = 'working'"


class SqliteProjects:
    def __init__(self, database: Database) -> None:
        self._database = database

    # Projects

    def add_project(self, name: str, goal: str, now: datetime, key: str | None) -> bool:
        with self._database.write() as connection:
            if _used(connection, "projects_items", key):
                return True
            cursor = connection.execute(
                "INSERT INTO projects_items (name, goal, created_at, request_key)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (name) DO NOTHING",
                (name, goal, to_storage(now), key),
            )
            return cursor.rowcount == 1

    def projects(self) -> list[Project]:
        with self._database.read() as connection:
            rows = connection.execute("SELECT * FROM projects_items ORDER BY id")
            return [_project(row) for row in rows]

    def project(self, project_id: int) -> Project | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM projects_items WHERE id = ?", (project_id,)
            ).fetchone()
            return None if row is None else _project(row)

    def summaries(self) -> list[ProjectSummary]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT name, goal, archived,"
                " (SELECT count(*) FROM projects_files WHERE project_id = item.id) AS files,"
                " (SELECT count(*) FROM projects_files WHERE project_id = item.id AND draft = 1)"
                "   AS drafts,"
                " (SELECT count(*) FROM projects_tasks WHERE project_id = item.id"
                "   AND status IN ('waiting', 'working')) AS open_tasks"
                " FROM projects_items AS item ORDER BY archived, id DESC"
            )
            return [ProjectSummary(**dict(row)) for row in rows]

    def change_project(self, project_id: int, name: str, goal: str) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute(
                "UPDATE OR IGNORE projects_items SET name = ?, goal = ? WHERE id = ?",
                (name, goal, project_id),
            )
            return cursor.rowcount == 1

    def archive_project(self, project_id: int, archived: bool, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE projects_items SET archived = ? WHERE id = ?", (int(archived), project_id)
            )
            if archived:
                connection.execute(
                    "UPDATE projects_tasks SET status = 'cancelled', step = '',"
                    " finished_at = ? WHERE project_id = ? AND status IN ('waiting', 'working')",
                    (to_storage(now), project_id),
                )
                connection.execute(
                    "UPDATE projects_goals SET status = 'cancelled', finished_at = ?"
                    " WHERE project_id = ? AND status = 'working'",
                    (to_storage(now), project_id),
                )

    def delete_project(self, project_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM projects_items WHERE id = ?", (project_id,))

    # Files

    def add_file(
        self, project_id: int, name: str, text: str, now: datetime, key: str | None
    ) -> bool:
        with self._database.write() as connection:
            if _used(connection, "projects_files", key):
                return True
            return _add_file(connection, project_id, name, text, now, key=key) is not None

    def files(self, project_id: int) -> list[ProjectFile]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM projects_files WHERE project_id = ? ORDER BY name", (project_id,)
            )
            return [_file(row) for row in rows]

    def file_list(self, project_id: int) -> list[FileInfo]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT name, draft, length(text) AS characters, updated_at FROM projects_files"
                " WHERE project_id = ? ORDER BY name",
                (project_id,),
            )
            return [
                FileInfo(
                    name=row["name"],
                    draft=bool(row["draft"]),
                    characters=row["characters"],
                    updated_at=from_storage(row["updated_at"]),
                )
                for row in rows
            ]

    def file(self, project_id: int, name: str) -> ProjectFile | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM projects_files WHERE project_id = ? AND name = ?",
                (project_id, name),
            ).fetchone()
            return None if row is None else _file(row)

    def replace_text(self, file_id: int, text: str, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE projects_files SET text = ?, draft = 0, updated_at = ? WHERE id = ?",
                (text, to_storage(now), file_id),
            )

    def rename_file(self, file_id: int, name: str) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute(
                "UPDATE OR IGNORE projects_files SET name = ? WHERE id = ?", (name, file_id)
            )
            return cursor.rowcount == 1

    def keep_file(self, file_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("UPDATE projects_files SET draft = 0 WHERE id = ?", (file_id,))

    def delete_file(self, file_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM projects_files WHERE id = ?", (file_id,))

    # Roles

    def roles(self) -> list[Role]:
        with self._database.read() as connection:
            rows = connection.execute("SELECT name, description FROM projects_roles ORDER BY name")
            return [Role(**dict(row)) for row in rows]

    def add_role(self, name: str, description: str, now: datetime) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute(
                "INSERT INTO projects_roles (name, description, created_at) VALUES (?, ?, ?)"
                " ON CONFLICT (name) DO NOTHING",
                (name, description, to_storage(now)),
            )
            return cursor.rowcount == 1

    def delete_role(self, name: str) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM projects_roles WHERE name = ?", (name,))

    # Playbooks

    def playbooks(self) -> list[Playbook]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT name, purpose, text FROM projects_playbooks ORDER BY name"
            )
            return [Playbook(**dict(row)) for row in rows]

    def save_playbook(self, playbook: Playbook, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO projects_playbooks (name, purpose, text, updated_at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (name) DO UPDATE SET"
                " purpose = excluded.purpose, text = excluded.text,"
                " updated_at = excluded.updated_at",
                (playbook.name, playbook.purpose, playbook.text, to_storage(now)),
            )

    def delete_playbook(self, name: str) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM projects_playbooks WHERE name = ?", (name,))

    # Tasks

    def add_task(
        self,
        project_id: int,
        agent: str,
        instructions: str,
        now: datetime,
        key: str | None,
        most_open: int,
    ) -> int | None:
        with self._database.write() as connection:
            earlier = _used(connection, "projects_tasks", key)
            if earlier is not None:
                return earlier
            [waiting] = connection.execute(
                "SELECT count(*) FROM projects_tasks WHERE status IN ('waiting', 'working')"
            ).fetchone()
            if waiting >= most_open:
                return None
            cursor = connection.execute(
                "INSERT INTO projects_tasks"
                " (project_id, agent, instructions, status, created_at, request_key)"
                " VALUES (?, ?, ?, 'waiting', ?, ?)",
                (project_id, agent, instructions, to_storage(now), key),
            )
            return cursor.lastrowid

    def tasks(self, limit: int, project_id: int | None = None) -> list[TaskView]:
        return self._views("? IS NULL OR task.project_id = ?", (project_id, project_id), limit)

    def task(self, task_id: int) -> TaskView | None:
        return next(iter(self._views("task.id = ?", (task_id,), 1)), None)

    def cancel_task(self, task_id: int, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE projects_tasks SET status = 'cancelled', step = '', finished_at = ?"
                " WHERE id = ? AND status IN ('waiting', 'working')",
                (to_storage(now), task_id),
            )

    # Goals

    def add_goal(
        self, project_id: int, goal: str, now: datetime, key: str | None, most_open: int
    ) -> int | None:
        with self._database.write() as connection:
            earlier = _used(connection, "projects_goals", key)
            if earlier is not None:
                return earlier
            [working] = connection.execute(
                "SELECT count(*) FROM projects_goals WHERE status = 'working'"
            ).fetchone()
            if working >= most_open:
                return None
            return connection.execute(
                "INSERT INTO projects_goals (project_id, goal, created_at, request_key)"
                " VALUES (?, ?, ?, ?)",
                (project_id, goal, to_storage(now), key),
            ).lastrowid

    def goal_views(
        self, limit: int, project_id: int | None = None, *, working: bool = False
    ) -> list[GoalView]:
        with self._database.read() as connection:
            rows = connection.execute(
                f"{_GOALS} WHERE (? IS NULL OR goal.project_id = ?)"
                " AND (? = 0 OR goal.status = 'working') ORDER BY goal.id DESC LIMIT ?",
                (project_id, project_id, int(working), limit),
            ).fetchall()
            return [_goal_view(row, _goal_tasks(connection, row["id"])) for row in rows]

    def goal_view(self, goal_id: int) -> GoalView | None:
        with self._database.read() as connection:
            row = connection.execute(f"{_GOALS} WHERE goal.id = ?", (goal_id,)).fetchone()
            return None if row is None else _goal_view(row, _goal_tasks(connection, goal_id))

    def cancel_goal(self, goal_id: int, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE projects_tasks SET status = 'cancelled', step = '', finished_at = ?"
                " WHERE goal_id = ? AND status IN ('waiting', 'working')",
                (to_storage(now), goal_id),
            )
            connection.execute(
                "UPDATE projects_goals SET status = 'cancelled', finished_at = ?"
                " WHERE id = ? AND status = 'working'",
                (to_storage(now), goal_id),
            )

    # What the worker needs

    def open_goals(self) -> list[Goal]:
        with self._database.read() as connection:
            rows = connection.execute(f"{_GOALS} WHERE goal.status = 'working' ORDER BY goal.id")
            return [_goal(row) for row in rows]

    def goal(self, goal_id: int) -> Goal | None:
        with self._database.read() as connection:
            row = connection.execute(f"{_GOALS} WHERE goal.id = ?", (goal_id,)).fetchone()
            return None if row is None else _goal(row)

    def goal_tasks(self, goal_id: int) -> list[GoalTask]:
        with self._database.read() as connection:
            return _goal_tasks(connection, goal_id)

    def add_goal_task(
        self, goal: Goal, number: int, kind: TaskKind, agent: str, text: str, now: datetime
    ) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO projects_tasks (project_id, agent, instructions, status, created_at,"
                " request_key, goal_id, kind)"
                " SELECT project_id, ?, ?, 'waiting', ?, ?, id, ? FROM projects_goals"
                " WHERE id = ? AND status = 'working' ON CONFLICT (request_key) DO NOTHING",
                (agent, text, to_storage(now), f"goal {goal.id} {number}", kind.value, goal.id),
            )

    def end_goal(self, goal_id: int, status: GoalStatus, summary: str, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE projects_goals SET status = ?, summary = ?, finished_at = ?"
                " WHERE id = ? AND status = 'working'",
                (status.value, summary, to_storage(now), goal_id),
            )

    def hand_in(
        self, task: Task, worker: str, steps: Sequence[Step], summary: str, now: datetime
    ) -> None:
        """Add steps to the plan of the task's goal and close the task, in one go."""
        with self._database.write() as connection:
            closed = connection.execute(
                "UPDATE projects_tasks SET status = 'done', step = '',"  # noqa: S608 - only fixed text
                f" finished_at = ? WHERE {_MINE}",
                (to_storage(now), task.id, worker),
            )
            if closed.rowcount == 0:
                return
            row = connection.execute(
                "SELECT steps FROM projects_goals WHERE id = ?", (task.goal_id,)
            ).fetchone()
            planned = [*_STEPS.validate_json(row["steps"]), *steps]
            connection.execute(
                "UPDATE projects_goals SET steps = ?, summary = ? WHERE id = ?",
                (_STEPS.dump_json(planned).decode(), summary, task.goal_id),
            )

    def claim(
        self, worker: str, now: datetime, silent_since: datetime, max_attempts: int
    ) -> Task | None:
        with self._database.read() as connection:
            # Asked every few seconds, so do not take the write lock for nothing.
            if not connection.execute(
                "SELECT 1 FROM projects_tasks WHERE status IN ('waiting', 'working')"
            ).fetchone():
                return None
        with self._database.write() as connection:
            silent = (to_storage(silent_since),)
            connection.execute(
                "UPDATE projects_tasks SET status = 'failed', step = '', finished_at = ?,"
                " problem = 'P.A.G.E was stopped in the middle of this, more than once.'"
                " WHERE status = 'working' AND attempts >= ? AND seen_at < ?",
                (to_storage(now), max_attempts, *silent),
            )
            connection.execute(
                "UPDATE projects_tasks SET status = 'waiting', step = '', worker = NULL"
                " WHERE status = 'working' AND seen_at < ?",
                silent,
            )
            row = connection.execute(
                "UPDATE projects_tasks SET status = 'working', worker = ?, seen_at = ?,"
                " step = 'Starting', attempts = attempts + 1"
                " WHERE id = (SELECT min(id) FROM projects_tasks"
                "   WHERE status = 'waiting' AND not_before <= ?)"
                " AND NOT EXISTS (SELECT 1 FROM projects_tasks WHERE status = 'working')"
                " RETURNING *",
                (worker, to_storage(now), to_storage(now)),
            ).fetchone()
            if row is None:
                return None
            return Task(
                id=row["id"],
                project_id=row["project_id"],
                agent=row["agent"],
                instructions=row["instructions"],
                attempts=row["attempts"],
                kind=TaskKind(row["kind"]),
                goal_id=row["goal_id"],
            )

    def sign_in(self, task_id: int, worker: str, step: str, now: datetime) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute(
                f"UPDATE projects_tasks SET step = ?, seen_at = ? WHERE {_MINE}",  # noqa: S608
                (step, to_storage(now), task_id, worker),
            )
            return cursor.rowcount == 1

    def finish(self, task_id: int, worker: str, title: str, text: str, now: datetime) -> str | None:
        with self._database.write() as connection:
            row = connection.execute(
                f"SELECT project_id FROM projects_tasks WHERE {_MINE}",  # noqa: S608
                (task_id, worker),
            ).fetchone()
            if row is None:
                return None
            # Never on top of another file, not even an older draft.
            number = 1
            while True:
                name = f"{title}.md" if number == 1 else f"{title} {number}.md"
                file_id = _add_file(connection, row["project_id"], name, text, now, draft=True)
                if file_id is not None:
                    break
                number += 1
            connection.execute(
                "UPDATE projects_tasks SET status = 'done', step = '', file_id = ?,"
                " finished_at = ? WHERE id = ?",
                (file_id, to_storage(now), task_id),
            )
            return name

    def fail(self, task_id: int, worker: str, problem: str, now: datetime) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute(
                "UPDATE projects_tasks SET status = 'failed', step = '', problem = ?,"  # noqa: S608 - only fixed text
                f" finished_at = ? WHERE {_MINE}",
                (problem, to_storage(now), task_id, worker),
            )
            return cursor.rowcount == 1

    def put_back(self, task_id: int, worker: str, reason: str, until: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE projects_tasks SET status = 'waiting', step = ?, not_before = ?,"  # noqa: S608 - only fixed text
                f" attempts = 0, worker = NULL WHERE {_MINE}",
                (reason, to_storage(until), task_id, worker),
            )

    def _views(self, condition: str, values: tuple[object, ...], limit: int) -> list[TaskView]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT task.*, item.name AS project, file.name AS file FROM projects_tasks AS task"  # noqa: S608 - only fixed text
                " JOIN projects_items AS item ON item.id = task.project_id"
                " LEFT JOIN projects_files AS file ON file.id = task.file_id"
                f" WHERE {condition} ORDER BY task.id DESC LIMIT ?",
                (*values, limit),
            )
            return [_task_view(row) for row in rows]


_GOALS = (
    "SELECT goal.*, item.name AS project, item.archived AS archived FROM projects_goals AS goal"
    " JOIN projects_items AS item ON item.id = goal.project_id"
)


def _goal(row: sqlite3.Row) -> Goal:
    return Goal(
        id=row["id"],
        project_id=row["project_id"],
        project=row["project"],
        archived=bool(row["archived"]),
        text=row["goal"],
        steps=_STEPS.validate_json(row["steps"]),
        summary=row["summary"],
    )


def _goal_tasks(connection: sqlite3.Connection, goal_id: int) -> list[GoalTask]:
    rows = connection.execute(
        "SELECT task.*, file.name AS file FROM projects_tasks AS task"
        " LEFT JOIN projects_files AS file ON file.id = task.file_id"
        " WHERE task.goal_id = ? ORDER BY task.id",
        (goal_id,),
    )
    return [
        GoalTask(
            kind=TaskKind(row["kind"]),
            agent=row["agent"],
            status=TaskStatus(row["status"]),
            file=row["file"],
            problem=row["problem"],
        )
        for row in rows
    ]


def _goal_view(row: sqlite3.Row, tasks: Sequence[GoalTask]) -> GoalView:
    goal = _goal(row)
    over = [task for task in tasks if task.kind is TaskKind.WRITE and task.status in _OVER]
    return GoalView(
        id=goal.id,
        project=goal.project,
        goal=_shortened(goal.text),
        status=GoalStatus(row["status"]),
        steps_done=len(over),
        steps=len(goal.steps),
        summary=goal.summary if row["status"] != GoalStatus.WORKING else "",
        files=[task.file for task in tasks if task.file is not None],
    )


_OVER = {TaskStatus.DONE, TaskStatus.FAILED}


def _shortened(text: str) -> str:
    if len(text) <= _SHOWN_INSTRUCTIONS:
        return text
    return f"{text[:_SHOWN_INSTRUCTIONS]}..."


def _used(connection: sqlite3.Connection, table: str, key: str | None) -> int | None:
    """The row that the same request made earlier, if any."""
    row = connection.execute(
        f"SELECT id FROM {table} WHERE request_key = ?",  # noqa: S608 - only fixed names above
        (key,),
    ).fetchone()
    return None if row is None else row["id"]


def _add_file(
    connection: sqlite3.Connection,
    project_id: int,
    name: str,
    text: str,
    now: datetime,
    *,
    draft: bool = False,
    key: str | None = None,
) -> int | None:
    """Returns the new file's id, or None if the name is taken."""
    cursor = connection.execute(
        "INSERT INTO projects_files (project_id, name, text, draft, updated_at, request_key)"
        " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (project_id, name) DO NOTHING",
        (project_id, name, text, int(draft), to_storage(now), key),
    )
    return cursor.lastrowid if cursor.rowcount == 1 else None


def _project(row: sqlite3.Row) -> Project:
    return Project(id=row["id"], name=row["name"], goal=row["goal"], archived=bool(row["archived"]))


def _file(row: sqlite3.Row) -> ProjectFile:
    return ProjectFile(
        id=row["id"],
        name=row["name"],
        draft=bool(row["draft"]),
        text=row["text"],
        updated_at=from_storage(row["updated_at"]),
    )


def _task_view(row: sqlite3.Row) -> TaskView:
    return TaskView(
        id=row["id"],
        project=row["project"],
        agent=row["agent"],
        kind=TaskKind(row["kind"]),
        instructions=_shortened(row["instructions"]),
        status=TaskStatus(row["status"]),
        step=row["step"],
        problem=row["problem"],
        file=row["file"],
        created_at=from_storage(row["created_at"]),
        finished_at=None if row["finished_at"] is None else from_storage(row["finished_at"]),
    )
