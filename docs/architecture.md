# Architecture

What each part of the code does, how it is used, and how the parts connect. Start with the picture,
then look up a file or function in the tables. A test fails if a file or a public name is missing
here.

## The big picture

Arrows show the main "uses" connections. Solid parts exist now; dashed parts come in later steps.

```mermaid
flowchart TD
  owner([Owner]) --> webpage[web page] & cli
  subgraph adapters [adapters: the outside world]
    cli[cli: the page command]
    web[web: server and page]
    models[models: Ollama and Gemini]
    discord[messages and calls]:::later
  end
  webpage --> web
  app[app: lists the modules]
  subgraph core [core: shared building blocks]
    instant[instant: typed sentences]
    chat[chat: the conversation and its tool loop]
    router[router: picks a model]
    runner[runner: runs a tool]
    loader[modules: loads each module on its own]
    registry[registry: what one module offers]
    db[db: one file, locked per module]
  end
  subgraph features [modules: one folder each]
    focus[focus]
    projects[projects and their agents]
    thinking[thinking partner]:::later
  end
  file[(page.sqlite3)]
  ollama[(Ollama, a separate program)]
  gemini[(Gemini, on the internet)]
  models --> ollama & gemini
  cli --> app
  cli --> web
  web --> chat & runner
  chat --> instant
  chat --> runner
  chat --> router
  router --> models
  instant --> runner
  runner --> loader
  app --> loader
  loader --> focus
  loader --> projects
  loader -.-> thinking
  focus & projects --> registry
  projects -- agents ask --> router
  registry --> db
  db --> file
  classDef later stroke-dasharray: 5 5
```

Four rules keep this easy to extend:

1. **Dependencies point inwards.** `core` knows nothing about modules or adapters, and modules know
   nothing about adapters. Replacing the web page or a model therefore leaves the features untouched.
2. **A module announces itself.** It fills a registry, and adapters read that. Adapters never import
   a module.
3. **Modules never import each other.** So a broken or missing one cannot take another with it.
4. **Only `app` lists the modules.** Adding one means adding a folder and one line there.

`tests/unit/test_architecture.py` checks the import rules.

## What happens when you type a sentence

This is "focus on tea for 25 minutes", typed on the web page. No model is involved.

```mermaid
sequenceDiagram
  actor Owner
  participant web as adapters/web/server
  participant chat as core/chat
  participant instant as core/instant
  participant runner as core/runner
  participant service as focus/service
  participant repository as focus/repository
  participant db as core/db
  Owner->>web: focus on tea for 25 minutes
  web->>web: signed in? sent by our page?
  web->>chat: send(sentence)
  chat->>instant: answer(sentence)
  instant->>instant: match the patterns of every module that is on
  instant->>runner: run("focus_start", task: tea, minutes: 25)
  runner->>runner: check the input, the approval, and log
  runner->>service: start
  service->>repository: add
  repository->>db: write (one transaction, focus tables only)
  service-->>instant: the session
  instant-->>chat: "Focusing on tea for 25 minutes."
  chat-->>web: the conversation, with the answer marked "instant"
  web-->>Owner: the answer
```

A button on the page skips the chat and goes straight to `runner`.

If something expected goes wrong, any layer raises `PageError`. The page or the command shows its
message, and the log gets only the error code.

## What happens when no pattern matches

This is "kick off a quick 25 on tea". Now a model has to work out what was meant.

```mermaid
sequenceDiagram
  actor Owner
  participant web as adapters/web/server
  participant chat as core/chat
  participant model as core/router and a model
  participant runner as core/runner
  Owner->>web: kick off a quick 25 on tea
  web->>chat: send
  chat-->>web: busy
  Note over web: the page asks for news every 0.7 seconds
  loop until the model answers in words, at most 6 times
    chat->>model: the conversation and the tools that are on
    model-->>chat: use focus_start with task tea, minutes 25
    chat->>runner: run
    alt fine
      runner-->>chat: the result
    else needs approval
      runner-->>chat: exactly what it would do
      chat-->>web: wait for the owner
      Owner->>web: Approve or Cancel
    end
  end
  model-->>chat: "Started 25 minutes."
  chat-->>web: the answer, marked with the model's name
```

The model only asks. These limits are in the code, not in the instructions to the model:

- It can use only the tools of modules that are on, and `runner` checks every input.
- A tool that needs approval waits. Only the button approves it, and it runs exactly what was shown.
  Typing "yes" does not count, and neither does anything the model writes.
- The same call twice in one answer does its work once, if the tool takes a request key.
- It is stopped after 6 rounds, 8 tools or 2 invalid calls, and by the Stop button.
- The page lists every tool that ran, so a claim with no tool behind it stands out.

