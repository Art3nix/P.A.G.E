# Architecture

What each part of the code does, how it is used, and how the parts connect. Start with the picture,
then look up a file or function in the tables. A test fails if a file or a public name is missing
here.

## The big picture

Arrows show the main "uses" connections. Solid parts exist now; dashed parts come in later phases.

```mermaid
flowchart TD
  owner([Owner]) --> cli
  subgraph adapters [adapters: the outside world]
    cli[cli]
    mcp[MCP server]:::later
    discord[Discord notifier]:::later
  end
  scheduler[scheduler]:::later
  app[app: lists the modules]
  modules[modules: inbox and others]:::later
  subgraph core [core: shared building blocks]
    registry[registry]
    tools[migrations, backup, doctor]
    basics[config, clock, logging, errors, ports]
    db[db]
  end
  file[(page.sqlite3)]
  cli --> app
  mcp --> app
  scheduler --> app
  scheduler --> discord
  app --> modules
  modules --> registry
  cli --> tools
  registry --> tools
  registry --> basics
  tools --> db
  registry --> db
  db --> file
  classDef later stroke-dasharray: 5 5
```

Three rules keep this easy to extend:

1. **Dependencies point inwards.** `core` knows nothing about modules or adapters, and modules know
   nothing about adapters. Replacing Discord or the model therefore leaves the features untouched.
2. **A module announces itself.** It calls the registry, and adapters read the registry. Adapters
   never import a module.
3. **Only `app` knows every module.** Adding one means adding a folder and one line there.

`tests/unit/test_architecture.py` checks the import rules.

## What happens when a command runs

This is `page greet Ada`, from the sample module in `tests/sample/`. A real module works the same way.

```mermaid
sequenceDiagram
  actor Owner
  participant cli as adapters/cli
  participant app
  participant module as module: register
  participant service
  participant repository
  participant db as core/db
  Owner->>cli: page greet Ada
  cli->>cli: load_settings, configure_logging
  cli->>app: build_registry
  app->>module: register(registry)
  module-->>app: tools, commands, jobs, migrations
  cli->>service: run the command
  service->>repository: save
  repository->>db: write (one transaction)
  service-->>cli: result
  cli-->>Owner: Hello, Ada
```

If something expected goes wrong, any layer raises `PageError`. The CLI prints its message and exits
with 1. The log gets only the error code.

## Commands

| Command | What it does | Main function |
| --- | --- | --- |
| `page migrate` | Creates the database or brings it up to date | `migrate` |
| `page doctor` | Checks health and changes nothing | `examine` |
| `page backup <folder>` | Copies the live database into a new file | `back_up` |
| `page restore <file>` | Restores a backup, never overwriting a database | `restore` |

The [runbook](runbook.md) shows when to use them.

## Files and functions

### `app.py`: puts the parts together

| Name | What it does | Used by |
| --- | --- | --- |
| `MODULES` | The list of installed modules, one line each. Empty until Phase 1 | `build_registry`, `cli` |
| `build_registry` | Creates the shared context, then lets every module register | `cli` |

### `adapters/cli.py`: the `page` command

| Name | What it does | Used by |
| --- | --- | --- |
| `main` | Entry point of the installed `page` command | The shell |
| `run` | Loads settings, builds the registry, runs one command and returns the exit code | `main`, tests |

### `core/registry.py`: what modules offer

| Name | What it does | Used by |
| --- | --- | --- |
| `Registry` | Collects everything modules add, and refuses duplicate names | Modules, adapters |
| `Context` | Settings, clock and database, which modules build their services from | Modules |
| `Tool` | An action the model can call: input model, handler and access level | Modules, later the MCP server |
| `Access` | `READ`, `ADD` or `NEEDS_APPROVAL`: whether the owner must approve a tool call | `Tool` |
| `Command` | A subcommand of `page` | Modules, `cli` |
| `Job` | Work for the scheduler. Timing is added in Phase 5 | Modules, later the scheduler |
| `Register` | The type of a module's `register` function | `app`, `cli` |

### `core/config.py`: settings

| Name | What it does | Used by |
| --- | --- | --- |
| `load_settings` | Reads and checks the `PAGE_*` environment variables | `cli` |
| `Settings` | The checked values, plus the database path and time zone | `app`, modules |
| `PREFIX`, `DATABASE_NAME` | `PAGE_` and `page.sqlite3` | This file |

### `core/db.py`: the database connection

| Name | What it does | Used by |
| --- | --- | --- |
| `Database` | `create()` makes a private file, `read()` gives a read-only connection, and `write()` runs one all-or-nothing transaction | Repositories, `migrations`, `backup`, `doctor` |
| `BUSY_TIMEOUT_SECONDS` | How long a writer waits for another one | This file |

### `core/migrations.py`: changes to the database structure

| Name | What it does | Used by |
| --- | --- | --- |
| `Migration` | One numbered SQL file of one module, with its checksum | The functions below |
| `load_migrations` | Reads a module's SQL files and checks their numbering | `Registry` |
| `pending_migrations` | Lists what is not applied yet, and refuses edited or newer history | `migrate`, `doctor` |
| `migrate` | Applies everything pending in one transaction | `cli` |

### `core/backup.py`: copies of the database

| Name | What it does | Used by |
| --- | --- | --- |
| `back_up` | Writes a verified copy, even while the database is in use | `cli` |
| `restore` | Verifies a backup and puts it in place of a missing database | `cli` |

### `core/doctor.py`: health checks

| Name | What it does | Used by |
| --- | --- | --- |
| `examine` | Runs every check: SQLite, file privacy, database content and migrations | `cli` |
| `Check` | The result of one check | `cli` |

### `core/clock.py`: time

| Name | What it does | Used by |
| --- | --- | --- |
| `SystemClock` | The real clock. Tests use a fake one | `cli` |
| `to_storage`, `from_storage` | Convert between a time and the UTC text in the database | Repositories, `migrations` |
| `to_local`, `from_local` | Convert between UTC and the owner's wall-clock time | Nothing yet; first needed to show times |

### `core/logging.py`: logs without private text

| Name | What it does | Used by |
| --- | --- | --- |
| `configure_logging` | Sends every log line through the safe formatter | `cli` |
| `logged_action` | Wraps an action and logs its duration, status and error code | `cli` |
| `SafeFormatter` | Drops everything except the allowed fields | `configure_logging` |
| `LOGGER_NAME` | The name of P.A.G.E's logger | This file |

### `core/ports.py` and `core/errors.py`: shared agreements

| Name | What it does | Used by |
| --- | --- | --- |
| `Clock` | The interface of anything that tells the time | Services, `migrations`, `backup` |
| `Notifier` | The interface of anything that sends the owner a message | Services; the Discord version comes later |
| `PageError` | An expected failure: a code for the log and a message for people | Everything |

## Inside a module

There are no real modules yet; the inbox comes first, in Phase 1. Each one looks like this:

```mermaid
flowchart LR
  register --> tools & cli & service
  tools --> service
  cli --> service
  service --> models
  service -. interface .-> repository
  repository --> db[core/db]
```

| File | Job |
| --- | --- |
| `models` | The shapes of inputs and results |
| `service` | All the logic. Knows only interfaces, so it can be tested without a database |
| `repository` | The only code that reads or writes the module's tables |
| `tools` | Lets the model call the service |
| `cli` | Lets the owner call the service from a terminal |
| `migrations/` | The module's tables, as numbered SQL files |
| `tests/` | The module's tests |
| `register` | One function that adds all of this to the registry |

Every module gets its own section on this page: what it is for, its tools and commands, its tables,
and which other modules it uses.
