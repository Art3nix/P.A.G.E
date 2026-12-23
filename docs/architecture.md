# Architecture

What each part of the code does, how it is used, and how the parts connect. Start with the picture,
then look up a file or function in the tables. A test fails if a file or a public name is missing
here.

## The big picture

Arrows show the main "uses" connections. Solid parts exist now; dashed parts come in later steps.

```mermaid
flowchart TD
  owner([Owner]) --> webpage[web page] & cli & discordapp[Discord app]
  subgraph adapters [adapters: the outside world]
    cli[cli: the page command]
    web[web: server and page]
    models[models: Ollama and Gemini]
    discord[discord: messages and calls]
    speech[speech: hears and speaks]
  end
  webpage --> web
  discordapp --> discord
  discord --> chat & speech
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
    briefing[briefing] & reminders[reminders] & ideas[ideas]
    brainstorm[brainstorm] & advisor[advisor] & focus[focus]
    calls[discord: join or leave a call]
  end
  file[(page.sqlite3)]
  ollama[(Ollama, a separate program)]
  gemini[(Gemini, on the internet)]
  models --> ollama & gemini
  cli --> app
  cli --> web & discord
  web --> chat & runner
  chat --> instant
  chat --> runner
  chat --> router
  router --> models
  instant --> runner
  runner --> loader
  app --> loader
  loader --> features
  features --> registry
  calls -. asks .-> discord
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

## How Discord works

`page discord` is a program of its own, next to `page web`. It connects outwards to Discord, so no port
is open, and if it stops, the web page goes on. Both use the same database and modules, but each has
its own conversation.

```mermaid
flowchart TD
  text[a message or mention] --> owner{from the owner?}
  sound[sound in a voice call] --> voice{from the owner?}
  owner -- no --> nothing[ignored]
  voice -- no --> nothing
  owner -- yes --> queue[one queue]
  voice -- yes --> ear[voice: decrypt, and find sentences]
  ear --> speech[speech: turn into text]
  speech --> meant{meant for P.A.G.E?}
  meant -- no --> nothing
  meant -- yes --> queue
  queue --> conversation[conversation: the same chat as on the web page]
  conversation --> written[written answer, or Approve and Cancel buttons]
  conversation --> alone{alone in the call?}
  alone -- yes --> spoken[spoken answer as well]
  outbox[(outbox)] --> written
```

- **Who is heard.** Only the owner, known by Discord user ID. The sound of others is dropped before it is
  decrypted.
- **What counts.** Every direct message, every mention on the owner's server, and in a call every
  sentence. With other people in the call, only sentences that start with "Page" or "Hey Page" count.
- **Where answers go.** Written answers go where the question came from, so an answer to a mention can be
  read by others in that channel. Answers from a call go to the direct messages. They are spoken only if
  nobody else is in the call.
- **Approvals.** Only the owner's press of a button counts. Saying or typing "yes" does not.
- **"Private on"** and "private off", written or spoken, do what the "Private" box does on the web page:
  cloud models are not asked. It is off again after a restart.
- **"Stop"** ends the current answer at once. Starting to speak also silences P.A.G.E.
- **Speech stays on this machine.** Discord itself can read every written message and answer, also
  those that never go to a cloud model.
- **Messages written while the bot is not running are not answered later.** Reminders and other notices
  wait in the outbox.

## What P.A.G.E does without being asked

```mermaid
flowchart LR
  jobs[jobs: every few seconds] --> job[a job of a module, such as due reminders]
  job --> notifier[notifier of that module]
  notifier --> outbox[(outbox: core_notices)]
  outbox --> page[web page]
  outbox --> discord[Discord]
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
    t[thinking_...]:::later
  end
  focus[focus] --> f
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
| `page discord` | Answers on Discord until stopped. `--set-token` stores the bot token, `--download-speech` fetches the speech models | `serve` |
| `page say <sentence>` | Sends one message from a terminal and prints the answer | `Chat` |
| `page module list` | Shows every module and its state | `Modules.all` |
| `page module on <name>`, `off <name>` | Switches a module, keeping its data | `Modules.switch` |
| `page module purge <name> --backup <folder>` | Deletes the data of a module that is off or removed | `Modules.purge` |
| `page migrate` | Creates the database or brings it up to date | `Modules.migrate` |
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
| `with_call` | The same modules, but with a discord module that can really join a call | `cli` |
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