The conversation is kept in memory only. It is gone after a restart, and it is never logged.

## Which model answers

The instant route comes first. For everything else, `core/router.py` makes a list of models to try:

```mermaid
flowchart TD
  start[a question that no pattern matches] --> private{private?}
  private -- yes --> local[local model only]
  private -- no --> choice{the owner's switch}
  choice -- Local only --> local
  choice -- Cloud --> cloud[cloud model]
  choice -- Auto --> strong{does a module need a strong model now?}
  strong -- yes --> stronger[strong cloud model]
  strong -- no --> first[local model]
  first -- cannot answer --> cloud
  stronger -- quota used up --> cloud
  cloud -- quota used up --> local
```

"Cannot answer" means that Ollama is not reachable, took too long, failed, or twice asked for a tool
in a wrong way. Every answer shows which model gave it and why, and the log records the same without
any text. Under a local answer there is a button to ask the cloud model as well.

**Private** means that text never goes to a cloud model, not even later. A question becomes private if

- the owner ticked "Private",
- a module says that the conversation is private (`Guidance.private`),
- a tool marked `private` ran, also without a model, or
- the model that answered had seen something private before.

Then the question, the tool results and the answer are marked. Requests to a cloud model leave marked
messages out, and leave out private tools. If no local model works, the owner gets an error instead of
an answer. Two more things stay here: the owner's own `instructions.md` and the time zone. Passwords
and keys are removed from everything that a cloud model gets, as far as `core/redact.py` knows them.

A tool whose input has a field `private` is told when the conversation is private, so that a module can
keep such an entry apart.

## How modules stay independent

Every module is loaded on its own when P.A.G.E starts, and ends up in one of three states:

```mermaid
flowchart LR
  source[one line in app] --> off{switched off?}
  off -- yes --> OFF[off: its code is not even imported]
  off -- no --> load[import, register, compare its migrations]
  load -- all fine --> ON[on]
  load -- anything goes wrong --> FAILED[failed: shows the reason]
```

| If a module... | Then... |
| --- | --- |
| cannot be imported, or crashes while registering | It is `failed`. Everything else works, including backup and doctor |
| crashes while running a tool | That one call fails with a short message |
| hangs | The page stops waiting after 10 seconds. The other modules keep answering |
| has a broken migration | Its own tables stay as they were. The other modules are still migrated |
| uses a name that another module already has | The one later in the list is `failed` |
| has a broken panel | Its card says so. The rest of the page works |

This protects against mistakes, not against hostile code: all modules run in one process.

## What P.A.G.E does without being asked

```mermaid
flowchart LR
  jobs[jobs: every few seconds] --> job[a job of a module, such as due reminders]
  job --> notifier[notifier of that module]
  notifier --> outbox[(outbox: core_notices)]
  outbox --> page[web page]
  outbox -.-> discord[Discord]:::later
  classDef later stroke-dasharray: 5 5
```

A message is stored first and delivered later, so none is lost when no page is open. Each channel
keeps its own place in the list. Jobs run only while `page web` runs.

## How modules work together

Modules never import each other. They meet in the core, which copes with any of them missing:

| A module can | With | Who uses it |
| --- | --- | --- |
| offer actions | `add_tool` | The chat model, sentences and the page. A model can use tools of several modules in one answer |
| tell the chat model how to behave now | `add_guidance` | `Chat`, before every question to a model |
| add to the briefing | `add_section` | Any module that asks `context.sections()` |
| send a message by itself | `context.notifier` | `Outbox` |
| work regularly | `add_job` | `JobRunner` |
| use a language model itself | `context.model` | The module |

## The database

There is one file. Each module has its own tables in it, whose names start with the module's name,
and its own numbered migrations.

```mermaid
flowchart LR
  subgraph file [page.sqlite3]
    history[schema_migrations: what was applied, per module]
    switches[core_modules: what is switched off]
    quota[core_usage, core_limits, core_choices: cloud quota and the owner's switch]
    notices[core_notices, core_cursors: messages and who got them]
    f[focus_sessions]
    p[projects_items, projects_files, projects_tasks]
    t[thinking_...]:::later
  end
  focus[focus] --> f
  projects[projects] --> p
  thinking[thinking partner]:::later -.-> t
  core[core] --> history & switches & notices & quota
  classDef later stroke-dasharray: 5 5
```

A module's connection is locked to its own tables. SQLite itself refuses to read or change any other,
so one file is as safe as a file for each module, and one backup still holds everything at the same
moment.

