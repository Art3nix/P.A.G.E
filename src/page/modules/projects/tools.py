"""The projects tools, and the sentences that run them without a model."""

from page.core.phrases import Phrase, Text
from page.core.registry import Access, Registry, Tool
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
    EditProject,
    GoalStatus,
    GoalView,
    NoInput,
    Playbook,
    PlaybookList,
    ProjectDetails,
    ProjectList,
    Pursue,
    ReadFile,
    RenameFile,
    ReplaceFile,
    RoleList,
    SaveFile,
    SavePlaybook,
    TaskKind,
    TaskList,
    TaskStatus,
    TaskView,
)
from page.modules.projects.service import ProjectService

_REPLY_LINES = 5


def add_tools(registry: Registry, service: ProjectService) -> None:
    _add_project_tools(registry, service)
    _add_file_tools(registry, service)
    _add_agent_tools(registry, service)
    _add_playbook_tools(registry, service)
    _add_phrases(registry)


def _add_project_tools(registry: Registry, service: ProjectService) -> None:
    registry.add_tool(
        Tool(
            "projects_create",
            "Start a project: a place for files and for agents that work on one idea.",
            Access.ADD,
            CreateProject,
            service.create,
        )
    )
    registry.add_tool(
        Tool("projects_list", "List all projects.", Access.READ, NoInput, service.overview)
    )
    registry.add_tool(
        Tool(
            "projects_show",
            "Show one project: its goal, its files and what agents did.",
            Access.READ,
            ChosenProject,
            service.show,
        )
    )
    registry.add_tool(
        Tool(
            "projects_edit",
            "Change the name or the goal of a project.",
            Access.NEEDS_APPROVAL,
            EditProject,
            service.edit,
            service.describe_edit,
        )
    )
    registry.add_tool(
        Tool(
            "projects_archive",
            "Put a finished project aside, or bring it back. Cancels its open tasks.",
            Access.ADD,
            ArchiveProject,
            service.archive,
        )
    )
    registry.add_tool(
        Tool(
            "projects_delete",
            "Delete a project with all its files for good.",
            Access.NEEDS_APPROVAL,
            ChosenProject,
            service.delete,
            service.describe_delete,
        )
    )


def _add_file_tools(registry: Registry, service: ProjectService) -> None:
    registry.add_tool(
        Tool(
            "projects_save_file",
            "Save a new text file in a project, such as notes. Agents can read it.",
            Access.ADD,
            SaveFile,
            service.save_file,
        )
    )
    registry.add_tool(
        Tool(
            "projects_read_file", "Read a project's file.", Access.READ, ReadFile, service.read_file
        )
    )
    registry.add_tool(
        Tool(
            "projects_replace_file",
            "Replace the whole text of a file.",
            Access.NEEDS_APPROVAL,
            ReplaceFile,
            service.replace_file,
            service.describe_replace,
        )
    )
    registry.add_tool(
        Tool(
            "projects_rename_file",
            "Rename a file or move it to another folder of its project.",
            Access.ADD,
            RenameFile,
            service.rename_file,
        )
    )
    registry.add_tool(
        Tool(
            "projects_keep_file",
            "Accept an agent's draft as a normal file. Only when the owner says so.",
            Access.ADD,
            ChosenFile,
            service.keep_file,
        )
    )
    registry.add_tool(
        Tool(
            "projects_delete_file",
            "Delete a project's file for good.",
            Access.NEEDS_APPROVAL,
            ChosenFile,
            service.delete_file,
            service.describe_delete_file,
        )
    )


def _add_agent_tools(registry: Registry, service: ProjectService) -> None:
    registry.add_tool(
        Tool(
            "projects_delegate",
            "Hand longer work, such as a business plan, to an agent in a project. If there is no"
            " fitting project, create it first. The agent works in the background and writes a"
            " draft; the owner gets a message when it is ready. The agent can take any role: if no"
            " existing one fits, invent a better one and describe it.",
            Access.ADD,
            Delegate,
            service.delegate,
        )
    )
    registry.add_tool(
        Tool(
            "projects_pursue",
            "Give a larger goal to a team of agents in a project, such as preparing to open a shop."
            " The team plans the steps, does them one after the other and reviews the result."
            " That takes long, so use projects_delegate for a single document.",
            Access.ADD,
            Pursue,
            service.pursue,
        )
    )
    registry.add_tool(
        Tool(
            "projects_stop_goal",
            "Stop a team. What it wrote so far stays.",
            Access.ADD,
            ChosenGoal,
            service.stop_goal,
        )
    )
    registry.add_tool(
        Tool(
            "projects_agents",
            "Show what the agents are doing and did lately.",
            Access.READ,
            NoInput,
            service.agents,
        )
    )
    registry.add_tool(
        Tool(
            "projects_roles",
            "List the roles that agents can take, with their descriptions.",
            Access.READ,
            NoInput,
            service.roles,
        )
    )
    registry.add_tool(
        Tool(
            "projects_add_role",
            "Describe a new role for agents, such as 'tax adviser'.",
            Access.ADD,
            AddRole,
            service.add_role,
        )
    )
    registry.add_tool(
        Tool(
            "projects_delete_role",
            "Delete a role that was added.",
            Access.NEEDS_APPROVAL,
            ChosenRole,
            service.delete_role,
            service.describe_delete_role,
        )
    )
    registry.add_tool(
        Tool("projects_cancel", "Stop an agent's task.", Access.ADD, ChosenTask, service.cancel)
    )