### `adapters/discord/bot.py`: the bot

| Name | What it does | Used by |
| --- | --- | --- |
| `serve` | Stays connected until stopped. While the discord module is off, it waits without a connection | `cli` |
| `Bot` | One connection: takes messages, button presses and sentences from a call, queues them, and sends answers and notices | `serve` |
| `CallLink` | Lets the discord module use the bot's call from another thread. Implements `VoiceCall` | `cli`, `with_call` |
| `is_on` | Whether the discord module is on | `serve`, `Bot` |
| `CHANNEL` | `discord`: the name of the module, and of this channel in the outbox | This file |
| `LOOK_SECONDS`, `ANSWER_SECONDS`, `CALL_SECONDS` | How often it looks for notices, and how long it waits for an answer and for a call | This file |

### `adapters/discord/conversation.py`: one question, one answer

| Name | What it does | Used by |
| --- | --- | --- |
| `Conversation` | `ask`, `decide` and `stop`, on top of `Chat`. Waits for the answer and returns only new lines. Also understands "private on" and "private off" | `Bot` |
| `Answer` | The new lines, which model answered, and a call that waits for approval | `Bot` |
| `run_now` | Makes `Chat` work in the thread that calls it | `serve`, tests |

### `adapters/discord/voice.py`: hearing the owner

| Name | What it does | Used by |
| --- | --- | --- |
| `OwnerEar` | Picks the owner's packets, decrypts them and cuts them into sentences. `event` learns which packets are the owner's, `packet` takes one, `tick` notices a pause | `Bot`, `ListeningClient` |
| `ListeningClient` | discord.py's voice connection, which also passes on what it receives | `Bot` |
| `CallSound` | Turns P.A.G.E's voice into the format of a call | `Bot` |
| `Keys`, `EndToEnd` | The two keys that open a packet right now | `OwnerEar`, `ListeningClient` |
| `PAUSE_SECONDS`, `SHORTEST_SECONDS`, `LONGEST_SECONDS` | When a sentence ends, and which are too short or too long | `OwnerEar` |
| `ENCRYPTION` | The one transport encryption it understands, which Discord requires every server to offer | `ListeningClient` |

### `adapters/discord/text.py`: fitting text

| Name | What it does | Used by |
| --- | --- | --- |
| `split_message` | Cuts long text into several messages | `Bot` |
| `literally` | Switches off formatting, so nothing in an approval can be hidden | `Bot` |
| `addressed` | Decides whether a sentence was meant for P.A.G.E, and removes its name | `Bot` |
| `for_speech` | Leaves out what sounds bad, and shortens long answers | `Bot` |
| `LONGEST_MESSAGE`, `LONGEST_SPOKEN` | The limits, in characters | This file |

### `adapters/discord/access.py`: the bot token

| Name | What it does | Used by |
| --- | --- | --- |
| `save_token`, `read_token` | Store and read the token in the data folder, readable only by this user | `cli` |
| `TOKEN_NAME` | The name of that file, `discord-token` | This file |

### `adapters/speech/local.py`: hearing and speaking

| Name | What it does | Used by |
| --- | --- | --- |
| `LocalSpeech` | Runs both speech models on this machine: `transcribe` and `speak`. Implements `Speech` | `cli`, `Bot` |

### `adapters/speech/models.py`: the speech models