| When you... | the database... |
| --- | --- |
| add a module | gets that module's tables after `page migrate`. Existing tables do not change |
| switch a module off | stays the same. Switching it on again finds everything |
| remove a module from the code | keeps its tables. `page doctor` mentions them as leftover data |
| run `page module purge <name>` | loses that module's tables, after a backup and a confirmation |

## Commands

| Command | What it does | Main function |
| --- | --- | --- |
| `page web` | Runs the web page, for this machine only | `serve` |
| `page key` | Shows the sign-in key of the web page. `--new` replaces it | `sign_in_key` |
| `page say <sentence>` | Sends one message from a terminal and prints the answer | `Chat` |
| `page module list` | Shows every module and its state | `Modules.all` |
| `page module on <name>`, `off <name>` | Switches a module, keeping its data | `Modules.switch` |
| `page module purge <name> --backup <folder>` | Deletes the data of a module that is off or removed | `Modules.purge` |
| `page migrate` | Creates the database or brings it up to date | `Modules.migrate` |
| `page projects export <project> <folder>` | Writes a project's files into a new folder | `export` |
| `page doctor` | Checks health and changes nothing | `examine` |
| `page backup <folder>` | Copies the live database into a new file | `back_up` |
| `page restore <file>` | Restores a backup, never overwriting a database | `restore` |

The [runbook](runbook.md) shows when to use them.

## Files and functions

### `app.py`: lists the modules and models

| Name | What it does | Used by |
| --- | --- | --- |
| `MODULES` | The installed modules, one line each | `cli` |
| `build_router` | Connects the models that are set up. Another cloud service is a change here and one new file | `cli` |
| `check_models` | What `page doctor` says about the models | `cli` |

### `adapters/cli.py`: the `page` command

| Name | What it does | Used by |
| --- | --- | --- |
| `main` | Entry point of the installed `page` command | The shell |
| `run` | Loads settings and modules, runs one command and returns the exit code | `main`, tests |

### `adapters/web/server.py`: the web server

It listens on this machine only. Reaching it from another device needs a private network in front.

| Name | What it does | Used by |
| --- | --- | --- |
| `serve` | Opens the port and runs until stopped | `cli` |
| `create_app` | Builds the web application from the modules, the sign-in key and the router | `serve`, tests |
| `CHANNEL` | The name of the web page in the outbox | This file |
| `HOST` | The only address it listens on, `127.0.0.1` | `serve`, `cli` |
| `TIME_LIMIT_SECONDS` | How long the page waits for one answer | This file |
| `LARGEST_BODY` | The largest request it accepts | This file |

| Address | What it does | Passes to |
| --- | --- | --- |
| `GET /`, `/page.js`, `/page.css` | The page itself. The only part that needs no sign-in, apart from signing in | |
| `POST /api/login`, `/api/logout` | Signs a browser in or out | `access.py` |
| `GET /api/state` | The modules with their states, example sentences and the models | `Modules`, `InstantRoute`, `Router` |
| `GET /api/chat` | The conversation so far, and whether an answer is on its way | `Chat.view` |
| `POST /api/chat` | Takes a message from the owner | `Chat.send` |
| `POST /api/chat/approval` | Approves or refuses the call that is waiting | `Chat.decide` |
| `POST /api/chat/stop`, `/api/chat/clear` | Ends the current answer, or forgets the conversation | `Chat` |
| `POST /api/chat/private` | Makes the conversation private, or ends that | `Chat.set_private` |
| `POST /api/chat/cloud` | Puts the last question to a cloud model too | `Chat.ask_cloud` |
| `GET /api/models`, `POST /api/models` | Which models there are and the quota used today, and the switch Auto, Local or Cloud | `Router` |
| `GET /api/notices`, `POST /api/notices` | Messages that were not read yet, and marking them as read | `Outbox` |
| `POST /api/tools/<name>` | Runs one tool. Answers 409 with the exact effect if it needs approval | `ToolRunner` |
| `POST /api/modules/<name>` | Switches a module on or off | `Modules` |
| `GET /modules/<name>/panel.js` | The panel of a module that is on | `Registry.panel` |

The files in `adapters/web/static/` are the page: `index.html` is the structure, `page.css` the look,
and `page.js` the behaviour. `page.js` loads the panel of each module and gives it four functions:
`run` (run a tool, asking for approval if needed), `say` (show a notice), `fail` (show an error) and
`time` (show a time in the configured zone).

### `adapters/models/stream.py`: reading an answer as it is written