def _add_playbook_tools(registry: Registry, service: ProjectService) -> None:
    registry.add_tool(
        Tool(
            "projects_playbooks",
            "List the playbooks: how the owner wants agents to do a kind of work.",
            Access.READ,
            NoInput,
            service.playbooks,
        )
    )
    registry.add_tool(
        Tool(
            "projects_read_playbook",
            "Read one playbook.",
            Access.READ,
            ChosenPlaybook,
            service.read_playbook,
        )
    )
    registry.add_tool(
        Tool(
            "projects_save_playbook",
            "Write down how agents should do a kind of work from now on, or replace that text.",
            Access.NEEDS_APPROVAL,
            SavePlaybook,
            service.save_playbook,
            service.describe_save_playbook,
        )
    )
    registry.add_tool(
        Tool(
            "projects_delete_playbook",
            "Delete a playbook.",
            Access.NEEDS_APPROVAL,
            ChosenPlaybook,
            service.delete_playbook,
            service.describe_delete_playbook,
        )
    )


def _add_phrases(registry: Registry) -> None:
    """Only for looking. A sentence that starts something needs a model to be understood."""
    registry.add_phrase(
        Phrase(
            "projects_list",
            ("(list|show) [me] [all|my|the|all my] projects", "what [are my] projects do I have"),
            _list,
            "show my projects",
        )
    )
    registry.add_phrase(
        Phrase(
            "projects_show",
            ("(show|open) [me] [the|my] project {project}",),
            _show,
            "show project tea shop",
            {"project": Text()},
        )
    )
    registry.add_phrase(
        Phrase(
            "projects_agents",
            ("what are (the|my) agents (doing|working on) [now|right now]", "[show] agent status"),
            _agents,
            "what are my agents doing",
        )
    )
    registry.add_phrase(
        # Mostly for schedules, which need a sentence that works without a model.
        Phrase(
            "projects_delegate",
            ("(let|have) the {agent} work (in|on) [project] {project} on {instructions}",),
            _delegated,
            "let the researcher work in tea shop on new competitors",
            {"agent": Text(form="(?!team$).+"), "project": Text(), "instructions": Text()},
        )
    )
    registry.add_phrase(
        Phrase(
            "projects_pursue",
            ("(let|have) the team work (in|on) [project] {project} on {goal}",),
            _pursued,
            "let the team work in tea shop on a plan for the opening",
            {"project": Text(), "goal": Text()},
        )
    )
    registry.add_phrase(
        Phrase(
            "projects_roles",
            ("(what|which) (roles|agents) (are there|do I have)", "(show|list) [my|the] roles"),
            _roles,
            "which roles are there",
        )
    )
    registry.add_phrase(
        Phrase(
            "projects_playbooks",
            (
                "(list|show) [me] [all|my|the] playbooks",
                "(what|which) playbooks (are there|do I have)",
            ),
            _playbooks,
            "show my playbooks",
        )
    )
    registry.add_phrase(
        Phrase(
            "projects_read_playbook",
            ("(show|open|read) [me] [the|my] playbook {playbook}",),
            _playbook,
            "show playbook business plan",
            {"playbook": Text()},
        )
    )


def _playbooks(found: PlaybookList) -> str:
    lines = [f"- {item.name}: for {item.purpose}" for item in found.playbooks]
    return "\n".join(lines) or "There are no playbooks yet."


def _playbook(found: Playbook) -> str:
    return f"{found.name}, for {found.purpose}:\n{found.text}"


def _delegated(task: TaskView) -> str:
    return f"The {task.agent} starts on it in {task.project}, as task {task.id}."


def _pursued(goal: GoalView) -> str:
    return f"The team in {goal.project} makes a plan now. I will tell you when it is done."


def _roles(result: RoleList) -> str:
    names = ", ".join(role.name for role in result.roles)
    return f"{names}. Any other role works too: just describe it."


def _list(result: ProjectList) -> str:
    names = [item.name for item in result.projects if not item.archived]
    return f"Your projects: {', '.join(names)}." if names else "You have no open projects."


def _show(project: ProjectDetails) -> str:
    lines = [f"{project.name}: {project.goal or 'no goal written down'}"]
    lines += [f"- {file.name}{' (draft)' if file.draft else ''}" for file in project.files]
    if not project.files:
        lines.append("No files yet.")
    lines += map(_goal, project.goals)
    return "\n".join([*lines, *map(_task, project.tasks[:_REPLY_LINES])])


def _agents(result: TaskList) -> str:
    lines = [*map(_goal, result.goals), *map(_task, result.tasks[:_REPLY_LINES])]
    return "\n".join(lines) or "No agent has done anything yet."


def _goal(goal: GoalView) -> str:
    who = f"The team in {goal.project}"
    match goal.status:
        case GoalStatus.WORKING if goal.steps:
            return f"{who} has done {goal.steps_done} of {goal.steps} steps: {goal.goal}"
        case GoalStatus.WORKING:
            return f"{who} is planning: {goal.goal}"
        case GoalStatus.DONE:
            return f"{who} is done with: {goal.goal}. {goal.summary}"
        case GoalStatus.FAILED:
            return f"{who} gave up on: {goal.goal}. {goal.summary}"
        case GoalStatus.CANCELLED:
            return f"{who} was stopped: {goal.goal}"


def _task(task: TaskView) -> str:
    who = f"The {task.agent} in {task.project}"
    match task.status:
        case TaskStatus.WAITING:
            return f"{who} is waiting. {task.step}".strip()
        case TaskStatus.WORKING:
            return f"{who} is working: {task.step.lower()}."
        case TaskStatus.DONE:
            if task.kind is not TaskKind.WRITE:
                return f"{who} finished the {task.kind.value}."
            return f"{who} finished {task.file or 'a file that is deleted now'}."
        case TaskStatus.FAILED:
            return f"{who} failed. {task.problem}"
        case TaskStatus.CANCELLED:
            return f"{who} was cancelled."