| Name | What it does | Used by |
| --- | --- | --- |
| `LISTENER`, `SPEAKER` | The two models: Moonshine for hearing English, and a Piper voice | `LocalSpeech`, `download_models` |
| `SpeechModel` | Where a model comes from, and the checksum of the tested file | This file |
| `download_models` | Fetches what is missing, and refuses a file that is not the tested one | `cli` |
| `model_folder` | Where a model is, or the reason why it cannot be used | `LocalSpeech` |
| `FOLDER` | `speech`: the folder for models in the data folder | This file |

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
| `Outbox` | `add` stores a message once per key, `undelivered` lists what a channel has not delivered, and `mark_delivered` remembers its place | `web`, `Bot` |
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
| `Phrase` | A few patterns for one tool, how to word the answer, and an example. `opening` is a fixed start such as "idea:" | Modules |
| `Number`, `Text` | What a slot such as `{minutes}` or `{task}` accepts. `Text(form=...)` accepts only text of a certain form, such as a time | Modules |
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
| `Speech`, `Audio` | The interface of anything that hears and speaks, and the sound it works with | `Bot`; implemented by `LocalSpeech` |
| `VoiceCall` | The interface of a call that P.A.G.E can join and leave | The discord module; implemented by `CallLink` |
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

## Module: briefing

Answers "what should I do today" by putting together what every module adds. It needs no model, so it
always works and invents nothing. A local model can use it too, and then suggest where to start.

```mermaid
flowchart LR
  reminders[reminders] -- To do today --> sections[context.sections]
  ideas[ideas] -- An idea to look at again --> sections
  others[any other module] -- its own part --> sections
  sections --> briefing[briefing]
  briefing --> answer[answer in the chat]
  briefing -- once a day --> notifier[notifier]
```

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `briefing_now` | Everything that is on today | "what should I do today" | read, private |
| `briefing_plan` | Sends it every day at a time | "brief me every day at 7:30" | add |
| `briefing_stop` | Ends that | "stop the daily briefing" | add |

- **Table:** `briefing_schedule`, with at most one row.
- **Job:** `briefing_send`. If P.A.G.E was off at the planned time, it still sends up to four hours late.
- **Other modules it uses:** none by name. A part that fails says so, and the rest still comes.

### `modules/briefing/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput`, `PlanBriefing` | The inputs of the tools | `tools`, `service` |
| `Briefing`, `Part`, `Plan` | The results | `service`, `tools` |
| `Schedule` | When it is sent, and the last day it was | `service`, `repository` |

### `modules/briefing/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `BriefingService` | `now` collects the parts, `plan` and `stop` set the daily one, `send_daily` is the job | `tools`, `register` |
| `as_text` | Words a briefing | `tools`, `BriefingService` |
| `Schedules` | The interface of where the time is kept | `BriefingService` |
| `STILL_USEFUL` | How late a briefing may still come | `BriefingService` |

### `modules/briefing/repository.py`: the table

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteSchedule` | Reads and writes `briefing_schedule` | `register` |

### `modules/briefing/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: reminders

Things to do, with or without a time, and a message when the time has come.

```mermaid
stateDiagram-v2
  [*] --> waiting: add with a time
  [*] --> listed: add without a time
  waiting --> sent: the job sends a message
  sent --> waiting: it repeats, or was moved
  waiting --> done
  sent --> done
  listed --> done
```

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `reminders_add` | Adds one, for a time, a repeat or neither | "remind me tomorrow at 9:30 to call Ada", "add buy tea to my list" | add |
| `reminders_list` | Lists what is open | "show my reminders" | read |
| `reminders_done` | Marks it as done. A repeating one moves on to its next time | "reminder 3 is done" | add |
| `reminders_move` | Reminds later or at another time | "snooze reminder 3 for 10 minutes" | add |
| `reminders_delete` | Deletes one | None, on purpose | needs approval |

- **Table:** `reminders_items`.
- **Job:** `reminders_send`, every 15 seconds. The key of a message is the reminder and its due time, so
  each is sent once. After a pause of P.A.G.E, each late one comes once and says that it is late.
- **Times:** stored in UTC. A repeating one also stores the owner's local time, so nine o'clock stays nine
  o'clock when the clocks change. A time that the clocks skip comes an hour later.
- **Sentences** cover only plain times. "Remind me to call Ada on Friday" goes to a model, because a pattern
  would lose the day without saying so.
- **Private ones** are listed as "(private)", unless the chat is private.
- **Other modules it uses:** none. It adds two parts to the briefing.