| Name | What it does | Used by |
| --- | --- | --- |
| `Service` | Where a model service is. `lines` sends a question and yields the answer line by line, `get` fetches something small. Both turn network problems into short errors | `ollama`, `gemini` |
| `CONNECT_SECONDS`, `TIME_LIMIT_SECONDS`, `LONGEST_LINE` | How long connecting and one answer may take, and the longest line | This file |

### `adapters/models/gemini.py`: the cloud model

| Name | What it does | Used by |
| --- | --- | --- |
| `GeminiProvider` | Sends the conversation to Google's Gemini and passes the answer on as it arrives. Says whether a refusal is about the quota of the day or of the minute | `build_router` |
| `save_key`, `read_key` | Keep the key in a file that only this user can read, and refuse one that others can read | `cli`, `app` |
| `KEY_NAME` | The name of that file, `gemini-key` in the data folder | This file |
| `SILENCE_SECONDS` | How long Gemini may say nothing | This file |

### `adapters/models/ollama.py`: the local model

| Name | What it does | Used by |
| --- | --- | --- |
| `OllamaProvider` | Sends the conversation to Ollama and passes the answer on as it arrives. Refuses models that Ollama would run in its own cloud | `build_router` |
| `SILENCE_SECONDS` | How long the model may say nothing | This file |
| `CONTEXT_TOKENS` | How much text the model can take in at once | This file |

### `adapters/web/access.py`: who may use the page

| Name | What it does | Used by |
| --- | --- | --- |
| `sign_in_key` | Reads the key from the data folder, creating it on first use | `cli`, `serve` |
| `replace_key` | Makes a new key, which signs every device out after a restart | `cli` |
| `is_key` | Compares a typed key with the real one | `create_app` |
| `cookie_value` | What a signed-in browser holds instead of the key | `create_app` |
| `is_signed_in` | Whether a request has that cookie | `create_app` |
| `is_from_the_page` | Whether a change came from our page and not from another website | `create_app` |
| `COOKIE`, `KEY_NAME` | The names of the cookie and of the key file | `create_app`, this file |

### `core/modules.py`: loads the modules

| Name | What it does | Used by |
| --- | --- | --- |
| `Modules` | Loads every module on its own and gives access to those that work. `all` lists them, `tool` and `command` find something by name, `migrate`, `switch` and `purge` change things, `leftovers` finds data of removed modules, `refresh` notices changes by another process, and `guidance` and `sections` collect what modules add to the chat and the briefing | Everything outside modules |
| `ModuleSource` | A module's name and how to import it | `app`, tests |
| `installed` | The source of a module in `src/page/modules/` | `app` |
| `Module` | One module with its state, its registry and the reason if it failed | `cli`, `web`, `doctor` |
| `State` | `ON`, `OFF` or `FAILED` | `Module` |
| `MigrationResult` | What `Modules.migrate` did for one module | `cli` |
| `core_migrations` | The migrations of the core's own tables, in `core/schema/` | `Modules`, `doctor` |
| `BUILT_IN_COMMANDS` | Command names that modules cannot use | This file, tests |

### `core/registry.py`: what one module offers

| Name | What it does | Used by |
| --- | --- | --- |
| `Registry` | Collects what one module adds: `add_migrations`, `add_tool`, `add_phrase`, `add_command`, `add_job`, `add_guidance`, `add_section` and `set_panel` | Modules, `Modules` |
| `Context` | What a module builds its service from: settings, clock, a database locked to its tables, its notifier, all briefing sections, and a model if there is one | Modules |
| `Guidance` | Instructions for the chat model, and whether the conversation needs a strong model or must stay private | Modules, `chat` |
| `Section` | One module's part of the briefing | Modules |
| `Tool` | An action: input model, handler, access level, what it would do if it needs approval, and whether it is private | Modules, `runner` |
| `Access` | `READ`, `ADD` or `NEEDS_APPROVAL`: whether the owner must approve a call | `Tool`, `runner` |
| `Command` | A subcommand of `page` | Modules, `cli` |
| `Job` | Regular work, and how often to look for it | Modules, `jobs` |
| `Register` | The type of a module's `register` function | `core/modules.py` |

### `core/jobs.py`: regular work

| Name | What it does | Used by |
| --- | --- | --- |
| `JobRunner` | Starts every job that is due, each in its own thread, and never twice at once | `serve` |
| `TICK_SECONDS` | How often it looks | This file |
| `Launch`, `in_thread` | How a job is started. Tests run it at once instead | `JobRunner` |

### `core/outbox.py`: messages that P.A.G.E sends by itself

| Name | What it does | Used by |
| --- | --- | --- |
| `Outbox` | `add` stores a message once per key, `undelivered` lists what a channel has not delivered, and `mark_delivered` remembers its place | `web`, later Discord |
| `Notice` | One such message | `Outbox`, channels |
| `ModuleNotifier` | The `Notifier` that a module gets, which sends in its name | `core/modules.py` |
| `FIRST_LOOK`, `LONGEST_NOTICE` | How far back a new channel looks, and the longest message | This file |

### `core/runner.py`: runs a tool

| Name | What it does | Used by |
| --- | --- | --- |
| `ToolRunner` | `run` finds a tool, checks the input and the approval, logs, and turns a crash into a short error. Every caller goes through it | `web`, `chat`, `instant` |
| `ApprovalRequiredError` | Says that the owner must approve a call, and exactly what it would do | `ToolRunner`, `chat`, `web` |

### `core/chat.py`: the conversation

| Name | What it does | Used by |
| --- | --- | --- |
| `Chat` | `send` takes a message and tries the instant route, then the models that the router lists. `view` shows where things stand, `decide` answers an approval, `set_private` keeps what follows local, `ask_cloud` puts the last question to a cloud model too, `stop` and `clear` do what they say | `web`, `cli` |
| `ChatView`, `Line`, `Who` | What the page shows: lines by the owner, the assistant, a tool or a problem | `web`, `cli` |
| `Approval` | A call that waits for the owner, with its exact effect | `ChatView` |
| `Start`, `in_background` | How the slow work is run: in a thread, or at once for `page say` and tests | `Chat` |
| `INSTRUCTIONS_NAME` | `instructions.md` in the data folder: the owner's own instructions, added to the built-in ones | `Chat` |
| `MAX_MESSAGE`, `MAX_HISTORY`, `MAX_CLOUD_HISTORY` | The longest message, and how much of the conversation a local and a cloud model see | `Chat`, `web` |
| `MAX_ROUNDS`, `MAX_CALLS`, `MAX_INVALID_CALLS` | When a model that gets nowhere is stopped | `Chat` |

### `core/router.py`: which model answers

| Name | What it does | Used by |
| --- | --- | --- |
| `Router` | `routes` lists the models to try, best first. `ask` asks one, counts the request and removes secrets. `mode` and `set_mode` are the owner's switch, `usage` is the quota used today, and `background` is a model for modules' own work, which gets at most half of the quota | `chat`, `web`, `cli`; modules through `Context.model` |
| `Route` | One model to try, and why | `Router`, `chat` |
| `Mode` | `AUTO`, `LOCAL` or `CLOUD` | `Router`, `web` |
| `Reason`, `EXPLAINED` | Why a model was picked, for the log and in words | `Router`, `chat` |
| `Usage` | One cloud model's use today, and its limit once the service has said it | `Router`, `web` |
| `QUOTA_ZONE`, `ASSUMED_DAILY_LIMIT` | When a new day of quota starts, and the limit assumed for background work until it is known | This file |

### `core/redact.py`: removes secrets

| Name | What it does | Used by |
| --- | --- | --- |
| `redact` | Replaces what looks like a password or key | `Router` |
| `redact_values` | The same inside the arguments of a tool call | `Router` |
| `REMOVED` | What stands there instead | This file |

### `core/provider.py`: what a model must be able to do

| Name | What it does | Used by |
| --- | --- | --- |
| `ModelProvider` | The interface of every model: a `label`, and `ask`, which returns the next message | `Router`; implemented in `adapters/models/` |
| `Message`, `Role` | One message of the conversation, and who wrote it | `chat`, models |
| `ToolCall` | A model's wish to run a tool | `chat`, models |
| `ToolSpec` | A tool as described to a model | `chat`, models |
| `QuotaError` | Says that a service takes no more requests, and for how long | `gemini`, `Router` |
| `Stop` | Ends an answer early, even while the model is silent | `chat`, models |

### `core/instant.py`: answers without a model

| Name | What it does | Used by |
| --- | --- | --- |
| `InstantRoute` | `answer` runs the tool whose pattern matches the whole sentence. If none does, or two tools do, it runs nothing. `examples` lists sentences that work now | `chat`, `web` |
| `Reply` | The answer, and which tool ran | `chat` |
| `MAX_SENTENCE` | The longest sentence it reads | `chat` |

### `core/phrases.py`: sentence patterns

Patterns are matched by the `hassil` library, which Home Assistant uses for voice commands. They are
rules, so there is nothing to train.

| Name | What it does | Used by |
| --- | --- | --- |
| `Phrase` | A few patterns for one tool, how to word the answer, and an example | Modules |
| `Number`, `Text` | What a slot such as `{minutes}` or `{task}` accepts | Modules |
| `compile_phrase` | Checks the patterns and the example at startup | `Registry` |
| `CompiledPhrase` | A phrase that is ready to match | `Registry`, `instant` |
| `match_phrase` | Returns the tool arguments in a sentence, or nothing | `instant` |

### `core/config.py`: settings

| Name | What it does | Used by |
| --- | --- | --- |
| `load_settings` | Reads and checks the `PAGE_*` environment variables | `cli` |
| `Settings` | The checked values, plus the database path, time zone and allowed host names | `cli`, `web`, modules |
| `PREFIX`, `DATABASE_NAME` | `PAGE_` and `page.sqlite3` | This file |

### `core/db.py`: the database connection

| Name | What it does | Used by |
| --- | --- | --- |
| `Database` | `create()` makes a private file, `read()` gives a read-only connection, and `write()` runs one all-or-nothing transaction. `for_module()` gives the same file locked to one module's tables | Repositories, `core/modules.py`, `migrations`, `backup`, `doctor` |
| `owns` | Whether a table belongs to a module, judged by its name | `migrations`, `core/modules.py` |
| `restricted` | Locks an open connection to one module for a while | `migrations`, `core/modules.py` |
| `BUSY_TIMEOUT_SECONDS` | How long a writer waits for another one | This file |

### `core/migrations.py`: changes to the database structure

| Name | What it does | Used by |
| --- | --- | --- |
| `Migration` | One numbered SQL file of one module, with its checksum | The functions below |
| `load_migrations` | Reads a module's SQL files and checks their numbering | `Registry` |
| `pending_migrations` | Lists what is not applied yet, and refuses edited or newer history | `migrate`, `core/modules.py`, `doctor` |
| `migrate` | Applies what one module has pending, in one transaction and locked to its tables | `core/modules.py` |

### `core/backup.py`: copies of the database

| Name | What it does | Used by |
| --- | --- | --- |
| `back_up` | Writes a verified copy, even while the database is in use | `cli` |
| `restore` | Verifies a backup and puts it in place of a missing database | `cli` |

### `core/doctor.py`: health checks

| Name | What it does | Used by |
| --- | --- | --- |
| `examine` | Runs every check: SQLite, file privacy, database content, migrations, every module, and leftover data | `cli` |
| `Check` | The result of one check | `cli` |

### `core/clock.py`: time

| Name | What it does | Used by |
| --- | --- | --- |
| `SystemClock` | The real clock. Tests use a fake one | `cli` |
| `to_storage`, `from_storage` | Convert between a time and the UTC text in the database | Repositories, `migrations` |
| `to_local`, `from_local` | Convert between UTC and the owner's wall-clock time | Services |

### `core/logging.py`: logs without private text

| Name | What it does | Used by |
| --- | --- | --- |
| `configure_logging` | Sends every log line through the safe formatter | `cli` |
| `logged_action` | Wraps an action and logs its duration, status and error code | `cli`, `runner`, `web` |
| `log_failure` | Logs one failure that is not part of a running action | `core/modules.py`, `instant`, `web` |
| `SafeFormatter` | Drops everything except the allowed fields | `configure_logging` |
| `LOGGER_NAME` | The name of P.A.G.E's logger | This file |

### `core/ports.py` and `core/errors.py`: shared agreements

| Name | What it does | Used by |
| --- | --- | --- |
| `Clock` | The interface of anything that tells the time | Services, `migrations`, `backup` |
| `Notifier` | The interface of anything that sends the owner a message | Modules; the real one is `ModuleNotifier` |
| `PageError` | An expected failure: a code for the log and a message for people | Everything |

## Inside a module

```mermaid
flowchart LR
  register --> tools & service & repository & panel[panel.js]
  tools --> service
  service --> models
  service -. interface .-> repository
  repository --> db[core/db, own tables only]
  panel -. through the web server .-> tools
```

| File | Job |
| --- | --- |
| `__init__` | `register(registry)`: one function that puts the parts below together |
| `models` | The shapes of inputs and results |
| `service` | All the logic. Knows only interfaces, so it does not depend on a database |
| `repository` | The only code that reads or writes the module's tables |
| `tools` | The actions, and the sentences that run them |
| `cli` | Optional: extra commands for a terminal |
| `panel.js` | Optional: the module's card on the web page |
| `migrations/` | The module's tables, as numbered SQL files |
| `tests/` | The module's tests |

The name of a module has only lowercase letters and digits. Every module gets its own section below.

## Module: focus

A timer for one task at a time, and a list of what was worked on today.

```mermaid
stateDiagram-v2
  [*] --> running: start
  running --> paused: pause
  paused --> running: resume
  running --> finished: finish, or time is up
  paused --> finished: finish
```

Nothing counts down in the background. A session stores when it was last resumed, and the rest is
worked out when somebody looks. So a timer survives restarts and still ends at the right moment.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `focus_start` | Starts a session of 1 to 180 minutes, 50 if not given | "focus on the report for 25 minutes" | add |
| `focus_pause` | Pauses it | "pause the timer" | add |
| `focus_resume` | Continues it | "resume the timer" | add |
| `focus_finish` | Ends it now | "finish the timer" | add |
| `focus_status` | Shows the open session | "how much time is left" | read |
| `focus_today` | Lists the sessions that started today, with the total | "how much did I focus today" | read |
| `focus_delete` | Deletes one session | None, on purpose | needs approval |

- **Table:** `focus_sessions`. The database itself allows only one session that is not finished.
- **Other modules it uses:** none.

### `modules/focus/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `StartFocus`, `ChosenSession`, `DeleteFocus`, `NoInput` | The inputs of the tools | `tools`, `service` |
| `SessionView` | A session as it stands right now, with the time left | `service`, `panel.js` |
| `FocusStatus`, `FocusToday`, `Deleted` | The other results | `service`, `panel.js` |
| `Session` | A session as stored | `service`, `repository` |
| `Status` | `RUNNING`, `PAUSED` or `FINISHED` | All of the above |
| `DEFAULT_MINUTES`, `LONGEST_MINUTES` | 50 and 180 | `StartFocus` |

### `modules/focus/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `FocusService` | One method per tool: `start`, `pause`, `resume`, `finish`, `status`, `today` and `delete`, plus `describe_delete` for the approval question. Repeating a call is safe | `tools` |
| `Sessions` | The interface of where sessions are kept | `FocusService` |

### `modules/focus/repository.py`: the table

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteSessions` | Reads and writes `focus_sessions`. A change is saved only if the session is still as it was read | `register` |

### `modules/focus/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: projects

A project is a place for one idea: a goal, text files, and agents that work on it. You can say "this
idea looks good, create a business plan for it": the chat model starts a project and hands the work to
an agent, and you get a message when the draft is ready.

```mermaid
sequenceDiagram
  actor Owner
  participant chat as core/chat
  participant service as projects/service
  participant db as projects tables
  participant worker as projects/worker
  participant agent as projects/agents
  participant model as context.model
  Owner->>chat: this idea looks good, create a business plan for it
  chat->>service: projects_create, then projects_delegate
  service->>db: a waiting task
  chat-->>Owner: an agent is on it
  Note over worker: core/jobs calls it every 5 seconds
  worker->>db: take the oldest waiting task
  worker->>agent: the task, the goal and this project's files
  loop at most 8 rounds
    agent->>model: what to do, and one tool: read_file
    model-->>agent: read a file, or the finished document
  end
  agent-->>worker: the document
  worker->>db: save it as a draft
  worker->>Owner: message: the draft is ready
```

**What an agent can do.** It reads the files of its own project, and it writes one document. Its
answer *is* the document, so there is no tool with which it could change, send, publish or buy
anything. It never sees the chat, other projects or P.A.G.E's other tools. These limits are in the
code:

| Limit | Value |
| --- | --- |
| Agents working at the same time | 1. The database itself refuses a second |
| Tasks that are open at once | 10 |
| Rounds with the model | 8. In the last one it gets no tool, so it has to write |
| Files it may read | 10 times, 16,000 characters in total |
| Time | 30 minutes |

An agent has no internet access. It is told to mark numbers from memory as estimates, but a model can
get that wrong, so check them.

**Which model it uses.** Whatever `context.model` is. If that is a cloud model, the task and the files
that the agent reads go to that cloud. When the free quota is used up, the task waits for 15 minutes
and is tried again.

**Nothing private goes in.** A project can be read by an agent or a chat that uses a cloud model. So a
tool that would save text or start an agent refuses when the conversation is private. The owner can
still do it on purpose, with Private switched off or on the Projects card.

```mermaid
stateDiagram-v2
  [*] --> waiting: delegate
  waiting --> working: the worker takes it
  working --> done: draft saved
  working --> failed: error, or time is up
  working --> waiting: no quota, or P.A.G.E was restarted
  waiting --> cancelled: cancel or archive
  working --> cancelled: cancel or archive
```