### `modules/reminders/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `AddReminder`, `ListReminders`, `ChosenReminder`, `FinishReminder`, `MoveReminder` | The inputs of the tools | `tools`, `service` |
| `ReminderView`, `ReminderList`, `Deleted` | The results, with times in the owner's time zone | `service`, `tools` |
| `Reminder` | A reminder as stored | `service`, `repository` |
| `Repeat` | `NEVER`, `DAILY`, `WEEKDAYS` or `WEEKLY` | All of the above |
| `A_TIME` | The times that work without a model | `tools` |
| `HIDDEN`, `MOST_LISTED` | What stands for a private text, and the longest list | `service` |

### `modules/reminders/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `ReminderService` | One method per tool: `add`, `show`, `finish`, `move` and `delete`. `send_due` is the job, `for_today` and `without_date` are the parts of the briefing | `tools`, `register` |
| `Reminders` | The interface of where reminders are kept | `ReminderService` |
| `LATE`, `MOST_WITHOUT_DATE` | When a message says that it is late, and how many undated things the briefing shows | `ReminderService` |

### `modules/reminders/repository.py`: the table

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteReminders` | Reads and writes `reminders_items`. A change is saved only if the reminder is still as it was read | `register` |

### `modules/reminders/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: ideas

Catches an idea in one sentence, word for word, and finds it again.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `ideas_add` | Saves an idea | "idea: a tea club" | add |
| `ideas_find` | Lists or searches ideas, and counts the private ones | "show my ideas about tea" | read |
| `ideas_find_private` | The same for private ideas | "show my private ideas" | read, private |
| `ideas_note` | Adds a thought to an idea | None, a model does it | add |
| `ideas_set_aside` | Puts an idea away, or brings it back | None, a model does it | add |
| `ideas_rewrite` | Replaces the text | None, on purpose | needs approval |
| `ideas_delete` | Deletes an idea with its notes | None, on purpose | needs approval |

- **Tables:** `ideas_items` and `ideas_notes`.
- **Private ideas:** an idea from a private chat is private for good. A cloud model learns only how many
  there are.
- **Other modules it uses:** none. It adds one idea to the briefing that nobody touched for a week, another
  one every day. A brainstorming session saves ideas here through the model.

### `modules/ideas/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `AddIdea`, `FindIdeas`, `ChosenIdea`, `AddNote`, `SetAside`, `RewriteIdea` | The inputs of the tools | `tools`, `service` |
| `Idea`, `IdeaList`, `Deleted` | The results | `service`, `repository`, `tools` |
| `IdeaText`, `ShortText` | Text within limits | The inputs |
| `LONGEST_IDEA`, `MOST_IDEAS` | The longest text, and the longest list | This file, `service` |

### `modules/ideas/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `IdeaService` | One method per tool: `add`, `find`, `find_private`, `add_note`, `set_aside`, `rewrite` and `delete`. `worth_another_look` is the part of the briefing | `tools`, `register` |
| `Ideas` | The interface of where ideas are kept | `IdeaService` |
| `RESTS_FOR` | How long an idea rests before the briefing brings it back | `IdeaService` |

### `modules/ideas/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteIdeas` | Reads and writes both tables | `register` |

### `modules/ideas/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: brainstorm

A partner to think with. The chat's model does the thinking. This module tells it how to behave, asks for
the strong model, and keeps the notes.

```mermaid
sequenceDiagram
  actor Owner
  participant chat as core/chat
  participant module as brainstorm
  participant model as strong cloud model
  Owner->>chat: brainstorm about a tea club
  chat->>module: brainstorm_start (no model needed)
  Owner->>chat: it should be small
  chat->>module: guidance?
  module-->>chat: how to behave, the topic, the notes so far, strong model please
  chat->>model: the conversation and that guidance
  model->>module: brainstorm_note, ideas_add, brainstorm_finish
  model-->>Owner: one question, or an honest opinion
  Note over Owner,module: Days later, "continue session 1" brings the notes back
```

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `brainstorm_start` | Starts a session | "brainstorm about a tea club" | add |
| `brainstorm_continue` | Goes on with an earlier one | "continue session 2" | add |
| `brainstorm_note` | Keeps one insight | None, the model does it | add |
| `brainstorm_finish` | Ends it with a summary | None, the model writes it | add |
| `brainstorm_pause` | Leaves it without a summary | "pause the brainstorming" | add |
| `brainstorm_list` | Lists sessions | "show my brainstorming sessions" | read |
| `brainstorm_delete` | Deletes one with its notes | None, on purpose | needs approval |