While it works, the worker signs in to the database every 2 seconds. If the sign-ins stop for a
minute, P.A.G.E died, and the task is started once more. If the task was taken away in the meantime,
the agent is stopped. Switching the module off does not stop an agent that is already working, so
cancel its task first.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `projects_create` | Starts a project with a name and a goal | None: a model does it | add |
| `projects_list` | Lists the projects | "show my projects" | read |
| `projects_show` | Shows the goal, the files and the latest tasks of one | "show project tea shop" | read |
| `projects_edit` | Changes the name or the goal | None | needs approval |
| `projects_archive` | Puts a project aside and cancels its tasks, or brings it back | None | add |
| `projects_delete` | Deletes a project with everything in it | None | needs approval |
| `projects_save_file` | Saves a new text file, never over an existing one | None | add |
| `projects_read_file` | Reads a file | None | read |
| `projects_replace_file` | Replaces the text of a file | None | needs approval |
| `projects_rename_file` | Renames a file. A `/` in the name puts it in a folder | None | add |
| `projects_keep_file` | Accepts a draft as a normal file | None | add |
| `projects_delete_file` | Deletes a file | None | needs approval |
| `projects_delegate` | Hands a task to an agent | None | add |
| `projects_agents` | Shows the latest tasks of all projects | "what are my agents doing" | read |
| `projects_cancel` | Stops a task | None | add |

- **Tables:** `projects_items`, `projects_files` and `projects_tasks`. Deleting a project deletes its
  files and tasks.
- **Other modules it uses:** none. An idea from another module arrives as text from the chat model.
- **What it uses from the core:** `context.model` for the agents, `context.notifier` for the messages,
  the job `projects_work`, and a "Projects" section in the briefing that lists unread drafts.

### `modules/projects/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `CreateProject`, `ChosenProject`, `EditProject`, `ArchiveProject`, `NoInput` | Inputs of the project tools | `tools`, `service` |
| `SaveFile`, `ChosenFile`, `ReadFile`, `ReplaceFile`, `RenameFile` | Inputs of the file tools. They also check that a file name is safe | `tools`, `service` |
| `Delegate`, `ChosenTask` | Inputs of the agent tools | `tools`, `service` |
| `AgentName` | `ANALYST`, `PLANNER`, `WRITER` or `REVIEWER` | `Delegate`, `agents` |
| `TaskStatus` | `WAITING`, `WORKING`, `DONE`, `FAILED` or `CANCELLED` | All files of the module |
| `Project`, `ProjectFile`, `Task` | A project, file or task as stored | `repository`, `service`, `worker` |
| `ProjectSummary`, `ProjectList`, `ProjectDetails` | Results about projects | `service`, `panel.js` |
| `FileInfo`, `FileText` | A file without and with its text | `service`, `panel.js` |
| `TaskView`, `TaskList`, `Deleted` | The other results | `service`, `panel.js` |
| `LONGEST_FILE`, `LONGEST_FILE_NAME`, `LONGEST_INSTRUCTIONS` | Limits on what can be saved or asked | This file |

### `modules/projects/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `ProjectService` | One method per tool, `describe_...` for the approval questions, `briefing` for the briefing and `all_files` for the export. Finds a project by part of its name, except for what needs approval | `tools`, `cli`, `register` |
| `Store` | The interface of where projects are kept | `ProjectService` |
| `MOST_OPEN_TASKS` | 10 | `ProjectService` |

### `modules/projects/agents.py`: what an agent is

| Name | What it does | Used by |
| --- | --- | --- |
| `run_agent` | Does one task: asks the model, lets it read files, and returns the document | `worker` |
| `MAX_ROUNDS`, `MAX_READS`, `MAX_MATERIAL` | The limits in the table above | `run_agent` |

To add an agent, add its name to `AgentName` and its description to `_ROLES` here, mention it in
`Delegate`, and add it to the list in `panel.js`.

### `modules/projects/worker.py`: does the waiting tasks

| Name | What it does | Used by |
| --- | --- | --- |
| `AgentWorker` | `work` takes one task, runs the agent, saves the draft and sends the message. Returns at once if nothing is waiting | The job `projects_work` |
| `Tasks` | The interface of what it needs from the database | `AgentWorker` |
| `TIME_LIMIT_SECONDS`, `MAX_ATTEMPTS` | 30 minutes, and 2 starts | `AgentWorker` |

### `modules/projects/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteProjects` | Reads and writes all three tables, for the service and for the worker. A worker can finish only a task that is still its own | `register` |

### `modules/projects/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

### `modules/projects/cli.py`: the export command

| Name | What it does | Used by |
| --- | --- | --- |
| `add_command` | Adds `page projects` to the registry | `register` |
| `export` | Writes every file of a project into a new or empty folder | `add_command` |