- **Tables:** `brainstorm_sessions` and `brainstorm_notes`. The database allows one active session.
- **End:** a session that nobody used for three hours is no longer active.
- **Private:** a session from a private chat goes only to the local model, also when it is continued later.
- **Other modules it uses:** none by name. If `ideas` is off, the model just has no tool to save ideas.

### `modules/brainstorm/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `StartSession`, `ListSessions`, `ChosenSession`, `AddNote`, `FinishSession` | The inputs of the tools | `tools`, `service` |
| `SessionView`, `SessionList`, `Deleted` | The results | `service`, `tools` |
| `Session` | A session as stored, with its notes | `service`, `repository` |
| `HIDDEN` | What stands for the topic of a private session | `service` |

### `modules/brainstorm/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `BrainstormService` | One method per tool: `start`, `resume`, `add_note`, `finish`, `pause`, `show` and `delete`. `guidance` tells the chat model how to behave | `tools`, `register` |
| `Sessions` | The interface of where sessions are kept | `BrainstormService` |
| `RESTS_AFTER`, `MOST_LISTED` | When a session stops being active, and the longest list | `BrainstormService` |

### `modules/brainstorm/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteSessions` | Reads and writes both tables | `register` |

### `modules/brainstorm/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: advisor

Conversations about the owner's life. While one is open, everything in the chat is private, so only the
local model answers, whatever the switch says. Without a local model there is no advice.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `advisor_start` | Opens a talk | "I need some advice" | add, private |
| `advisor_end` | Ends it | "end the talk with my advisor" | add, private |
| `advisor_memory` | Lists what it remembers | "what does my advisor know about me" | read, private |
| `advisor_remember` | Remembers a goal, a value or a fact | None, on purpose | needs approval, private |
| `advisor_forget` | Forgets one | None, on purpose | needs approval, private |

- **Tables:** `advisor_memories`, and `advisor_talk` with at most one row.
- **Memory:** the owner approves each entry and sees it word for word first. Nothing else is kept.
- **End:** a talk that rests for three hours is over.
- **Limits:** it is told to say that it is no professional, and to point to real help in an emergency. How
  well a small local model follows that has not been tested yet.
- **Other modules it uses:** none.

### `modules/advisor/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput`, `Remember`, `Forget` | The inputs of the tools | `tools`, `service` |
| `Memory`, `MemoryList`, `Talk`, `Forgotten` | The results | `service`, `repository`, `tools` |
| `Kind` | `GOAL`, `VALUE` or `FACT` | `Remember`, `Memory` |

### `modules/advisor/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `AdvisorService` | One method per tool: `start`, `end`, `memory`, `remember` and `forget`. `guidance` tells the chat model how to behave and keeps the talk private | `tools`, `register` |
| `Memories` | The interface of where the memory is kept | `AdvisorService` |
| `ENDS_AFTER` | When a talk is over by itself | `AdvisorService` |

### `modules/advisor/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteMemory` | Reads and writes both tables | `register` |

### `modules/advisor/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: discord

Joins and leaves voice calls when asked. The bot itself is an adapter, described under "How Discord
works". It is connected only while this module is on, so `page module off discord` disconnects it.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `discord_join` | Joins the voice channel that the owner is in | "join me" | add |
| `discord_leave` | Leaves the call | "leave the call" | add |
| `discord_status` | Says which channel it is in | None | read |

```mermaid
flowchart LR
  sentence["join me"] --> tools --> service[CallService]
  service -. VoiceCall .-> link[CallLink]
  link --> bot[Bot]
```

- **Tables:** none.
- **Other modules it uses:** none.
- On the web page, the tools answer that this works only on Discord.

### `modules/discord/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput` | These tools need no input | `tools`, `service` |
| `CallView` | The channel that P.A.G.E is in, if any | `service`, `tools` |

### `modules/discord/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `CallService` | `join`, `leave` and `status`. Joining twice is harmless | `tools` |

### `modules/discord/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |
