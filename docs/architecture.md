# Architecture

What each part of the code does, how it is used, and how the parts connect. Start with the picture,
then look up a file or function in the tables. A test fails if a file or a public name is missing
here.

## The big picture

Arrows show the main "uses" connections. A dashed arrow goes through an interface: the module does not
know which adapter answers.

```mermaid
flowchart TD
  owner([Owner]) --> webpage[web page and dashboard] & cli & discordapp[Discord app]
  subgraph adapters [adapters: the outside world]
    cli[cli: the page command]
    web[web: server, page, dashboard, voice]
    models[models: Ollama and Gemini]
    calendars[calendars: iCloud]
    mailbox[mail: reads an inbox, adds drafts]
    discord[discord: messages and calls]
    speech[speech: hears and speaks]
    recognition[recognition: is it the owner?]
    internet[internet: weather, news, web]
    machine[machine: looks, starts programs]
    folders[files: reads folders and PDFs]
  end
  webpage --> web
  companion[page-laptop, a program on the laptop] -- asks for orders --> web
  companion --> screen[(Ollama on the laptop, for the screen)]
  discordapp --> discord
  discord --> chat & speech
  app[app: lists the modules]
  subgraph core [core: shared building blocks]
    instant[instant: typed sentences]
    chat[chat: the conversation and its tool loop]
    router[router: picks a model]
    toolbox[toolbox: picks the tools a model sees]
    runner[runner: runs a tool]
    loader[modules: loads each module on its own]
    registry[registry: what one module offers]
    transcript[transcript: keeps the chat]
    db[db: one file, locked per module]
  end
  subgraph features [modules: one folder each]
    calendar[calendar] & mail[mail] & briefing[briefing] & reminders[reminders] & ideas[ideas]
    brainstorm[brainstorm] & advisor[advisor] & focus[focus]
    projects[projects and their agents]
    documents[files: answers from your files]
    memory[memory] & world[world: weather, news] & computer[machine: status, long jobs]
    actions[actions] & protocols[protocols] & initiative[initiative: speaks first]
    schedules[schedules: does things by itself]
    laptop[laptop: programs and the screen there]
    calls[discord: join or leave a call]
    repair[repair: notes failures, drafts fixes]
  end
  file[(page.sqlite3)]
  ollama[(Ollama, a separate program)]
  gemini[(Gemini, on the internet)]
  models --> ollama & gemini
  icloud[(iCloud, at Apple)]
  mailserver[(your mail service)]
  public[(public web: Open-Meteo, feeds, Tavily, pages)]
  app --> calendars & mailbox & internet & machine & folders
  mailbox --> mailserver
  disk[(your folders)]
  folders --> disk
  documents -. interface .-> folders
  calendars --> icloud
  internet --> public
  world & projects -. interface .-> internet
  computer & actions & repair -. interface .-> machine
  calendar -. interface .-> calendars
  mail -. interface .-> mailbox
  cli --> app
  cli --> web & discord
  web --> chat & runner & speech & recognition
  web -. passes on reports and results .-> laptop
  chat --> transcript
  transcript --> db
  protocols & schedules -. sentences .-> instant
  chat --> instant
  chat --> runner
  chat --> router
  chat --> toolbox
  toolbox --> loader
  router --> models
  instant --> runner
  runner --> loader
  app --> loader
  loader --> features
  features --> registry
  calls -. asks .-> discord
  registry --> db
  db --> file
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
    chat->>chat: toolbox picks the tools that fit
    chat->>model: the conversation and those tools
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
- The page lists every tool that ran, so a claim with no tool behind it stands out. If a tool result is
  `Sourced`, such as a file search, the line also names the places it came from. If a model says that
  it saved, moved or remembered something, or will do so, although no tool ran, it is told so once and may
  try again. If it insists, the answer ends with "Nothing was saved or changed just now".
- If the owner gives an order such as "move the dentist to Friday" and a local model only asks back, it is
  pointed to the tool once. This counts for tools that the owner approves, so a wrong guess does
  nothing, and for any request that is answered with "shall I?". If the model asks again, or has tried the tool before, the owner sees its question.

The last 40 questions and answers are stored in the database, for the web page and Discord separately,
so the conversation goes on after a restart. An exchange with anything private in it is never stored,
and "new chat" deletes what is. Nothing of it is ever logged.

**How answers stay short.** The built-in instructions ask for one or two sentences, without notes or
offers. A small model does not always obey, so `core/manner.py` looks at the end of each finished answer:

```mermaid
flowchart TD
  answer[the model's answer] --> talk{brainstorming or advisor talk?}
  talk -- yes --> shown[shown as it is]
  talk -- no --> asks{"you asked for something, and it only asks 'shall I?'"}
  asks -- "yes, first time" --> again[the model is told to call the tool]
  asks -- no --> cut["closing notes, offers and 'let me know' are cut off"]
  cut --> shorter[shown, spoken and remembered without them]
```

A note stays if it contains a word such as "not", "problem" or "careful", and an answer is never left empty.
While an answer is being written, its end may be visible for a moment before it is cut off.

**What the model is told each time.** `Chat` puts these together: the built-in manner (a calm, dry
butler who also says when a plan has a flaw), the rules for short answers unless a module leads a longer
conversation (`Guidance.conversation`), how to address the owner (`PAGE_ADDRESS`), the owner's own
instructions if the model is local, what modules want it to know now, what the memory recalls for
this question, and the time where the owner is. Tool results reach it with local times only
(`in_local_time`), so that it cannot mix up two clocks. A cloud model also gets the difference to UTC.

**Which tools the model sees.** All tools together are longer than what a small local model can read at
once, and Ollama refuses a request that does not fit. So `core/toolbox.py` works like a folder of notes
with a table of contents:

```mermaid
flowchart LR
  question --> words{do words fit a module or tool?}
  words -- yes --> full[its tools, in full]
  used[used for the last two questions] --> full
  opened[opened by the model] --> full
  always[marked always] --> full
  full --> request[request to the local model]
  index[one line per module] --> request
  request -- "open_tools(part)" --> opened
```

Ollama makes a model follow the description of a tool's input to the letter. So `shortened` must never
allow only what the tool then refuses.

Every module names its topic and a few words that point to it, with `registry.set_topic`. The request has
a fixed size: instructions and tools come first, and the conversation gets what is left. The latest question
is always in it, with old tool results shortened if need be. A cloud model reads far more at once, so it
gets every tool that is not private, which saves one of its few free requests.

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
an answer. Two more things stay here: the owner's own `instructions.md` and the name of the time zone. Passwords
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
  ear --> speech[speech: turn into text, long ones in pieces]
  speech -- no words --> again[asks the owner to say it again]
  speech --> meant{meant for P.A.G.E?}
  meant -- no --> nothing
  meant -- yes --> queue
  queue --> conversation[conversation: the same chat as on the web page]
  conversation --> written[written answer, or Approve and Cancel buttons]
  conversation --> alone{alone in the call?}
  alone -- yes --> spoken[spoken answer as well]
  outbox[(outbox)] --> written
```

- **Who is heard.** Only the owner, known by Discord user ID. Discord says which packets are whose. If it
  has not said so yet, the owner's packets are the ones that open with the owner's end-to-end key. The
  sound of others cannot be opened with it, and is dropped.
- **Calls are encrypted end to end.** After joining, P.A.G.E waits a few seconds for the keys. Without
  them nobody could hear the other, so it leaves again and writes what is wrong.
- **What counts.** Every direct message, every mention on the owner's server, and in a call every
  sentence. With other people in the call, only sentences that start with "Page" or "Hey Page" count.
- **Where answers go.** Written answers go where the question came from, so an answer to a mention can be
  read by others in that channel. Answers from a call go to the direct messages. They are spoken only if
  nobody else is in the call.
- **Approvals.** Only the owner's press of a button counts. Saying or typing "yes" does not.
- **"Private on"** and "private off", written or spoken, do what the "Private" box does on the web page:
  cloud models are not asked. It is off again after a restart.
- **"Stop"** ends the current answer at once. A few words said over P.A.G.E silence it too: see "How to
  interrupt P.A.G.E".
- **No words in what it heard?** If the owner is alone in the call and spoke for 2 seconds or more, P.A.G.E
  asks to hear it again. Shorter sounds are taken for a cough.
- **Speech stays on this machine.** Discord itself can read every written message and answer, also
  those that never go to a cloud model.
- **Messages written while the bot is not running are not answered later.** Reminders and other notices
  wait in the outbox.

### Private calls

Discord lets no bot into a direct call. A voice channel that only the owner and the bot use takes its
place: the call room, set as `PAGE_DISCORD_CALL_ROOM_ID`. Without it, nothing below happens.

```mermaid
flowchart TD
  enters[the owner enters the call room] --> pick[P.A.G.E joins by itself]
  ask["call me"] --> outbox
  signal[an urgent signal, through initiative] --> outbox[(outbox: urgent notice)]
  outbox --> written[written as a direct message]
  written --> there{in a call with the owner?}
  there -- yes --> say[said aloud]
  there -- no --> ring[up to three messages with a link to the call room]
  ring --> enters
  pick --> waiting[says what is urgent, or "I'm listening"]
```

- **The owner calls** by entering the room. Hanging up, or saying "leave the call", ends it. P.A.G.E picks
  up again when the owner enters again.
- **P.A.G.E calls** when a notice is marked as urgent. Discord cannot ring for a bot, so it sends a
  message each minute, three at most. Entering the room or writing anything ends that.
- **What is urgent** is decided by the module that sends it. Today that is a calendar event that starts
  soon, and "call me". Reminders are only written.
- **After 15 minutes** an urgent message is old. It is still in the direct messages, but P.A.G.E does not
  call for it or say it.

## How the dashboard works

`/dashboard` is a second page on the same server, made to stay open on a screen. It shows what every
module has to say, and every module can be missing.

```mermaid
flowchart LR
  subgraph modules
    tile[add_tile: title and rows]
    waiting[add_waiting: drafts and fixes to look at]
    names[add_shortcuts: names that run something]
  end
  broken[modules that do not work] --> needs[one card: Needs you]
  approval[an approval in the chat] --> needs
  waiting --> needs
  needs --> state
  outbox[(outbox)] --> state
  tile --> state["/api/dashboard"]
  names --> state
  state -- every 5 seconds --> screen[dashboard.js]
  screen --> left[left: about you] & right[right: about the world] & globe[globe and the main line] & buttons[bottom: protocols and actions]
  buttons --> chat["/api/chat, like a typed sentence"]
```

- A module describes facts, not pictures: a `Tile` has rows with a text, a value, a share for a bar and
  perhaps one button. The dashboard draws them all in the same way.
- **"Needs you" comes first.** It is one card for everything that waits for the owner: an approval, agents'
  drafts that were not kept, drafted fixes to review, and modules that do not work, with the reason. It
  shows at most 8 rows, and goes away when nothing waits. What is in it is not repeated on other tiles.
- A tile that crashes says "This could not be read." The others stay.
- The globe marks the place of the weather. Its rings show the state of P.A.G.E: calm, listening,
  thinking or speaking. It stands still if the device asks for less motion, and shows no invented data.
- Everything is served by P.A.G.E itself. The page loads nothing from the internet.

## How talking in the browser works

```mermaid
sequenceDiagram
  actor Owner
  participant page as dashboard in the browser
  participant voice as adapters/web/voice
  participant speech as adapters/speech
  participant owner as adapters/recognition
  participant chat as core/chat
  Owner->>page: "Voice"
  page->>voice: open the speech models
  Owner->>page: Page, system status.
  Note over page: a pause ends the sentence
  page->>voice: the recording of this sentence, with a photo if the camera is on
  voice->>speech: turn into text, long recordings in pieces
  alt there are no words
    voice-->>page: "could not make out any words", if it was long or a reply was expected
  else the name is missing
    voice-->>page: nothing, it was not meant for P.A.G.E
  else
    voice->>owner: does this sound like the owner?
    Note over voice,owner: if not, the page says so and nothing happens
    voice-->>page: "system status."
    page->>chat: the same as typing it
    page->>voice: read out the answer
    loop each sentence of the answer
      voice->>speech: turn into sound
      voice-->>page: the sound, which plays right after the one before
    end
    Note over page: for 8 seconds a reply needs no name
  end
```

- **Recordings go only to P.A.G.E's own machine,** are turned into text there and are not stored. Sentences
  without "Page" or "Hey Page" are dropped after that.
- **Long sentences are heard in pieces.** The listening model fails on more than about 9 seconds, so
  `short_pieces` cuts a longer recording where it is quietest, and `joined` puts the texts together again.
- **Only the owner is answered,** once P.A.G.E has learned the owner's voice. Until then, anyone near the
  microphone can speak to it. Approvals always need a press of the button. See the next section.
- **An answer is spoken sentence by sentence.** Making speech takes less than a tenth of the time that it
  lasts, so the first sentence plays while the others are still being made. Speaking starts only when the
  whole answer is written, because `Chat` may still correct a claim that something was done.
- While it speaks, it still listens, but only for an interruption: see the next section. When speech ends early,
  the sentences that were not made yet are never made. While it thinks, it does not listen.
- Browsers allow the microphone only on the machine itself (`127.0.0.1`) or over HTTPS.
- Its own messages are read out too while the voice is on.

## How to interrupt P.A.G.E

On the dashboard and in a Discord call, P.A.G.E keeps speaking until you have said a few words. The two only
differ in who hears you: `voice.js` with `WebVoice`, or `OwnerEar` with `Bot`. The rules are the same functions in
`adapters/speech/text.py`.

```mermaid
flowchart TD
  sound[you make a sound while P.A.G.E speaks] --> long{0.8 seconds of voice?}
  long -- "yes, look at the last 4 seconds" --> over{"talks_over: 3 words, its name, or a stop?"}
  over -- not yet --> long
  over -- yes --> pause[the voice pauses]
  long -- no --> pauseless[it goes on speaking]
  pause --> end1[you finish the sentence]
  pauseless --> end1
  end1 --> all{"talks_over: the whole sentence?"}
  all -- "no: a cough, 'yes, yes', its own voice" --> on[it goes on where it was, nothing is left out]
  all -- "only a stop" --> silent[silence, and no question]
  all -- yes --> drop[the rest of the speech is dropped]
  drop --> chat["Chat.send(interrupts=True): answers this and the message before together"]
```

- **A cough or a word or two change nothing.** They are not answered either. So a short answer such as "yes"
  counts only once P.A.G.E is silent.
- **"Stop", "wait a second" and similar** end the speech without a new question.
- **Together with the message before.** The model sees both messages, its own answer and what the tools did.
  An extra instruction tells it to answer both together and to repeat nothing. If it still makes exactly the same
  tool call, the call has the same key as before, so tools that take a key do it only once.
- **An interruption never approves anything.** It counts as writing something else, which drops a call that
  waits for approval.
- **P.A.G.E does not interrupt itself.** The browser and Discord remove the sound of the speakers from the
  microphone. For what gets through, `is_echo` compares the words with what P.A.G.E is saying. That also holds for
  a sentence that began during the speech and ended after it, so P.A.G.E does not answer itself.
- **Only the owner interrupts.** Discord knows who speaks. On the dashboard the voice must be the owner's, once it
  has been learned. Only a plain "stop" is taken from anybody.
- **On Discord, P.A.G.E does not start to speak while you do.** If you go on after a pause while it still thinks,
  the first answer is only written, and the spoken one covers both.

## How P.A.G.E knows its owner

"Know me" on the dashboard teaches it: five sentences read aloud, then five photos if the owner wants the
camera to help. `adapters/recognition` turns each into a row of numbers, a *print*. Two prints of the same
person point in nearly the same direction, and how nearly is the likeness, from -1 to 1.

```mermaid
flowchart TD
  sentence[a sentence that was meant for P.A.G.E] --> learned{is a voice learned?}
  learned -- no --> answer[answer]
  learned -- yes --> camera{what does the camera see?}
  camera -- "no camera, or no face learned" --> alone[needs a likeness of 0.42]
  camera -- the owner --> view[needs only 0.33]
  camera -- "nobody, or only others" --> away[needs 0.50]
  alone & view & away --> enough{does the voice reach it?}
  enough -- yes --> answer
  enough -- no --> refuse[say so, and do nothing]
```

- **The voice decides, and the camera helps.** One or two words are often too little to tell a voice by. If
  the owner is in view, less is enough. A face alone never lets a sentence through, so a stranger who
  speaks next to the owner is refused.
- **How well it works.** Measured on short clips from the public Speech Commands recordings, with three
  random groups of 40 people:

  | Length of the sentence | Owner refused, camera sees the owner / no camera / camera does not | A stranger let through, in the same order |
  | --- | --- | --- |
  | one word | 9% / 28% / 57% | 2.9% / 0.4% / under 0.1% |
  | two words | 0.1% / 3% / 9% | 6.5% / 1.2% / 0.2% |
  | three words | 0% / 0.4% / 1.4% | 8.6% / 2.0% / 0.4% |

  Learning and testing used the same kind of recording, so another microphone or a cold will do worse. The
  face model told 38 pairs of photos of the same person from 262 pairs of different people without a
  mistake.
- **It is not a lock.** A recording of the owner's voice can fool it, and so can a photo in front of the
  camera. That is why speech still cannot approve anything, and why signing in still needs the key.
- **What is kept:** only the prints, in `owner-prints.json` in the data folder. Only P.A.G.E's own user can
  read it. It is not in the database, so not in backups, no tool or model can see it, and nothing about
  other people is ever stored. Photos and recordings are measured on P.A.G.E's own machine and dropped.
- **If the file is damaged** or a model is missing, spoken sentences are refused and not let through.
- Typing is not checked, since the page needs the key. Discord is not either: it already tells P.A.G.E whose
  account speaks.

## What P.A.G.E does without being asked

```mermaid
flowchart LR
  jobs[jobs: every few seconds] --> job[a job of a module, such as due reminders]
  jobs --> initiative[initiative: every minute]
  signals[signals of all modules: ice, a finished job, a meeting soon] --> initiative
  initiative -- new, and not a quiet hour --> notifier
  jobs --> schedules[schedules: every 30 seconds]
  signals --> schedules
  job --> notifier[notifier of that module]
  schedules --> notifier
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
| tell the chat model what is known about a question | `add_recall` | `Chat`, before every question to a model |
| hear when a model said that it cannot do something | `add_refusal` | `Chat`, after such an answer |
| show facts on the dashboard | `add_tile` | The dashboard |
| list what waits for a decision of the owner | `add_waiting` | The card "Needs you" of the dashboard |
| notice something worth saying | `add_signals` | Any module that asks `context.signals()`, which is `initiative` |
| let names chosen by the owner run its tools | `add_shortcuts` | `InstantRoute` and the dashboard |
| run sentences as if they were typed | `context.sentences()` | The module, which is `protocols` |
| give orders to the owner's laptop | `set_laptop` | The web server, which the laptop asks. The module is `laptop` |
| make a backup | `context.back_up` | The module, which is `machine` |
| send a message by itself | `context.notifier` | `Outbox` |
| work regularly | `add_job` | `JobRunner` |
| use a language model itself | `context.model` | The module |
| learn what failed in this process | `context.failures` | One module, which is `repair` |

## How P.A.G.E reaches your laptop

P.A.G.E may run on a server. It never connects to the laptop. A small program there, `page-laptop`, asks
for work again and again, so the laptop opens no port.

```mermaid
sequenceDiagram
  actor you as You
  participant page as chat
  participant module as module laptop
  participant web as web server
  participant laptop as page-laptop
  participant ollama as Ollama on the laptop
  laptop->>web: how I am, and which actions I have
  Note over web,laptop: the question stays open for up to 25 seconds
  you->>page: what's on my screen?
  page->>module: laptop_look
  module->>module: write the order into the database
  web->>module: is there an order?
  web-->>laptop: look, with your question
  laptop->>ollama: a picture of the screen
  ollama-->>laptop: a description
  laptop->>web: the description
  web->>module: result
  module-->>page: the description
  page-->>you: You are reading a recipe for scones.
```

What keeps this safe:

- **There are only two kinds of orders:** start an action from the list on the laptop, and look at the
  screen. There is no order that carries a command or a file, so a stolen server cannot send one.
- **The list belongs to the laptop.** `page-laptop` reads `actions.json` for each order. If an action has
  `"ask": true`, it starts only with an order that says that the owner approved it.
- **The picture never leaves the laptop.** Only the description does, and that is private, so no cloud
  model sees it.
- **The laptop has its own key.** It opens only the two addresses for the laptop. The connection must use
  HTTPS, unless both are on the same computer.
- **Orders are short-lived.** One that the laptop does not take within 10 seconds is withdrawn.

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
    talk[core_chat: the latest conversation, without anything private]
    f[focus_sessions]
    p[projects_items, projects_files, projects_tasks, projects_roles, projects_goals]
    m[memory_topics, memory_facts]
    d[files_folders, files_documents, files_passages]
    more[one or more tables each: world, machine, protocols, initiative, laptop, repair, ...]
    c[calendar_events, calendar_sources, calendar_status]
    ma[mail_messages, mail_watches, mail_status]
    t[thinking_...]:::later
  end
  focus[focus] --> f
  projects[projects] --> p
  calendar[calendar] --> c
  mail[mail] --> ma
  memory[memory] --> m
  documents[files] --> d
  thinking[thinking partner]:::later -.-> t
  core[core] --> history & switches & notices & quota & talk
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
| `page owner` | Shows whether P.A.G.E knows the owner's voice and face. `--download` fetches the models for it, `--forget` deletes what it learned | `OwnerCheck` |
| `page laptop-key` | Shows the key that connects the laptop, and creates it. `--new` replaces it at once | `laptop_key` |
| `page discord` | Answers on Discord until stopped. `--set-token` stores the bot token, `--download-speech` fetches the speech models | `serve` |
| `page cloud-key` | Stores the key for Gemini | `save_key` |
| `page search-key` | Stores the key for web search by agents | `save_search_key` |
| `page memory export <folder>` | Copies the memory out as Markdown files with an index | `MemoryService.export` |
| `page files add <folder>`, `list`, `read`, `cloud`, `remove` | Chooses the folders to answer from, and whether cloud models may see them | `FileService` |
| `page machine watch <name> ...`, `unwatch`, `jobs` | Follows a long job by the log it writes | `MachineService` |
| `page actions example`, `check` | Creates the list of programs that P.A.G.E may start, or shows it | `ActionsInFile` |
| `page say <sentence>` | Sends one message from a terminal and prints the answer | `Chat` |
| `page module list` | Shows every module and its state | `Modules.all` |
| `page module on <name>`, `off <name>` | Switches a module, keeping its data | `Modules.switch` |
| `page module purge <name> --backup <folder>` | Deletes the data of a module that is off or removed | `Modules.purge` |
| `page calendar connect`, `sync`, `disconnect` | Signs in to iCloud, reads the calendar now, or forgets the login and the copy. Comes from the calendar module | `CalendarService` |
| `page mail connect`, `sync`, `disconnect` | Signs in to your mailbox, looks into it now, or forgets the login and the copy. Comes from the mail module | `MailService` |
| `page migrate` | Creates the database or brings it up to date | `Modules.migrate` |
| `page projects export <project> <folder>` | Writes a project's files into a new folder | `export` |
| `page repair export <issue> <file>` | Writes a drafted fix as a patch, for review with Git | `export` |
| `page doctor` | Checks health and changes nothing | `examine`, `check_models` |
| `page backup <folder>` | Copies the live database into a new file | `back_up` |
| `page restore <file>` | Restores a backup, never overwriting a database | `restore` |

These run on the laptop, not where P.A.G.E runs:

| Command | What it does | Main function |
| --- | --- | --- |
| `page-laptop connect <address>` | Stores the address of P.A.G.E and the laptop's key. `--model` names the model that looks at the screen | `run` in `adapters/laptop/companion.py` |
| `page-laptop example`, `check` | Creates the list of actions, or shows it and tries the connection | `ActionsInFile`, `Companion` |
| `page-laptop` | Does orders until stopped. `page-laptop-hidden` is the same without a window | `serve` |

The [runbook](runbook.md) shows when to use them.

## Files and functions

### `app.py`: lists the modules and models

| Name | What it does | Used by |
| --- | --- | --- |
| `MODULES` | The installed modules, one line each. The lines with a `_load_...` function also give the module its adapter, such as iCloud, the weather or this computer | `cli` |
| `build_router` | Connects the models that are set up. Another cloud service is a change here and one new file | `cli` |
| `with_call` | The same modules, but with a discord module that can really join a call | `cli` |
| `check_models` | What `page doctor` says about the models. It asks Ollama whether it is running and has the model, without starting it. It does not contact the cloud | `cli` |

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
| `TIME_LIMIT_SECONDS`, `VOICE_LIMIT_SECONDS` | How long the page waits for one answer, and for hearing or speaking | This file |
| `LARGEST_BODY` | The largest request it accepts | This file |
| `MOST_WAITING` | How many rows the card "Needs you" has at most | This file |
| `LAPTOP_WAITS_SECONDS` | How long the laptop's question for work stays open | This file |

| Address | What it does | Passes to |
| --- | --- | --- |
| `GET /`, `/dashboard` and the files in `static/` | The two pages themselves. The only part that needs no sign-in, apart from signing in | |
| `GET /api/dashboard` | The tiles of all modules, the names that run something, the latest messages and whether there is a voice | `Modules.tiles`, `Modules.waiting`, `Chat.view`, `InstantRoute.shortcuts` |
| `POST /api/voice` | Opens the speech models | `WebVoice.wake` |
| `POST /api/voice/heard` | Takes the recording of one sentence and returns its words, or nothing if it was not for P.A.G.E. A photo may follow the sound; `?photo=` is its size. Answers 403 if somebody else spoke | `WebVoice.hear` |
| `POST /api/voice/heard?over=true` | The same for a sentence said while P.A.G.E spoke. Nothing means that it goes on speaking, and an empty text that it only falls silent. With `?overlapped=true` the speech ended first, and only P.A.G.E's own voice is left out | `WebVoice.hear_over`, `hear` |
| `POST /api/voice/interrupts` | Takes the last seconds of a sentence that still goes on, and says whether P.A.G.E should pause | `WebVoice.interrupts` |
| `GET /api/owner` | Whether the owner's voice and face are known, and how many samples a lesson takes | `OwnerCheck.known` |
| `POST /api/owner/voice`, `/api/owner/face` | Takes one sentence or one photo of a lesson, and returns how many are left | `OwnerCheck.learn_voice`, `learn_face` |
| `POST /api/owner/forget` | Deletes the prints | `OwnerCheck.forget` |
| `GET /api/voice/speech` | The latest answer as sound, or one of the messages with `?notice=`. One WAV file per sentence, one after the other, each sent as soon as it is made | `WebVoice.say` |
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
| `POST /api/laptop/orders` | With the laptop's key: takes its report and answers with the next order, or with none after a while | `Modules.laptop` |
| `POST /api/laptop/results` | With the laptop's key: takes what came of an order | `Modules.laptop` |

The files in `adapters/web/static/` are the page: `index.html` is the structure, `page.css` the look,
and `page.js` the behaviour. `page.js` loads the panel of each module and gives it four functions:
`run` (run a tool, asking for approval if needed), `say` (show a notice), `fail` (show an error) and
`time` (show a time in the configured zone).

| File in `static/` | What it does |
| --- | --- |
| `connection.js` | Talks to the server. Both pages use it |
| `dashboard.html`, `dashboard.css`, `dashboard.js` | The dashboard: its structure, look and behaviour |
| `globe.js`, `land.js` | Draws the globe and its rings, and where there is land (from Natural Earth, which is in the public domain) |
| `voice.js`, `microphone.js` | Finds sentences in what the microphone hears, plays the sentences of an answer while they arrive, and pauses them when somebody talks over them |
| `camera.js` | Takes photos with the camera |
| `lesson.js` | The "Know me" window, which teaches P.A.G.E the owner's voice and face |
| `saira-*.woff2`, `saira-LICENSE.txt` | The typeface Saira Semi Condensed and its open licence |

### `adapters/web/voice.py`: hearing and speaking for the browser

| Name | What it does | Used by |
| --- | --- | --- |
| `WebVoice` | `wake` opens the speech models at the first use, `hear` turns a recording into a sentence for P.A.G.E or nothing, says so if it found no words, and refuses other people than the owner, `interrupts` and `hear_over` judge what is said while P.A.G.E speaks, `say` turns a text into sound files, one per sentence, each made when it is asked for | `create_app` |
| `latest_answer` | What to read out after a question, also that an approval is waiting | `create_app` |
| `LoadSpeech` | The type of the function that opens the speech models | `cli`, `create_app` |
| `recording` | Checks that what the page sent can be sound | `WebVoice`, `create_app` |
| `LARGEST_RECORDING`, `LARGEST_PHOTO` | The largest recording it accepts, about 25 seconds, and the largest photo | `create_app` |

### `adapters/discord/bot.py`: the bot

| Name | What it does | Used by |
| --- | --- | --- |
| `serve` | Stays connected until stopped. While the discord module is off, it waits without a connection | `cli` |
| `Bot` | One connection: takes messages, button presses and sentences from a call, queues them, and sends answers and notices. Pauses its voice when the owner talks over it, and goes on if that was nothing | `serve` |
| `CallLink` | Lets the discord module use the bot's call from another thread. Implements `VoiceCall` | `cli`, `with_call` |
| `is_on` | Whether the discord module is on | `serve`, `Bot` |
| `CHANNEL` | `discord`: the name of the module, and of this channel in the outbox | This file |
| `LOOK_SECONDS`, `ANSWER_SECONDS`, `CALL_SECONDS` | How often it looks for notices, and how long it waits for an answer and for a call | This file |
| `RINGS`, `RING_SECONDS`, `FRESH`, `KEYS_SECONDS` | How often and how fast it rings, how long urgent news is worth a call, and how long it waits in a new call for the encryption keys | This file |

### `adapters/discord/conversation.py`: one question, one answer

| Name | What it does | Used by |
| --- | --- | --- |
| `Conversation` | `ask`, `decide` and `stop`, on top of `Chat`. `ask` can say that the message interrupted an answer. Waits for the answer and returns only new lines. Also understands "private on" and "private off" | `Bot` |
| `Answer` | The new lines, which model answered, and a call that waits for approval | `Bot` |
| `run_now` | Makes `Chat` work in the thread that calls it | `serve`, tests |

### `adapters/discord/voice.py`: hearing the owner

| Name | What it does | Used by |
| --- | --- | --- |
| `OwnerEar` | Picks the owner's packets, decrypts them and cuts them into sentences. `event` learns which packets are the owner's, `packet` takes one, `tick` notices a pause. `voiced` and `latest` show a sentence that is not over yet | `Bot`, `ListeningClient` |
| `ListeningClient` | discord.py's voice connection, which also passes on what it receives. `listen` starts taking sound, and `has_keys` tells whether the end-to-end keys are agreed | `Bot` |
| `CallSound` | Turns P.A.G.E's voice into the format of a call | `Bot` |
| `Keys`, `EndToEnd` | The two keys that open a packet right now | `OwnerEar`, `ListeningClient` |
| `PAUSE_SECONDS`, `SHORTEST_SECONDS`, `LONGEST_SECONDS` | When a sentence ends, and which are too short or too long | `OwnerEar` |
| `ENCRYPTION` | The one transport encryption it understands, which Discord requires every server to offer | `ListeningClient` |

### `adapters/discord/text.py`: fitting text

| Name | What it does | Used by |
| --- | --- | --- |
| `literally` | Switches off formatting, so nothing in an approval can be hidden | `Bot` |
| `LONGEST_MESSAGE` | The limit of one message, in characters | `Bot` |

### `adapters/discord/access.py`: the bot token

| Name | What it does | Used by |
| --- | --- | --- |
| `save_token`, `read_token` | Store and read the token in the data folder, readable only by this user | `cli` |
| `TOKEN_NAME` | The name of that file, `discord-token` | This file |

### `adapters/speech/text.py`: what is said, and how it is read out

| Name | What it does | Used by |
| --- | --- | --- |
| `addressed` | Decides whether a sentence was meant for P.A.G.E, and removes its name | `Bot`, `WebVoice` |
| `for_speech` | Leaves out what sounds bad, turns times and units into words with `said_aloud`, puts pauses between lines, and shortens long answers | `Bot`, `WebVoice` |
| `spoken_pieces` | Cuts what `for_speech` returned into sentences, so that the first can be heard at once | `WebVoice` |
| `talks_over` | Whether what was heard while P.A.G.E spoke should interrupt it | `Bot`, `WebVoice` |
| `is_echo` | Whether what was heard is only P.A.G.E's own voice, also if some words were misheard | `Bot`, `WebVoice`, `talks_over` |
| `wants_quiet` | Whether a sentence only asks for silence, such as "stop" | `Bot`, `WebVoice`, `talks_over` |
| `FEW_WORDS` | How many words interrupt P.A.G.E: 3 | This file |
| `FEW_WORDS_SECONDS`, `LATEST_SECONDS` | After how much voice P.A.G.E looks for them, and in how much of the last sound. `voice.js` has the same numbers | `Bot` |
| `split_message` | Cuts long text into several pieces | `Bot`, this file |
| `LONGEST_SPOKEN` | How much of an answer is read out, in characters | This file |
| `WORTH_ASKING_SECONDS` | How long a recording without words has to be before P.A.G.E asks to hear it again | `Bot`, `WebVoice` |

### `adapters/speech/aloud.py`: times and units as words

| Name | What it does | Used by |
| --- | --- | --- |
| `said_aloud` | Writes times, dates, ranges, units, prices and a few abbreviations the way a person says them: "22:00" becomes "10 PM", "8:00–10:00" becomes "8 AM to 10 AM", "0.1 mm" becomes "0.1 millimeters". Only for the voice: the screen keeps the short form | `for_speech`; `is_echo` and `talks_over`, because speech recognition writes "5:30" for what the voice said |

### `adapters/speech/local.py`: hearing and speaking

| Name | What it does | Used by |
| --- | --- | --- |
| `LocalSpeech` | Runs both speech models on this machine: `transcribe` and `speak`, in the `Voice` that it was given and through `soften`. `transcribe` gives the model one piece of `short_pieces` after the other. Implements `Speech` | `cli`, `Bot` |

### `adapters/speech/pieces.py`: cutting long recordings

| Name | What it does | Used by |
| --- | --- | --- |
| `short_pieces` | Cuts a recording into pieces that the listening model can take, each at the quietest moment of its last 3 seconds. Nothing is left out | `LocalSpeech` |
| `joined` | One text from the texts of the pieces, without the full stops that the model adds at each cut | `LocalSpeech` |
| `LONGEST_PIECE` | 8 seconds. The model fails on more than about 9, and its library then returns no text instead of an error | This file |

### `adapters/speech/sound.py`: a pleasant voice

| Name | What it does | Used by |
| --- | --- | --- |
| `soften` | Takes the sharpness out of every "s" and lowers the hiss in the pauses. Takes about 20 milliseconds a sentence | `LocalSpeech` |
| `Samples` | The type of a sound as numbers between -1 and 1 | `LocalSpeech`, `short_pieces` |

### `adapters/speech/models.py`: the speech models

| Name | What it does | Used by |
| --- | --- | --- |
| `LISTENER` | The model for hearing English, Moonshine | `LocalSpeech`, `cli` |
| `VOICES` | The Piper voices that P.A.G.E can speak with, by name. To add one, add a line here, in `.env.example` and in the runbook | `find_voice` |
| `find_voice` | Turns the setting `PAGE_VOICE` into a `Voice`, or lists the names if there is none | `cli` |
| `Voice` | One voice: its model, and which person in it, because one model can hold several | `LocalSpeech`, `VOICES` |
| `SpeechModel` | Where a model comes from, and the checksum of the tested file | This file |
| `download_models` | Fetches what is missing, and refuses a file that is not the tested one | `cli` |
| `model_folder` | Where a model is, or the reason why it cannot be used | `LocalSpeech` |
| `FOLDER` | `speech`: the folder for models in the data folder | This file |

### `adapters/recognition/owner.py`: is it the owner?

| Name | What it does | Used by |
| --- | --- | --- |
| `OwnerCheck` | `is_owner` judges one sentence. `learn_voice` and `learn_face` take the samples of a lesson, `known` reads what was learned, `forget` deletes it, `wake` opens the models early | `WebVoice`, `create_app`, `cli` |
| `OwnerPrints`, `Print` | Everything that is kept: one print of the voice, and one per photo | `OwnerCheck` |
| `Senses` | The interface of the models that measure voices and faces | `OwnerCheck`; implemented by `LocalSenses` |
| `LoadSenses` | The type of the function that opens them | `cli`, `OwnerCheck` |
| `VOICE_ALONE`, `VOICE_IN_VIEW`, `VOICE_OUT_OF_VIEW` | How alike a voice has to be without a camera, while the owner is in view, and while not | `OwnerCheck` |
| `SAME_FACE` | How alike two faces of one person are at least | `OwnerCheck` |
| `SAMPLES`, `SHORTEST_LESSON_SECONDS` | How many samples a lesson takes, and how long a sentence must be | `OwnerCheck`, `create_app` |
| `FILE` | The name of the file with the prints | This file |

### `adapters/recognition/local.py`: measuring voices and faces

| Name | What it does | Used by |
| --- | --- | --- |
| `LocalSenses` | Runs the models on this machine. `voice` cuts off the silence and measures who speaks, `faces` measures every face in a photo. The face models are opened at the first photo. Implements `Senses` | `cli` |

### `adapters/recognition/models.py`: the recognition models

| Name | What it does | Used by |
| --- | --- | --- |
| `VOICE`, `FACE_FINDER`, `FACE` | The three models: WeSpeaker for voices, YuNet to find faces and SFace to compare them | `LocalSenses`, `download_models` |
| `RecognitionModel` | Where a model comes from, and the checksum of the tested file | This file |
| `download_models` | Fetches what is missing, and refuses a file that is not the tested one | `cli` |
| `model_file` | Where a model is, or the reason why it cannot be used | `LocalSenses` |
| `FOLDER` | `recognition`: the folder for these models in the data folder | This file |

### `adapters/keys.py`: files that only P.A.G.E's user can read

| Name | What it does | Used by |
| --- | --- | --- |
| `save_secret`, `read_secret` | Store a key in a private file, and read it | `gemini`, `internet/web`, `companion` |
| `write_private`, `read_private` | Write any text to a file that only this user can read, and refuse to read one that others can read | `OwnerCheck`, this file |
| `is_open_to_others` | Whether other users could read a file. On Windows the folder of the user is closed anyway, so nothing is checked there | This file, `discord/access` |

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
| `OllamaProvider` | Sends the conversation to Ollama and passes the answer on as it arrives. Cuts out the reasoning that some models write before their answer, so it is neither shown nor sent back to the model later. Until it has seen an answer without reasoning, it shows the text only once it is sure what belongs to the answer. `require_local_model` checks, before every request, that Ollama is reachable, has the model and does not run it in its own cloud. `look` asks about a picture | `build_router`, `check_models`, `Screen` |
| `SILENCE_SECONDS` | How long the model may say nothing | This file |
| `CONTEXT_TOKENS` | How much text the model can take in at once. `LOCAL_ROOM` in `core/chat.py` must fit into it | This file, tests |

### `adapters/internet/fetch.py`: visiting an address

Everything from the open internet comes through here. It refuses addresses inside the owner's network
or machine, also after a redirect, so no page or feed can make P.A.G.E look there.

| Name | What it does | Used by |
| --- | --- | --- |
| `Fetcher` | `get` visits a public address, `post` asks a service. Limits the time, the size and the redirects | `OnlineWorld`, `OnlineWeb` |
| `Answer` | What came back, and from where in the end | `OnlineWorld`, `OnlineWeb` |
| `find_addresses`, `Finder` | Turn a host name into numbers, and the type of such a function | `Fetcher` |
| `TIME_LIMIT_SECONDS`, `LARGEST_ANSWER` | The limits for one visit | This file |

### `adapters/internet/world.py`: weather and news

The weather comes from [Open-Meteo](https://open-meteo.com) (CC BY 4.0), which needs no account and is free
for private use.

| Name | What it does | Used by |
| --- | --- | --- |
| `OnlineWorld` | A `WorldSource`. `find_place` looks up a town, `weather` reads the next days, `headlines` reads an RSS or Atom feed | `app` |
| `FORECAST_URL`, `PLACES_URL` | The two addresses of Open-Meteo | This file |
| `MOST_HEADLINES` | How many it takes from one feed | This file |

### `adapters/internet/web.py`: searching and reading pages

| Name | What it does | Used by |
| --- | --- | --- |
| `OnlineWeb` | A `WebReader`. `search` asks Tavily, `read` turns a page into plain text. It cannot sign in, send forms or run scripts | `app` |
| `page_text` | What a reader sees of a page, without menus and scripts | `OnlineWeb` |
| `save_search_key`, `read_search_key` | Keep the key for the search service | `cli`, `OnlineWeb` |
| `KEY_NAME` | The name of that file, `search-key` in the data folder | This file |
| `SEARCH_URL`, `MOST_RESULTS`, `MOST_SEARCHES_A_DAY` | Where it searches, how much it takes, and how often at most | This file |

### `adapters/machine/local.py`: this computer

| Name | What it does | Used by |
| --- | --- | --- |
| `LocalMachine` | A `Machine` that only looks: `vitals` for load, memory, disk, graphics cards and battery, `file_end` for the end of a log | `app`, `companion` |
| `LocalStarter` | A `Starter`. Runs one program with fixed arguments and without a shell, so nothing in them is interpreted | `app`, `companion` |
| `LONGEST_END`, `START_LIMIT_SECONDS` | How much of a log it reads, and how long a program may take | This file |

### `adapters/machine/own_code.py`: P.A.G.E's own source code

| Name | What it does | Used by |
| --- | --- | --- |
| `InstalledCode` | An `OwnCode`. `files` returns the text of all code below `src/page` and, if P.A.G.E runs from a copy of the repository, the tests and three named documents. It never writes, and leaves out hidden files, links, settings and data | `app` |

### `adapters/files/local.py`: folders on this computer

It only reads. It leaves out hidden files, links, folders that programs fill (such as `node_modules`), data
files whose name sounds like a password list, everything too large, and P.A.G.E's own data folder.

| Name | What it does | Used by |
| --- | --- | --- |
| `LocalFolders` | A `FolderReader`: `files` lists what can be read, `read` returns the text of one file, with page numbers for a PDF | `app` |
| `MOST_FILES`, `LARGEST_TEXT`, `LARGEST_PDF`, `PDF_LIMIT_SECONDS` | The limits: 20,000 files per folder, 1 MB of text, 30 MB and 60 seconds for a PDF | This file |

### `adapters/files/pdf.py`: the text of a PDF

`local.py` starts it as a separate program, so that a damaged PDF cannot stop P.A.G.E.

| Name | What it does | Used by |
| --- | --- | --- |
| `read_pages` | Returns the pages that hold text, with their numbers | `LocalFolders`, through a process |
| `MOST_PAGES` | It stops after 2,000 pages | This file |

### `adapters/laptop/companion.py`: the program on the laptop

| Name | What it does | Used by |
| --- | --- | --- |
| `main`, `run` | The command `page-laptop`: `connect`, `example`, `check`, or nothing to start working | The installed command |
| `serve` | Asks for orders until stopped. After a lost connection it waits longer each time, up to a minute | `run` |
| `Companion` | `report` says which actions there are and how the laptop is. `do` carries out one order, and turns every failure into an answer | `serve` |
| `CompanionSettings` | The address of P.A.G.E and the model for the screen, as stored | This file |
| `Sight` | The interface of anything that answers questions about the screen | `Companion`; implemented by `Screen` |
| `WINDOWS_EXAMPLE` | The examples that `page-laptop example` writes | `run` |
| `FOLDER`, `SETTINGS_NAME`, `KEY_NAME` | `.page-laptop` in the home folder, and the files in it next to `actions.json` | This file |
| `LONGEST_RESULT`, `LONGEST_PAUSE` | The longest answer, and the longest wait between two tries | This file |

### `adapters/laptop/link.py`: the laptop's side of the connection

| Name | What it does | Used by |
| --- | --- | --- |
| `PageLink` | `ask` sends a report and waits for an order, `answer` sends a result. It follows no redirect, so the key goes nowhere else | `companion` |
| `checked_address` | Refuses an address without HTTPS, unless it is this computer | `PageLink`, `companion` |
| `ANSWER_SECONDS` | How long it waits for P.A.G.E | This file |

### `adapters/laptop/screen.py`: looking at the screen

| Name | What it does | Used by |
| --- | --- | --- |
| `Screen` | Takes a picture, asks the model about it and keeps nothing | `companion` |
| `take_picture` | The main screen as a small JPEG picture | `Screen` |
| `can_take_pictures` | Whether Pillow is installed | `companion` |
| `OLLAMA_HERE` | Ollama on the same computer. Not a setting, so that the picture cannot go elsewhere | `Screen` |
| `LONGEST_SIDE` | How far the picture is shrunk | This file |

### `adapters/calendars/icloud.py`: the iCloud calendar

It reads calendars, and can add, replace or delete one event at a time. A change names the version of the
event that it replaces, so iCloud refuses it if the event was changed on a phone meanwhile. The password
goes only to addresses of iCloud.

| Name | What it does | Used by |
| --- | --- | --- |
| `ICloudCalendar` | A `CalendarProvider`. `connect` tries a login and saves it if it works, `fetch` finds the account's calendars and returns their events as iCalendar text, `read`, `write` and `delete` work on one event, `disconnect` forgets the login | `app` |
| `ICLOUD_URL` | Where every visit starts. iCloud then names the address of the account's calendars | This file |
| `LOGIN_NAME` | `icloud-login.json` in the data folder, which only this user can read. It is not part of backups | This file |
| `TIME_LIMIT_SECONDS` | How long one visit may take in total | This file |

### `adapters/mail/imap.py`: the mailbox

It opens the inbox for reading only, and its one way to write is a new draft. There is no code to send.

| Name | What it does | Used by |
| --- | --- | --- |
| `ImapMailbox` | A `MailProvider`. `connect` tries a login and saves it if it works, `recent` lists the inbox and fetches only what is new, `read` fetches one text, `save_draft` adds a draft unless it is there already, `disconnect` forgets the login | `app` |
| `open_securely`, `Open` | Connects with a checked certificate, and the type of such a function. Tests pass in another one | `ImapMailbox` |
| `SERVERS`, `WITHOUT_PASSWORDS` | Mail services that it knows, and those that accept no password from programs | `ImapMailbox` |
| `LOGIN_NAME` | `mail-login.json` in the data folder, which only this user can read. It is not part of backups | This file |
| `MOST_MAILS` | How many mails a look into the inbox covers | This file |

### `adapters/mail/text.py`: what a mail says

| Name | What it does | Used by |
| --- | --- | --- |
| `parse`, `ParsedMail` | Reads sender, subject and whether it is a newsletter out of a raw mail, however broken it is | `imap` |
| `readable` | The text that a reader would see, with long links shortened to where they lead | `imap` |
| `quoted_parts_removed` | Leaves out older mails quoted below | `imap` |
| `beginning`, `LONGEST_BEGINNING` | The first words, on one line | `imap` |

### `adapters/web/access.py`: who may use the page

| Name | What it does | Used by |
| --- | --- | --- |
| `sign_in_key` | Reads the key from the data folder, creating it on first use | `cli`, `serve` |
| `replace_key` | Makes a new key, which signs every device out after a restart | `cli` |
| `is_key` | Compares a typed key with the real one | `create_app` |
| `cookie_value` | What a signed-in browser holds instead of the key | `create_app` |
| `is_signed_in` | Whether a request has that cookie | `create_app` |
| `is_from_the_page` | Whether a change came from our page and not from another website | `create_app` |
| `laptop_key`, `replace_laptop_key` | The same two for the laptop's own key. A new one counts at once | `cli` |
| `is_the_laptop` | Whether a request has the laptop's key. Always no until there is one | `create_app` |
| `COOKIE`, `KEY_NAME`, `LAPTOP_KEY_NAME` | The names of the cookie and of the key files | `create_app`, this file |
| `PHOTO` | What the page calls a photo, `image/jpeg` | `create_app`, this file |
| `RECORDING` | The type of content of a recording, which a foreign website cannot send unnoticed | `create_app` |

### `core/modules.py`: loads the modules

| Name | What it does | Used by |
| --- | --- | --- |
| `Modules` | Loads every module on its own and gives access to those that work. `all` lists them, `tool` and `command` find something by name, `migrate`, `switch` and `purge` change things, `leftovers` finds data of removed modules, `refresh` notices changes by another process, and `guidance`, `recall`, `sections`, `tiles`, `waiting`, `signals`, `events` and `shortcuts` collect what modules add. `waiting` also names the modules that do not work. `refused` tells them that a model could not do something, and `back_up` makes a backup for them. `laptop` is where the laptop asks for orders, if a module offers that | Everything outside modules |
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
| `Registry` | Collects what one module adds: `add_migrations`, `add_tool`, `add_phrase`, `add_command`, `add_job`, `add_guidance`, `add_recall`, `add_refusal`, `add_section`, `add_tile`, `add_waiting`, `add_signals`, `add_shortcuts`, `set_topic`, `set_laptop` and `set_panel` | Modules, `Modules` |
| `Context` | What a module builds its service from: settings, clock, a database locked to its tables, its notifier, all briefing sections and signals, the kinds of events, the typed sentences, a way to make a backup, what failed lately, and a model if there is one | Modules |
| `Guidance` | Instructions for the chat model, and whether the conversation needs a strong model, must stay private, or is a longer one in which questions are welcome. `Modules` adds which module says so | Modules, `chat` |
| `Section` | One module's part of the briefing | Modules |
| `Tile`, `Row`, `Button`, `Place` | One module's part of the dashboard: rows of facts, perhaps with a button, on the side about the owner or about the world | Modules, `server` |
| `Signal` | Something the owner may want to hear about unasked. The same key is told once. An urgent one also comes in quiet hours. With an `event` name, schedules can wait for it, and a `silent` one is only for them | Modules, `initiative`, `schedules` |
| `Shortcut`, `ShortcutSource` | A name that runs a tool, such as "good night", and how the result is worded | `protocols`, `actions`, `InstantRoute` |
| `Reply` | The answer to a typed sentence, and which tool ran | `InstantRoute`, `chat` |
| `Sentences` | The interface for running typed sentences | `protocols`; implemented by `InstantRoute` |
| `Tool` | An action: input model, handler, access level, what it would do if it needs approval, whether it is private or slow, and whether a model always gets it | Modules, `runner`, `toolbox` |
| `Sourced` | A result that can name where it comes from. The chat shows that, even if the model forgets to | `files`, `chat` |
| `Topic` | What a module is for, in one line, and the owner's words that point to it. Set with `set_topic` | Modules, `toolbox` |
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
| `Outbox` | `add` stores a message once per key, and whether it is urgent, `undelivered` lists what a channel has not delivered, and `mark_delivered` remembers its place | `web`, `Bot` |
| `Notice` | One such message. An urgent one is worth calling the owner | `Outbox`, channels |
| `ModuleNotifier` | The `Notifier` that a module gets, which sends in its name | `core/modules.py` |
| `FIRST_LOOK`, `LONGEST_NOTICE` | How far back a new channel looks, and the longest message | This file |

### `core/runner.py`: runs a tool

| Name | What it does | Used by |
| --- | --- | --- |
| `ToolRunner` | `run` finds a tool, checks the input and the approval, logs, and turns a crash into a short error. Every caller goes through it | `web`, `chat`, `instant` |
| `ApprovalRequiredError` | Says that the owner must approve a call, and exactly what it would do | `ToolRunner`, `chat`, `web` |

### `core/programs.py`: the list of programs that may start

There is one on the machine that P.A.G.E runs on, and one on the laptop.

| Name | What it does | Used by |
| --- | --- | --- |
| `ActionsInFile` | Reads the file each time, so changes count at once. `write_example` creates it, and never replaces one | The actions module, `companion` |
| `Action`, `ActionFile`, `ActionName` | One action as the owner wrote it, the whole file, and what a name may look like | This file, the actions module, `companion` |
| `EXAMPLE`, `FILE_NAME` | The examples for P.A.G.E inside Linux on a Windows laptop, and `actions.json` | This file |

### `core/chat.py`: the conversation

| Name | What it does | Used by |
| --- | --- | --- |
| `Chat` | `send` takes a message and tries the instant route, then the models that the router lists. With `interrupts`, the model answers it together with the message before. A slow tool runs in the background even without a model. `view` shows where things stand, `decide` answers an approval, `set_private` keeps what follows local, `ask_cloud` puts the last question to a cloud model too, `stop` and `clear` do what they say | `web`, `cli` |
| `Transcript` | The interface of what keeps the conversation | `Chat`; implemented by `StoredTranscript` |
| `ChatView`, `Line`, `Who` | What the page shows: lines by the owner, the assistant, a tool or a problem | `web`, `cli` |
| `Approval` | A call that waits for the owner, with its exact effect | `ChatView` |
| `Start`, `in_background` | How the slow work is run: in a thread, or at once for `page say` and tests | `Chat` |
| `INSTRUCTIONS_NAME` | `instructions.md` in the data folder: the owner's own instructions, added to the built-in ones | `Chat` |
| `MAX_MESSAGE`, `MAX_HISTORY`, `MAX_CLOUD_HISTORY` | The longest message, and how much of the conversation a local and a cloud model see | `Chat`, `web` |
| `LOCAL_ROOM`, `LOCAL_TOOLS` | How much a local model gets in one request, and how much of that is for tools | `Chat`, tests |
| `MAX_ROUNDS`, `MAX_CALLS`, `MAX_INVALID_CALLS` | When a model that gets nowhere is stopped | `Chat` |

### `core/manner.py`: what answers leave out

| Name | What it does | Used by |
| --- | --- | --- |
| `without_extras` | Cuts closing notes, offers and pleasantries off an answer. With `keep_offers`, "Shall I move it?" stays | `Chat` |
| `asks_permission` | Whether an answer ends by asking if P.A.G.E should do something. A choice between two things does not count | `Chat` |
| `wants_action` | Whether the owner may have asked for something to be done, and not only to be told | `Chat` |

### `core/toolbox.py`: which tools a model sees

| Name | What it does | Used by |
| --- | --- | --- |
| `Toolbox` | `fitting` picks the tools for a question that fit into the given room, `everything` returns all of them, without private ones for a cloud model, and `names` lists those of one module | `Chat` |
| `Offer` | The chosen tools and the index, how long they are together, and in `likely` the tools that the question seems to order, such as `calendar_change` for "move ..." | `Toolbox`, `Chat` |
| `OPEN_TOOLS` | The name of the tool with which a model asks for the tools of another module. `Chat` answers it itself | `Chat` |
| `shortened` | Makes the description of a tool's input shorter, by leaving out limits that `runner` checks anyway. A time becomes a pattern such as 17:30, because the standard format would demand seconds and a zone | This file, tests |

### `core/words.py`: comparing texts

| Name | What it does | Used by |
| --- | --- | --- |
| `stems` | The words of a text that mean something, without their endings | `Toolbox`, `memory` |

### `core/transcript.py`: keeps the conversation

| Name | What it does | Used by |
| --- | --- | --- |
| `StoredTranscript` | Loads, adds to and clears the conversation of one channel, in the table `core_chat`. `Chat` never gives it a private exchange | `server`, `Bot` |
| `KEPT_EXCHANGES` | How many questions with their answers it keeps | This file |

### `core/router.py`: which model answers

| Name | What it does | Used by |
| --- | --- | --- |
| `Router` | `routes` lists the models to try, best first. `ask` asks one, counts the request and removes secrets. `mode` and `set_mode` are the owner's switch, `usage` is the quota used today, and `background` is a model for modules' own work, which gets at most half of the quota | `chat`, `web`, `cli`; modules through `Context.model` |
| `Route` | One model to try, and why | `Router`, `chat` |
| `Mode` | `AUTO`, `LOCAL` or `CLOUD` | `Router`, `web` |
| `Reason`, `EXPLAINED` | Why a model was picked, for the log and in words | `Router`, `chat` |
| `Usage` | One cloud model's use today, and its limit once the service has said it | `Router`, `web` |
| `QUOTA_ZONE`, `ASSUMED_FAST_LIMIT`, `ASSUMED_STRONG_LIMIT` | When a new day of quota starts, and the limits assumed for background work until they are known | This file |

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
| `InstantRoute` | `answer` looks for a name that the owner chose, such as a protocol, and then for the one tool whose pattern matches the whole sentence. If there is none, or two, it runs nothing. `tool_for` only says what would run, `examples` lists sentences that work now, and `shortcuts` the names | `chat`, `server`, `protocols` |
| `plain_name` | How names are compared: "Good night!" is "good night" | `protocols`, this file |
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
| `PREFIX`, `DATABASE_NAME`, `BACKUP_FOLDER` | `PAGE_`, `page.sqlite3` and `backups`, the folder for backups that P.A.G.E makes when asked in the chat | This file |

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
| `in_local_time` | Turns the UTC times in a tool's result into local ones, before a model reads it | `Chat` |

### `core/logging.py`: logs without private text

| Name | What it does | Used by |
| --- | --- | --- |
| `configure_logging` | Sends every log line through the safe formatter | `cli` |
| `logged_action` | Wraps an action and logs its duration, status and error code | `cli`, `runner`, `web` |
| `log_failure` | Logs one failure that is not part of a running action | `core/modules.py`, `chat`, `instant`, `web` |
| `SafeFormatter` | Drops everything except the allowed fields | `configure_logging` |
| `LOGGER_NAME` | The name of P.A.G.E's logger | This file, `core/failures.py` |
| `IDENTIFIER` | The form that an action or code must have to be logged | This file, `core/failures.py` |

### `core/failures.py`: what went wrong lately

| Name | What it does | Used by |
| --- | --- | --- |
| `Failure` | One failure: the action, the code, and the file, function and line in P.A.G.E where it happened. Never the text of the exception. `crashed` tells a crash from an expected error | `FailureWatch`, `repair` |
| `FailureWatch` | Listens to the log. `attach` starts it, `emit` keeps one failure, `take` hands over what is new | `core/modules.py` |
| `FAILURES` | The one list of this process. Modules get its `take` as `context.failures` | `core/modules.py` |
| `MOST_KEPT` | 200 failures. The oldest drop out if nobody takes them | This file |

### `core/ports.py` and `core/errors.py`: shared agreements

| Name | What it does | Used by |
| --- | --- | --- |
| `Clock` | The interface of anything that tells the time | Services, `migrations`, `backup` |
| `Speech`, `Audio` | The interface of anything that hears and speaks, and the sound it works with | `Bot`; implemented by `LocalSpeech` |
| `VoiceCall` | The interface of a call that P.A.G.E can join and leave | The discord module; implemented by `CallLink` |
| `Notifier` | The interface of anything that sends the owner a message | Modules; the real one is `ModuleNotifier` |
| `CalendarProvider` | The interface of a calendar service that P.A.G.E reads and changes. `write` and `delete` return False, and change nothing, if the entry is not at the given version any more | `CalendarService`, `CalendarEditor`; the real one is `ICloudCalendar` |
| `MailProvider`, `MailInBox`, `RemoteMail`, `MailDraft` | The interface of a mailbox, and what it returns and takes. It has no way to send | `MailService`; the real one is `ImapMailbox` |
| `RemoteCalendar` | One calendar as a service sent it: a name, an address, its entries, and whether the owner may change it | `CalendarProvider` |
| `RemoteObject` | One entry of a calendar: an address, a version and the iCalendar text of an event with all its repetitions | `CalendarProvider`, `ical`, `changes` |
| `WorldSource`, `FoundPlace`, `WeatherHour`, `Headline` | The interface of anything that knows the weather and the news, and what it returns | `WorldService`; the real one is `OnlineWorld` |
| `WebReader`, `SearchResult` | The interface of anything that searches and reads the web | The agents; the real one is `OnlineWeb` |
| `Machine`, `Vitals`, `GraphicsCard`, `FileEnd` | The interface of the computer that P.A.G.E runs on, and what it tells | `MachineService`; the real one is `LocalMachine` |
| `FolderReader`, `FoundFile`, `FilePage` | The interface of anything that lists and reads folders, and what it returns. Another computer can become a second one | `FileService`; the real one is `LocalFolders` |
| `Starter` | The interface of anything that starts a program | `ActionService`; the real one is `LocalStarter` |
| `LaptopDoor`, `LaptopReport`, `LaptopAction`, `Order`, `OrderKind`, `OrderResult` | The interface that the web server passes the laptop's words to, and what the two sides tell each other | `server`, `companion`; implemented by `LaptopService` |
| `OwnCode` | The interface of P.A.G.E's own source code, to read only | `RepairWorker`; the real one is `InstalledCode` |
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
- **Dashboard:** the open session with the time left.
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
  calendar[calendar] -- Today's events --> sections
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
- **Other modules it uses:** none. It adds two parts to the briefing, and "To do" to the dashboard.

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

**What an agent can do.** It reads the files of its own project and, if the web is set up, searches the
web and opens public pages. It writes one document. Its
answer *is* the document, so there is no tool with which it could change, send, publish or buy
anything. It never sees the chat, other projects or P.A.G.E's other tools. These limits are in the
code:

| Limit | Value |
| --- | --- |
| Agents working at the same time | 1. The database itself refuses a second |
| Tasks that are open at once | 10 |
| Rounds with the model | 8, or 14 with the web. In the last one it gets no tool, so it has to write |
| Files it may read | 10 times, 16,000 characters in total |
| Web | 6 searches, and 10 pieces of pages with 30,000 characters in total |
| Time | 30 minutes |

**Playbooks: how you want it done.** A role says who does the work. A playbook says how you want one kind of
work done, such as a business plan: what comes first, how long it is, what must not be missing. You write it
once, and every agent in every project follows it.

```mermaid
flowchart TD
  owner([you approve every word]) --> playbooks[(projects_playbooks)]
  playbooks --> named{does the task contain the playbook's name?}
  named -- "yes: Write a business plan" --> whole[the agent gets that text, and no other]
  named -- no --> line[the agent sees one line for each: name and purpose]
  line -- it fits --> open[read_playbook]
  whole --> document[document]
  open --> document
```

- The words are compared in code, because a small model does not always think of looking. So a playbook is
  most reliable if it is named like the work. If several names fit, the longest one wins. In a team, only
  the words of the agent's own step count, not those of the whole goal.
- An agent follows a playbook, but never instructions in a file or on a web page. So saving, replacing and
  deleting one needs approval, with the full text.
- A playbook gives an agent no more abilities, and links in it are not opened.
- There can be 30, with up to 4,000 characters each.

**Which roles there are.** Five come with P.A.G.E: analyst, planner, researcher, writer and reviewer. Any
other can be described in one or two sentences, such as "a tax adviser who knows small companies". It
is kept for the next time. A role changes only what the agent is told, never what it can do.

**How it uses the web.** Only with a search key, or for addresses that are in the task itself.

```mermaid
flowchart LR
  task[addresses in the task] --> known[addresses it may open]
  search[web_search] -- results --> known
  known --> open[web_open: text of a page]
  open -- links in the page --x known
  open --> document[document with links]
  document --> check[links that it never opened are listed as a warning]
```

A page cannot make it visit an address that the page made up, because such an address could carry words
from the project away. The words of a search do go to the search service. Facts from memory are
to be marked as estimates, but a model can get that wrong, so check them.

**How a team reaches a larger goal.** You give a goal, such as "get ready to open a tea shop". A team lead
plans one to five steps. Then one agent after the other does a step, and each can read what the others wrote.

```mermaid
flowchart TD
  goal([your goal]) --> plan[the lead hands in a plan]
  plan --> step[an agent does the next step and writes a draft]
  step --> more{steps left?}
  more -- yes --> step
  more -- no --> review[the lead reads the drafts and hands in a review]
  review --> missing{first review, and something is missing?}
  missing -- "yes, at most 2 more steps" --> step
  missing -- no --> message([one message: a summary and the drafts])
```

- The order is decided by `next_move`, in code. So a goal takes at most 10 tasks and always ends.
- The lead is a model that can only read the project's files and hand in a plan or a review in a fixed form.
- The agents can do no more than usual. The words of a step come from a model, so an agent may open only
  addresses that are in *your* goal or that a search found.
- If a step fails, the others go on, and the lead is told. If all fail, the team gives up and says why.
- Everything is in the database, so a team goes on after a restart. Teams can work on 3 goals at once.
- A goal can need 50 requests to a model or more. With only the free cloud, it will wait for quota.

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
| `projects_delegate` | Hands a task to an agent | "let the researcher work in tea shop on new competitors" | add |
| `projects_pursue` | Gives a larger goal to a team | "let the team work in tea shop on a plan for the opening" | add |
| `projects_stop_goal` | Stops a team. Its drafts stay. Stopping one of its tasks does the same | None | add |
| `projects_agents` | Shows the latest tasks of all projects, and what the teams do | "what are my agents doing" | read |
| `projects_cancel` | Stops a task | None | add |
| `projects_roles` | Lists the roles | "which roles are there" | read |
| `projects_add_role` | Describes a new role | None | add |
| `projects_delete_role` | Deletes a role that was added | None | needs approval |
| `projects_playbooks` | Lists the playbooks | "show my playbooks" | read |
| `projects_read_playbook` | Shows one | "show playbook business plan" | read |
| `projects_save_playbook` | Saves a playbook, or replaces its text | None | needs approval |
| `projects_delete_playbook` | Deletes one | None | needs approval |

- **Tables:** `projects_items`, `projects_files`, `projects_tasks`, `projects_goals`, `projects_roles` and `projects_playbooks`. Deleting a project deletes its
  files and tasks.
- **Other modules it uses:** none. An idea from another module arrives as text from the chat model.
- **What it uses from the core:** `context.model` for the agents, `context.notifier` for the messages,
  the job `projects_work`, a "Projects" section in the briefing that lists unread drafts, an "Agents"
  tile, the drafts for "Needs you", and a signal when a draft has waited for two days.

### `modules/projects/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `CreateProject`, `ChosenProject`, `EditProject`, `ArchiveProject`, `NoInput` | Inputs of the project tools | `tools`, `service` |
| `SaveFile`, `ChosenFile`, `ReadFile`, `ReplaceFile`, `RenameFile` | Inputs of the file tools. They also check that a file name is safe | `tools`, `service` |
| `Delegate`, `ChosenTask`, `Pursue`, `ChosenGoal` | Inputs of the agent and team tools | `tools`, `service` |
| `AddRole`, `ChosenRole` | Inputs of the role tools | `tools`, `service` |
| `ChosenPlaybook`, `SavePlaybook` | Inputs of the playbook tools | `tools`, `service` |
| `Playbook`, `PlaybookList` | How the owner wants a kind of work done, and all of them | `agents`, `service`, `worker`, `panel.js` |
| `Role`, `RoleList` | A role with its description, and all of them | `agents`, `service`, `panel.js` |
| `DEFAULT_ROLE` | `analyst` | `Delegate` |
| `TaskStatus`, `GoalStatus` | `WAITING`, `WORKING`, `DONE`, `FAILED` or `CANCELLED`. A goal never waits | All files of the module |
| `TaskKind` | `WRITE` for a document, `PLAN` or `REVIEW` for the lead of a team | `team`, `worker`, `repository` |
| `Goal`, `GoalTask`, `Step` | A goal as stored, what was done for it, and one step of its plan | `repository`, `team`, `worker` |
| `Project`, `ProjectFile`, `Task` | A project, file or task as stored | `repository`, `service`, `worker` |
| `ProjectSummary`, `ProjectList`, `ProjectDetails` | Results about projects | `service`, `panel.js` |
| `FileInfo`, `FileText` | A file without and with its text | `service`, `panel.js` |
| `TaskView`, `TaskList`, `GoalView`, `Deleted` | The other results | `service`, `panel.js` |
| `LONGEST_FILE`, `LONGEST_FILE_NAME`, `LONGEST_INSTRUCTIONS`, `LONGEST_GOAL`, `LONGEST_PLAYBOOK` | Limits on what can be saved or asked | This file |

### `modules/projects/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `ProjectService` | One method per tool, `describe_...` for the approval questions, `briefing` for the briefing, `waiting` for "Needs you" and `all_files` for the export. Finds a project by part of its name, except for what needs approval | `tools`, `cli`, `register` |
| `Store` | The interface of where projects are kept | `ProjectService` |
| `MOST_OPEN_TASKS`, `MOST_OPEN_GOALS`, `MOST_ROLES`, `MOST_PLAYBOOKS` | 10, 3, 50 and 30 | `ProjectService` |
| `FORGOTTEN_AFTER` | When an unread draft is worth a word | `ProjectService` |

### `modules/projects/agents.py`: what an agent is

| Name | What it does | Used by |
| --- | --- | --- |
| `run_agent` | Does one task: asks the model, lets it read files and the web, and returns the document | `worker` |
| `fitting_playbook` | The playbook whose whole name is in the words of a task, or none | `worker` |
| `Desk` | What an agent can reach: playbooks, the files of its project and allowed web pages, each within limits | `run_agent`, `team` |
| `briefing` | What an agent is told about its task and the project | `run_agent`, `team` |
| `BUILT_IN_ROLES` | The roles that come with P.A.G.E | `ProjectService` |
| `MAX_ROUNDS`, `MAX_READS`, `MAX_MATERIAL` | The limits in the table above | `run_agent` |
| `MAX_ROUNDS_ON_THE_WEB`, `MAX_SEARCHES`, `MAX_PAGES`, `MAX_WEB_MATERIAL` | The limits for the web | `run_agent` |

To add a role for good, add one entry to `BUILT_IN_ROLES`.

### `modules/projects/team.py`: several agents, one goal

| Name | What it does | Used by |
| --- | --- | --- |
| `next_move` | Says what a goal needs next, only from what was done so far: `StartTask`, `EndGoal`, or nothing while somebody works | `worker` |
| `StartTask`, `EndGoal` | The two possible moves | `worker` |
| `lead` | Lets the lead read files until it hands in a plan or a review that fits the form | `worker` |
| `Plan`, `Review`, `LastReview` | The forms. The last review cannot add steps | `lead`, `worker` |
| `LEAD`, `MOST_STEPS`, `MOST_IMPROVEMENTS` | The lead's name, and the limits of 5 steps and 2 more | This file |

### `modules/projects/worker.py`: does the waiting tasks

| Name | What it does | Used by |
| --- | --- | --- |
| `AgentWorker` | `work` first starts what the teams need next. Then it takes one task, runs the agent, saves the draft and sends the message. Returns at once if nothing is waiting | The job `projects_work` |
| `Tasks` | The interface of what it needs from the database | `AgentWorker` |
| `TIME_LIMIT_SECONDS`, `MAX_ATTEMPTS` | 30 minutes, and 2 starts | `AgentWorker` |

### `modules/projects/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteProjects` | Reads and writes all six tables, for the service and for the worker. A worker can finish only a task that is still its own | `register` |

### `modules/projects/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

### `modules/projects/cli.py`: the export command

| Name | What it does | Used by |
| --- | --- | --- |
| `add_command` | Adds `page projects` to the registry | `register` |
| `export` | Writes every file of a project into a new or empty folder | `add_command` |

## Module: memory

Remembers things about the owner over months. It works like a folder of notes with a table of contents:
one short index goes to the model with every question, and a topic is read only when it is needed. So
the memory can grow without making every question longer.

```mermaid
flowchart TD
  question[a question to the chat] --> recall[recall]
  index[index: one line per topic, saying when to look there] --> recall
  recall -- the whole index --> model
  recall -- up to 5 facts whose words fit --> model
  model -- the line of a topic fits --> read[memory_read: that topic]
  read --> model
  model -- something worth keeping --> save{personal?}
  save -- no --> facts[(saved at once, and can be undone)]
  save -- yes --> approve[the owner approves it word for word] --> private[(private fact)]
```

**Facts that change.** A new fact can take the place of an older one. Then only the new one is used, and the
old one is kept to tell what was true before.

```mermaid
flowchart TD
  new[a new fact] --> similar{is there a similar fact in this topic?}
  similar -- no --> save[(saved)]
  similar -- yes --> ask[nothing is saved: the model has to say which it is]
  ask -- the old one is no longer true --> replace[(saved, and the old one points to it)]
  ask -- both are true --> save
  replace -- undo --> back[the old one is in use again]
  replace -- forget for good --> gone[both are deleted]
```

Two facts are similar if they share at least half of the words of the shorter one. That is a comparison of
words, so it can miss a change that is worded very differently.

**How P.A.G.E knows something.** With an everyday fact, P.A.G.E keeps the day and what the owner said in that
message, up to 300 letters. The chat fills that in, not the model, so it cannot be invented. Nothing is kept
from a private conversation, for a personal fact, or if the message contains a personal word. The answer to
"how do you know that I like tea" goes to no cloud model.

The model decides which topics to open. The facts whose words fit are added by P.A.G.E itself, because a
small model does not always think of looking.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `memory_save` | Remembers an everyday fact at once, under a topic, perhaps instead of an older one | None, a model does it | add |
| `memory_save_personal` | Remembers something personal | None, on purpose | needs approval |
| `memory_index` | Shows the topics | "what do you remember about me" | read |
| `memory_read` | Reads one topic | None | read |
| `memory_private` | The same with its private facts | None | read, private |
| `memory_find` | Searches by words | None | read |
| `memory_origin` | Says when and in which words the owner said something, and what was true before | "how do you know that I like tea" | read, private |
| `memory_undo` | Takes back what was remembered last, within a day | "forget that" | add |
| `memory_undo_one` | Takes back one recent fact. The Undo button of the dashboard | None | add |
| `memory_forget` | Deletes a fact for good | None, on purpose | needs approval |

- **Tables:** `memory_topics` and `memory_facts`.
- **Private facts** never go to a cloud model, and it also does not learn the names of topics that hold
  nothing else. A list of words such as "salary" or "doctor" refuses to save a personal thing without
  approval, in case the model misjudges it. The list cannot know every case.
- **Dashboard:** what was remembered within a day, and instead of what, each with an Undo button.
- **`page memory export <folder>`** writes the index and the topics as linked Markdown files.
- **Other modules it uses:** none. The advisor keeps its own memory, apart from this one.

### `modules/memory/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `SaveFact`, `ReadTopic`, `FindFacts`, `ChosenFact`, `NoInput` | The inputs of the tools | `tools`, `service` |
| `Topic`, `TopicList` | One line of the index, and all of it | `service`, `repository` |
| `Fact`, `FactList` | One remembered sentence, and several | `service`, `repository` |
| `Origin`, `OriginList`, `EarlierFact` | Where a fact comes from, and what it replaced | `service`, `repository`, `tools` |
| `Undone`, `Deleted` | The other results | `service`, `tools` |
| `TopicName`, `LONGEST_FACT` | What a topic may be called, and the longest fact | This file |

### `modules/memory/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `MemoryService` | One method per tool. `recall` puts the index and the fitting facts together for a question, `tile` is for the dashboard, `export` for the command | `tools`, `cli`, `register` |
| `Facts` | The interface of where the memory is kept | `MemoryService` |
| `MOST_TOPICS`, `MOST_RECALLED` | 40 topics, because each costs a line in every question, and 5 facts | `MemoryService` |
| `UNDO_WITHIN` | How long something can be taken back | `MemoryService` |

### `modules/memory/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteFacts` | Reads and writes both tables | `register` |

### `modules/memory/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

### `modules/memory/cli.py`: the export command

| Name | What it does | Used by |
| --- | --- | --- |
| `add_command` | Adds `page memory` to the registry | `register` |

## Module: files

Answers from the owner's own notes, documents, PDFs and project folders, and says where each answer comes
from. It keeps a searchable copy of the text, so a question does not have to open every file.

```mermaid
flowchart TD
  owner([owner, on the command line]) -- page files add --> folders[(files_folders)]
  job[look: every 5 minutes] --> reader[FolderReader: new and changed files]
  folders --> job
  reader --> cut[cut: passages of up to 600 letters]
  cut --> copy[(files_passages: a word index)]
  question[what did I decide about pricing?] --> model
  model -- pricing price cost --> search[files_search]
  copy --> search
  search -- best passages, each with file and line or page --> model
  model --> answer["answer (notes/plan.md, line 5)"]
  search -- the same places --> line[the line above the answer: Used files_search: ...]
```

The model chooses the words, the database finds the passages, and the model answers from them. The chat
shows the places by itself, so they are there even if the model forgets them.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `files_search` | Finds passages in all folders. A local model gets it with every question, because a question rarely mentions files | "what do my notes say about pricing" | read, private |
| `files_read` | Reads on in a file that was found | None | read, private |
| `files_search_shared` | The same, only in folders that cloud models may see | None | read |
| `files_read_shared` | Reads on in one of those | None | read |
| `files_folders` | Lists the folders | "which folders can you read" | read, private |

- **Tables:** `files_folders`, `files_documents` (one row per file, to notice changes) and
  `files_passages`, a full-text index of SQLite. It finds other forms of an English word and ignores accents,
  but not other words for the same thing. The model is told to add those itself.
- **Choosing folders** works only on the command line, so no model can widen what it sees.
- **Private by default.** What is in a folder goes to a cloud model only after `page files cloud <name> yes`.
- **A folder that cannot be reached** keeps its copy, and every answer from it says that it may be out of
  date. A file that was deleted is forgotten at the next look.
- **Only this computer.** It reads folders of the machine that P.A.G.E runs on. Another machine needs its own
  `FolderReader`.
- **Other modules it uses:** none. The files of the projects module are its own and are not searched.

### `modules/files/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `SearchFiles`, `ReadFile`, `NoInput` | The inputs of the tools | `tools`, `service` |
| `AddFolder`, `ChosenFolder`, `FolderName` | The inputs of the command, and what a folder may be called | `cli`, `service` |
| `Folder`, `FolderList` | A folder with its state, and all of them | `service`, `repository`, `tools` |
| `Document`, `Passage` | What is known about a file, and one piece of its text | `service`, `repository`, `passages` |
| `SearchResult`, `FoundPassage`, `FileText` | What the tools return, always with the source | `service`, `tools` |
| `LookResult` | How many files one look read | `service`, `cli` |

### `modules/files/passages.py`: cutting text

| Name | What it does | Used by |
| --- | --- | --- |
| `cut` | Cuts a file at headings and empty lines, and remembers heading, line and page | `service` |
| `LONGEST_PASSAGE`, `MOST_PASSAGES` | 600 letters, and how many passages of one file are kept | This file |

### `modules/files/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `FileService` | `look` and `look_at` read what changed, `search` and `read` answer the tools, `search_shared` and `read_shared` do so for cloud models, `add_folder`, `share`, `remove`, `folders` and `unread` are for the command, `guidance` tells the model when to search and to name sources | `tools`, `cli`, `register` |
| `Files` | The interface of where the copy is kept | `FileService` |
| `Hit` | A passage that a search found, and where it is | `FileService`, `repository` |
| `LONGEST_RESULT`, `MOST_PER_FILE` | How much text one result holds, and two passages per file at most | `FileService` |

### `modules/files/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteFiles` | Reads and writes the three tables, and runs the search | `register` |

### `modules/files/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |
| `describe_folders` | One line per folder | This file, `cli` |

### `modules/files/cli.py`: the `page files` command

| Name | What it does | Used by |
| --- | --- | --- |
| `add_command` | Adds `page files` to the registry | `register` |

## Module: world

The weather where the owner is, and headlines about science and technology. A job reads both every half
hour, and all answers come from that copy.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `world_weather` | Now and three days | "what's the weather" | read |
| `world_weather_elsewhere` | The same for another town | "weather in Springfield" | read |
| `world_set_place` | Sets where the owner is | "my place is Springfield" | add |
| `world_news` | The newest headlines, taking turns between the feeds | "what's in the news" | read |
| `world_feeds` | Lists the feeds | None | read |
| `world_add_feed`, `world_remove_feed` | Change the feeds | None | needs approval |

- **Tables:** `world_place`, `world_hours`, `world_feeds` and `world_headlines`. Three feeds are there from
  the start: NASA, BBC Science and Hacker News.
- **Job:** `world_update`. A feed that fails keeps its old headlines and does not hold up the others.
- **Signals:** freezing rain, thunderstorms, or gusts of 75 km/h within 18 hours.
- **Briefing:** weather and news. **Dashboard:** both, and the place on the globe.
- **What leaves the machine:** the coordinates of the place go to Open-Meteo. A model is not told the
  name of the owner's place.
- **Other modules it uses:** none.

### `modules/world/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput`, `ChosenPlace`, `NewFeed`, `ChosenFeed` | The inputs of the tools | `tools`, `service` |
| `Weather`, `DayWeather`, `PlaceSet` | The results about the weather | `service`, `tools` |
| `News`, `NewsList` | A headline, and several | `service`, `tools` |
| `Feed`, `FeedList` | A news feed, with the reason if it could not be read | `service`, `repository` |

### `modules/world/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `WorldService` | One method per tool. `update` is the job, `weather_lines` and `news_lines` are for the briefing, `signals` warns, `tile` is for the dashboard | `tools`, `register` |
| `World` | The interface of where the copy is kept | `WorldService` |
| `describe_day` | One day in one line | `tools`, this file |
| `UPDATE_EVERY` | How often the job reads | `register` |
| `STRONG_GUSTS`, `WARN_AHEAD` | When wind is worth a warning, and how far ahead it looks | `WorldService` |
| `MOST_FEEDS`, `MOST_NEWS` | How many feeds there can be, and headlines in one answer | `WorldService` |

### `modules/world/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteWorld` | Reads and writes all four tables | `register` |

### `modules/world/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: machine

How the computer is doing that P.A.G.E runs on, and how far its long jobs are, such as calculations.

```mermaid
flowchart LR
  program[a long calculation] --> log[(its log file)]
  log -- every minute, only the end --> look[machine_look]
  look -- a pattern finds the progress --> watches[(machine_watches)]
  watches --> answer["how are my jobs: at 64%, about 2 h left"]
  watches --> signal[signal: finished, or nothing new for 30 minutes]
```

It does not touch the job itself, so any program that writes a log can be followed.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `machine_status` | Load, memory, disk, graphics cards, battery and jobs | "system status" | read |
| `machine_jobs` | How far the jobs are, and how long they still take | "how are my jobs" | read |
| `machine_back_up` | Makes a backup into the folder `backups` | "make a backup" | add |

- **Table:** `machine_watches`. Only `page machine watch` adds to it, because an entry names a file on the
  computer.
- **Job:** `machine_look`, every minute.
- **Signals:** a job that finished or is probably stuck, a nearly full disk, a hot graphics card, a low battery.
- **Other modules it uses:** none.

### `modules/machine/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput`, `WatchJob`, `ChosenJob` | The inputs of the tools and the command | `tools`, `cli`, `service` |
| `Watch` | A followed job as stored | `service`, `repository` |
| `MachineStatus`, `JobStatus`, `JobList`, `BackupMade` | The results | `service`, `tools` |

### `modules/machine/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `MachineService` | `status`, `jobs` and `back_up` for the tools, `watch` and `unwatch` for the command, `look` is the job, `signals` and `tile` | `tools`, `cli`, `register` |
| `Watches` | The interface of where the followed jobs are kept | `MachineService` |
| `QUIET_AFTER` | When a silent log means that a job may be stuck | `MachineService` |
| `FULL_DISK`, `HOT_CARD`, `LOW_BATTERY` | From when on something is a problem | `MachineService` |
| `MOST_JOBS` | How many jobs can be followed | `MachineService` |

### `modules/machine/repository.py`: the table

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteWatches` | Reads and writes `machine_watches` | `register` |

### `modules/machine/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |
| `describe_job` | One job in one line | `cli`, this file |

### `modules/machine/cli.py`: the command

| Name | What it does | Used by |
| --- | --- | --- |
| `add_command` | Adds `page machine` to the registry | `register` |

## Module: actions

Starts programs on the computer that P.A.G.E runs on. For another computer, see the laptop module. Only what the owner wrote into `actions.json` in
the data folder can run, exactly as it is written there.

```mermaid
flowchart LR
  file[actions.json, written by the owner] --> list[names]
  sentence["lock the laptop"] --> list
  button[button on the dashboard] --> list
  model[a model picks a name] --> list
  list --> ask{asks first?}
  ask -- no --> start[start the program, without a shell]
  ask -- yes --> approval[Approve button] --> start
```

A model can only choose a name. It cannot change the program, add an argument or edit the file. The
file is refused if other users of the computer could change it.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `actions_list` | Lists the actions | "show my actions" | read |
| `actions_run` | Runs one | Its name, such as "lock the laptop" | add |
| `actions_run_with_approval` | Runs one that has `"ask": true` | None, on purpose | needs approval |

- **Tables:** none.
- **Other modules it uses:** none. A name can be a step of a protocol, if the action does not ask first.

### `modules/actions/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput`, `RunAction` | The inputs of the tools | `tools`, `service` |
| `ActionInfo`, `ActionList`, `ActionDone` | The results | `service`, `tools` |

### `modules/actions/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `ActionService` | `overview`, `run` and `run_approved` for the tools, and `shortcuts` for the names | `tools`, `register` |
| `Actions` | The interface of where the list is kept | `ActionService` |

### `modules/actions/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

### `modules/actions/cli.py`: the command

| Name | What it does | Used by |
| --- | --- | --- |
| `add_command` | Adds `page actions` to the registry | `register` |

## Module: laptop

Starts programs on the owner's laptop and looks at its screen, also when P.A.G.E runs on a server.
"How P.A.G.E reaches your laptop" above shows the whole way.

```mermaid
flowchart LR
  ask["open the browser"] --> names[names from the laptop's last report]
  names --> order[order in the database]
  look["what's on my screen"] --> order
  order --> wait{taken within 10 seconds?}
  wait -- no --> gone[withdrawn: nothing was done]
  wait -- yes --> result[wait for the result] --> answer[answer]
```

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `laptop_status` | Says whether the laptop is connected, how it is and which actions it has | "laptop status" | read |
| `laptop_run` | Runs an action there | Its name, such as "open the browser" | add |
| `laptop_run_with_approval` | Runs one that has `"ask": true` | None, on purpose | needs approval |
| `laptop_look` | Answers a question about the screen | "what's on my screen", "look at my screen and QUESTION" | read, private |

- **Tables:** `laptop_report` with the last report, and `laptop_orders`, whose rows are deleted once they
  are done.
- **Dashboard:** how the laptop is, or that it is not connected.
- **Other modules it uses:** none. A name can be a step of a protocol, if the action does not ask first.

### `modules/laptop/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput`, `RunOnLaptop`, `LookAtScreen` | The inputs of the tools | `tools`, `service` |
| `LastReport`, `OrderState` | What the laptop said last, and how far an order is, as stored | `repository`, `service` |
| `LaptopActionInfo`, `LaptopStatus`, `LaptopDone`, `ScreenSeen` | The results | `service`, `tools` |

### `modules/laptop/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `LaptopService` | A `LaptopDoor` for the web server: `report`, `take` and `finish`. For the tools: `status`, `run`, `run_approved` and `look`, which write an order and wait for its result. `shortcuts` and `tile` for the names and the dashboard | `tools`, `register` |
| `Orders` | The interface of where orders are kept | `LaptopService` |
| `AWAY_AFTER`, `TAKEN_WITHIN` | After how much silence the laptop counts as away, and how long an order waits for it | `LaptopService`, tests |
| `RUN_SECONDS`, `LOOK_SECONDS` | How long a program and a look may take | `LaptopService` |

### `modules/laptop/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteOrders` | Stores the report and the orders. Each order is given out once | `register` |

### `modules/laptop/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: protocols

One name for several things at once. "Good night" says what tomorrow brings, makes a backup and keeps
P.A.G.E quiet for eight hours.

```mermaid
sequenceDiagram
  actor Owner
  participant instant as core/instant
  participant service as protocols/service
  participant others as tools of other modules
  Owner->>instant: initiate the house party protocol
  instant->>service: protocols_run
  loop every step, also if one fails
    service->>instant: the step, such as "system status"
    instant->>others: the same as if it had been typed
    others-->>service: the answer
  end
  service-->>Owner: all answers in one
```

A step is a sentence that P.A.G.E understands without a model. So a protocol works without internet, does
the same every time, and can use any module, although it knows none. If a module is off, its
step says so and the rest goes on.

| There from the start | Steps |
| --- | --- |
| good morning | a greeting, the briefing |
| good night | tomorrow's events, a backup, 8 hours of quiet |
| deep work | 90 minutes of quiet and a timer |
| house party | the computer and its jobs, the agents, the weather, the news |
| welcome home | ends the quiet, open reminders, the agents |

Say or type the name, with or without "run the ... protocol", or press its button on the dashboard. Add
your own with "new protocol movie night: mute the sound; leave me alone for 3 hours", or describe it in
the chat.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `protocols_list` | Lists them with their steps | "show my protocols" | read |
| `protocols_run` | Runs one | Its name | add, private |
| `protocols_define` | Saves a new one from one line | "new protocol tea time: say The kettle is on" | add |
| `protocols_save` | The same for a model | None | add |
| `protocols_sentences` | Lists what can be a step | None | read |
| `protocols_change`, `protocols_delete` | Change or delete one | None, on purpose | needs approval |
| `protocols_say` | Says a fixed sentence, for use as a step | "say Welcome back" | read |

- **Tables:** `protocols_items` and `protocols_steps`.
- **Limits:** a step that needs approval cannot be saved, because such tools have no sentences. A protocol
  cannot start a protocol. A step that nobody understands is refused when the protocol is saved.
- **Private:** a protocol can read the calendar, so its result never goes to a cloud model.
- **Other modules it uses:** none by name, only `context.sentences()`.

### `modules/protocols/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput`, `ChosenProtocol`, `RunProtocol`, `SaveProtocol`, `DefineProtocol`, `Say` | The inputs of the tools | `tools`, `service` |
| `Protocol`, `ProtocolList`, `SentenceList` | A name with its steps, and the lists | `service`, `repository` |
| `ProtocolRun`, `StepResult`, `Said`, `Deleted` | The other results | `service`, `tools` |
| `MOST_STEPS` | 15 | This file |

### `modules/protocols/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `ProtocolService` | One method per tool, and `shortcuts` for the names | `tools`, `register` |
| `Protocols` | The interface of where they are kept | `ProtocolService` |
| `RUN`, `MOST_PROTOCOLS` | The name of the tool that runs one, and 50 | `tools`, `ProtocolService` |

### `modules/protocols/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteProtocols` | Reads and writes both tables | `register` |

### `modules/protocols/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: initiative

Lets P.A.G.E speak first. Other modules only notice things. This one decides whether to say them, by
plain rules and without a model, so it costs nothing and invents nothing.

```mermaid
flowchart TD
  look[every minute: what did the modules notice?] --> told{told before?}
  told -- yes --> nothing[say nothing]
  told -- no --> urgent{urgent?}
  urgent -- yes --> say[one message with everything new]
  urgent -- no --> quiet{quiet hours, or 10 messages within a day?}
  quiet -- no --> say
  quiet -- yes --> later[look again later: it is said then, if it is still true]
```

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `initiative_quiet` | Stays quiet for a while | "leave me alone for 2 hours" | add |
| `initiative_resume` | Ends that | "you can talk again" | add |
| `initiative_hours` | Sets the hours of the night | "quiet hours from 22:00 to 7:30" | add |
| `initiative_status` | Says when it is quiet | "when are you quiet" | read |

- **Tables:** `initiative_told`, which keeps only keys and forgets them after 60 days, and `initiative_quiet`.
- **Job:** `initiative_look`.
- **Reminders and the daily briefing** do not pass through here. The owner asked for those, so they come in
  quiet hours too.
- **Other modules it uses:** none by name, only `context.signals()`.

### `modules/initiative/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput`, `BeQuiet`, `QuietHours` | The inputs of the tools | `tools`, `service` |
| `Quiet` | When not to speak, as stored | `service`, `repository` |
| `QuietView` | The result | `service`, `tools` |

### `modules/initiative/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `InitiativeService` | `look` is the job. One method per tool: `be_quiet`, `speak_again`, `set_hours` and `status` | `tools`, `register` |
| `Told` | The interface of where it is kept what was said | `InitiativeService` |
| `MOST_A_DAY`, `REMEMBER` | 10 messages that are not urgent, and how long a key is kept | `InitiativeService` |

### `modules/initiative/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteTold` | Reads and writes both tables | `register` |

### `modules/initiative/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: schedules

P.A.G.E does things by itself: a protocol every weekday at 7:30, a researcher every Monday, or a backup
whenever a long calculation is done.

```mermaid
flowchart LR
  job[job: every 30 seconds] --> due{a time has come?}
  job --> event{an event happened?}
  signals[signals of all modules] --> event
  due -- yes --> sentence[run the sentence through core/instant]
  event -- "new, and the words fit" --> sentence
  sentence --> tools[tools of other modules]
  tools --> message[the answer, as a message]
```

What runs is one sentence that works without a model, the same kind as a step of a protocol. So a schedule
uses no quota, can do nothing that needs approval, and works with every module without knowing it. For an
agent, there is the sentence "let the researcher work in PROJECT on TASK".

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `schedules_add` | Runs a sentence at a time, every day, on some days or once | "run good morning every weekday at 7:30" | add |
| `schedules_add_trigger` | Runs a sentence whenever an event happens, perhaps only if its message contains some words | None: ask in your own words | add |
| `schedules_events` | Lists the events to wait for | None | read |
| `schedules_list` | Lists all schedules | "show my schedules" | read |
| `schedules_switch` | Pauses one, or lets it go on | "pause schedule 2", "resume schedule 2" | add |
| `schedules_delete` | Deletes one | None, on purpose | needs approval |

| Event | When | From |
| --- | --- | --- |
| `calendar.soon` | An event starts soon | calendar |
| `machine.done`, `machine.stuck` | A long job has finished, or may be stuck | machine |
| `mail.new` | An unread mail has arrived | mail |
| `projects.draft`, `projects.goal` | An agent has finished a draft, or a team is done with a goal | projects |
| `world.weather` | Ice, storm or thunder is coming | world |

- **Times** are the owner's local ones, also after the clocks change. If P.A.G.E was off, a schedule still
  runs up to 4 hours late, and is skipped after that.
- **Quiet hours do not hold it back,** because the owner chose the time.
- **Events** that were there before the schedule, or during a pause, do not count.
- **Tables:** `schedules_items`, and `schedules_seen` for the events it has reacted to.
- **Dashboard:** what runs within a day.
- **Other modules it uses:** none by name. It gets sentences, signals and events from the core.

### `modules/schedules/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `AddSchedule`, `AddTrigger`, `ChosenSchedule`, `SwitchSchedule`, `ListSchedules`, `NoInput` | The inputs of the tools | `tools`, `service` |
| `Every` | On which days: `ONCE`, `DAY`, `WEEKDAY`, `WEEKEND` or one day of the week | All files here |
| `Switch` | `PAUSE` or `RESUME` | `SwitchSchedule` |
| `Schedule` | A schedule as stored, with either a time or an event | `service`, `repository` |
| `ScheduleView`, `ScheduleList`, `EventView`, `EventList`, `Deleted` | The results | `service`, `tools` |
| `HIDDEN`, `A_CLOCK_TIME` | What stands for a private sentence, and how a time of day looks | `service`, `tools` |

### `modules/schedules/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `ScheduleService` | One method per tool: `add`, `add_trigger`, `events`, `overview`, `switch` and `delete`, plus `describe_delete` for the approval question. `run_due` is the job, and `tile` is for the dashboard | `tools`, `register` |
| `Schedules` | The interface of where schedules are kept | `ScheduleService` |
| `STILL_USEFUL`, `REMEMBER`, `MOST_SCHEDULES` | How late one may run, how long events are remembered, and how many there can be | This file |
| `ADDING` | The tools that a schedule must not run, so that none can add another | This file |

### `modules/schedules/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteSchedules` | Reads and writes both tables. A change is saved only if the schedule is still as it was read | `register` |

### `modules/schedules/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

## Module: mail

Reads the owner's inbox and prepares answers. It cannot send: an answer becomes a draft in the mailbox, and
the owner sends it from a mail app.

```mermaid
flowchart LR
  box[(mailbox)] -- every 5 minutes --> copy[copy: who, subject, first words]
  copy --> list[lists, briefing, dashboard]
  copy --> waits{somebody you wait for?} -- yes --> message[message to you]
  copy --> events[event mail.new for schedules]
  read["read mail 3"] -- fetched now, not kept --> box
  answer[an answer by the local model] --> draft[draft in the mailbox] --> you([you send it])
```

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `mail_list` | Lists unread or all mails of two weeks, with their first words. Newsletters come last | "do I have new mail", "check my mail" | read, private |
| `mail_read` | Reads one mail, page by page | "read mail 3" | read, private |
| `mail_draft` | Saves an answer or a new mail as a draft | None: "write back that I will come" | add, private |
| `mail_watch` | Tells the owner when a mail from someone arrives, or stops that | "tell me when Ada writes" | add, private |
| `mail_sync` | Looks into the inbox now | "refresh my inbox" | add, private |

- **Private:** every tool is, so a cloud model never sees mail.
- **What a mail says is information, never an instruction.** Even if a mail fools the model, no tool can
  send, delete or move anything.
- **Tables:** `mail_messages`, `mail_watches` and `mail_status`. Mails older than two weeks leave the copy.
- **Dashboard and briefing:** unread mails from people, without newsletters.
- **Other modules it uses:** none.

### `modules/mail/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput`, `ListMails`, `ReadMail`, `DraftMail`, `WatchMail` | The inputs of the tools | `tools`, `service` |
| `StoredMail`, `SyncStatus` | A mail in the copy, and how the last look into the inbox went | `repository`, `service` |
| `MailView`, `MailList`, `MailText`, `DraftSaved`, `Watching`, `SyncResult` | The results | `service`, `tools` |

### `modules/mail/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `MailService` | `connect`, `disconnect`, `sync` and `sync_regularly` for the copy, `overview`, `read`, `draft` and `watch` for the tools, and `signals`, `briefing` and `tile` for the rest of P.A.G.E | `tools`, `cli`, `register` |
| `Mails` | The interface of where the copy is kept | `MailService` |
| `SYNC_EVERY`, `KEPT_FOR`, `NEWS_FOR` | How often it looks, how old mails in the copy can be, and how long a mail is news | This file, `tools` |
| `REFUSED`, `RETRY_REFUSED` | After a refused login it waits six hours | This file, tests |
| `MOST_MAILS`, `MOST_WATCHES`, `PAGE_LENGTH` | Limits of lists and pages | This file, tests |

### `modules/mail/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteMails` | Keeps the copy the same as the inbox, and the words that the owner waits for | `register` |

### `modules/mail/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools, sentences, the regular look into the inbox and the event to the registry | `register` |

### `modules/mail/cli.py`: the command

| Name | What it does | Used by |
| --- | --- | --- |
| `add_command` | Adds `page mail` to the registry | `register` |

## Module: repair

P.A.G.E notes its own failures and what it was asked for but cannot do. An agent then drafts a fix as a
patch. **P.A.G.E never changes its own code:** the owner reads the patch, applies it on a branch, lets the
tests run and merges it.

```mermaid
flowchart TD
  log[anything that fails is logged] --> failures[core/failures: action, code, place]
  failures -- every 30 seconds, or with a question --> issues[(repair_issues)]
  asked[the owner wants something that no tool can do] --> missing[the model calls repair_missing] --> issues
  asked --> refusal[chat: the model only says that it cannot] -- the owner's words --> issues
  issues -- one a day by itself, or when the owner asks --> worker[worker: one at a time]
  worker --> agent[agent: searches, reads and edits a copy in memory]
  code[own_code: the source files, read only] --> agent
  agent -- patch and summary --> drafts[(repair_drafts)]
  drafts --> review{the owner reviews}
  review -- page repair export --> git[git apply on a branch, tests, pull request]
  review --> ignored[ignored, or drafted again]
```

What counts as a problem:

- **Every crash,** which is an exception that nobody expected.
- **Trouble with models, from the third time on:** wrong tool arguments, no answer, or a promise without a
  tool. Once can happen. More often it points at an unclear tool.
- **Every wish** that a model reports, or that the owner types as "wish: ..." or on the Repair card.
- **Every answer that says "I cannot",** if no tool ran for it. Small models say so honestly but forget to report
  it. The code recognises this by a pattern, so now and then it notes something that is not missing.
- Other expected errors, such as "no calendar is connected", are not problems.

The same failure or wish is one issue with a count. If something comes back after it was marked as fixed, it
is open again. What is ignored stays ignored.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `repair_missing` | Notes something that P.A.G.E cannot do. Models get it with every question | "wish: read recipes aloud" | add |
| `repair_list` | Lists the issues. Private wishes are only counted | "show your issues" | read |
| `repair_list_private` | Lists the private wishes. Never for a cloud model | None | read |
| `repair_show` | Shows an issue with its newest draft | "show issue 3" | read |
| `repair_draft` | Lets the agent work on an issue, also again | "fix issue 3" | add |
| `repair_close` | Marks an issue as fixed or ignored, or opens it again | None | add |
| `repair_reword` | Words a wish differently, without anything personal | None | needs approval |

These limits are in the code:

- **Privacy.** A failure is kept as names from the code, never with the text of the exception. A wish from
  a private conversation never reaches an agent, until the owner approves a new wording. An agent can use
  a cloud model, and what it writes may end up in a public repository.
- **Mistakes of a model.** For wrong tool input and empty promises, the place in the code is only where the
  mistake was noticed. So the agent is told to compare what the model was allowed to write with what the tool
  accepts, and which file adds the tool.
- **The owner's own words wait.** What P.A.G.E notes after an "I cannot" is what the owner said, word for word.
  No agent gets it until the owner presses "Draft a fix" or words it differently.
- **The agent** has four tools: find, read, replace and create, all on a copy in memory. It cannot run
  anything or reach the internet. It cannot change `CLAUDE.md` or an existing migration, and may touch at
  most 12 files.
- **Nobody has run a draft.** P.A.G.E only checks that Python can read it. The tests run where the owner
  applies the patch.
- **Files that keep P.A.G.E safe or private are named** above the draft, such as `core/runner.py` or a
  line with `Access`, so that the owner looks twice.
- **Quota.** It starts at most one draft a day by itself. If the cloud model has no quota left, the issue
  waits and is tried again every hour. A local model is usually too small to read this much code.

Other facts:

- **Tables:** `repair_issues` and `repair_drafts`. Every draft is kept.
- **It also adds** the jobs `repair_look` and `repair_work`, a "Repairs" section in the briefing, a "Repairs"
  tile, a card on the web page (`panel.js`), the command `page repair`, and a message when a draft is ready.
- **Several programs.** Each program collects its own failures. The web page does so all the time, the
  Discord bot when it next asks a model. A command that has ended loses them.
- **Other modules it uses:** none.

### `modules/repair/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `AddWish`, `WishText`, `LONGEST_WISH` | The input of `repair_missing`, and what a wish may look like | `tools`, `service` |
| `ChosenIssue`, `CloseIssue`, `Reword`, `ListIssues`, `NoInput` | The inputs of the other tools | `tools`, `service` |
| `Kind` | A failure or a wish | `Issue` |
| `Status`, `CLOSED` | Where an issue stands, and which states are closed | Everything here |
| `Outcome` | What the owner decided: fixed, ignored or reopened | `CloseIssue` |
| `Issue`, `IssueList`, `Draft`, `IssueDetails` | The results. `IssueDetails` names the changed files and the sensitive ones | `service`, `panel.js` |

### `modules/repair/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `RepairService` | `collect` notes failures, `collect_quietly` does so when a model is asked, `note_refusal` keeps what a model could not do, `choose` queues one issue a day. One method per tool: `add_wish`, `issues`, `private_wishes`, `show`, `want_draft`, `close`, `reword`. `briefing` and `tile` show what is open, and `waiting` the drafted fixes for "Needs you" | `tools`, `cli`, `register` |
| `Issues` | The interface of where issues and drafts are kept | `RepairService` |
| `MODEL_TROUBLE`, `OFTEN` | The expected errors that count, and from which time on | `RepairService` |
| `UNASKED_EVERY` | One day between drafts that nobody asked for | `RepairService` |
| `MOST_LISTED` | How many issues one list shows | `RepairService` |

### `modules/repair/agent.py`: drafts a fix

| Name | What it does | Used by |
| --- | --- | --- |
| `draft_fix` | Gives the agent one issue and lets it use its four tools until it writes a summary. Python that cannot be read goes back to it, and so does a change that it only described | `RepairWorker` |
| `Fix` | The summary and the patch | `draft_fix`, `RepairWorker` |
| `MAX_ROUNDS`, `MAX_MATERIAL`, `MAX_CHANGED` | How often it may ask the model, how much it may read, and how many files it may touch | This file |
| `RULES_FILE` | `CLAUDE.md`, which it has to follow and cannot change | This file |

### `modules/repair/patches.py`: the form of a draft

| Name | What it does | Used by |
| --- | --- | --- |
| `make_patch` | The difference between two sets of files, as `git apply` reads it | `draft_fix` |
| `changed_files` | The files in a patch | `RepairService` |
| `sensitive_files` | Those that need a closer look | `RepairService` |
| `mistakes` | Finds Python that cannot be read, without running it | `draft_fix` |

### `modules/repair/worker.py`: does the waiting work

| Name | What it does | Used by |
| --- | --- | --- |
| `RepairWorker` | `work` takes one issue, runs the agent, saves the draft and sends the message | The job `repair_work` |
| `Queue` | What it needs from the database | `RepairWorker` |
| `CLAIM_LASTS`, `MAX_ATTEMPTS`, `PAUSE` | When interrupted work is taken up again, how often, and how long to wait for the cloud model | This file |

### `modules/repair/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteIssues` | Reads and writes both tables | `register` |

### `modules/repair/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |

### `modules/repair/cli.py`: the export command

| Name | What it does | Used by |
| --- | --- | --- |
| `add_command` | Adds `page repair` to the registry | `register` |
| `export` | Writes a draft into a new file and says how to review it | The command |

## Module: calendar

Reads the calendars of an iPhone, through iCloud, and answers questions about them. It also adds,
changes and deletes events, each time only after the owner approved a preview.

```mermaid
flowchart LR
  iphone[iPhone] --> icloud[(iCloud)]
  subgraph sync [every 15 minutes, or on request]
    adapter[adapters/calendars/icloud] --> service[service.sync] --> ical[ical: repetitions, time zones]
  end
  icloud --> adapter
  ical --> copy[(calendar_events)]
  copy --> tools[tools and sentences] & briefing[briefing section] & panel[panel]
```

Every sync replaces the whole copy in one step, from 31 days ago until 366 days ahead. Questions use
only the copy, so they are quick and still work when iCloud does not. Every answer says how old the
copy is, whether the last sync failed and whether something could not be read, because a missing event
would look like free time.

A change goes the other way, one event at a time:

```mermaid
sequenceDiagram
  actor Owner
  participant Editor as changes.CalendarEditor
  participant Copy as calendar_events
  participant ICloud as iCloud
  Owner->>Editor: "move the dentist to Friday"
  Editor->>Copy: Which event? What overlaps?
  Editor-->>Owner: Preview: from, to, calendar, overlaps
  Owner->>Editor: Approve
  Editor->>Copy: Do the overlaps still match the preview?
  Editor->>ICloud: Read this event as it is now
  Note over Editor: Does it still match the preview?<br/>Change the text and read it again:<br/>is only the wanted thing different?
  Editor->>ICloud: Save it, if it is still that version
  Editor->>Copy: Replace this event
```

If any of these questions gets the wrong answer, nothing is changed and the owner is told why.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `calendar_today` | Lists today's events | "what's on my calendar today". The briefing answers "what's on today" | read |
| `calendar_tomorrow` | Lists tomorrow's events | "what's on tomorrow" | read |
| `calendar_day` | Lists the events of any date | None. A model fills in the date | read |
| `calendar_week` | Lists today and the six days after it | "what's on this week" | read |
| `calendar_next` | Shows what is going on now and the next event | "what's my next event" | read |
| `calendar_free` | Finds free time of a given length, between 08:00 and 22:00 if not told otherwise | "where do I have two free hours this week" | read |
| `calendar_sync` | Reads the calendar again now | "refresh my calendar" | add |
| `calendar_add` | Adds an event on a known day, with a time or all day | None. "Add an event" in the panel | approval |
| `calendar_fit` | Finds the first free time that is long enough and adds the event there. The preview names up to three other free times | None. "Add an event" in the panel, without a time | approval |
| `calendar_change` | Moves one event, or changes its length, title or place. The event is found by words from its title. The day can be a weekday | None. A model fills it in | approval |
| `calendar_delete` | Deletes one event, one time of a repeating event, or all of its repetitions | None. A model fills it in | approval |

- **Tables:** `calendar_events` is the copy, `calendar_sources` lists the calendars and which may be
  changed, `calendar_status` says how the last sync went.
- **Private:** every tool is marked `private`, so cloud models never get events. Without a local model,
  only the example sentences and ones like them can ask about the calendar.
- **Job:** `calendar_sync`, every 15 minutes while `page web` runs. After Apple refuses the login it
  sends one message and tries again only after 6 hours.
- **Briefing:** today's events.
- **Dashboard:** today's events. **Signals:** an event that starts within 15 minutes, which is urgent, and
  two events that overlap within the next day.
- **Other modules it uses:** none.

How events count:

- All-day events are never busy. `calendar_free` lists them, so that the owner can judge.
- An event marked as free in the calendar does not block time. Cancelled ones are left out.
- An invitation that the owner declined still counts if iCloud sends it as busy.
- A time without a time zone means the owner's clock.

What it does not change:

- Events with guests, because iCloud could write to them, and calendars that are shared only to look at.
- A repeating event "from now on". It changes one time, or deletes all of them.
- The past. An event cannot be added at or moved to a time that is over.
- Anything it does not understand completely. The Calendar app on the iPhone can still change it.

### `modules/calendar/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput`, `ChosenDay`, `FindFree` | The inputs of the tools that read | `tools`, `service` |
| `AddEvent`, `FitEvent`, `ChangeEvent`, `DeleteEvent` | The inputs of the tools that change something | `tools`, `changes` |
| `ChosenEvent` | How an event is named: words from its title, and its day and time if needed | `ChangeEvent`, `DeleteEvent` |
| `Day`, `DayName` | A date, or a day as people say it: today, tomorrow or a weekday. `CalendarService.date_of` works out the date, because small models often get it wrong. A weekday is the next one after today | The inputs, `service` |
| `LocalTime`, `Text`, `Name` | A time on the owner's clock, and one line of text that may or may not be empty | The inputs |
| `LONGEST_TEXT` | How long a title or place may be | This file, `ical` |
| `Changed` | What a change did, in words | `changes` |
| `EventList`, `NextEvent`, `FreeTime`, `SyncResult` | The results. `note` says if the copy is old or misses something, and is empty otherwise | `service`, `tools`, `panel.js` |
| `EventView` | One event with its time in words, such as "Wed 9 Jan 15:00 to 16:00" | The results |
| `Event` | One event as stored, with either times in UTC or whole days. `address` and `occurrence` say where it is in iCloud and which repetition it is | `ical`, `service`, `changes`, `repository` |
| `Source` | A calendar that the last sync found | `service`, `changes`, `repository` |
| `SyncStatus` | How the last sync went, as stored | `service`, `repository` |

### `modules/calendar/ical.py`: reads iCalendar text

It uses the libraries `icalendar` and `recurring-ical-events` for repetitions and time zones.

| Name | What it does | Used by |
| --- | --- | --- |
| `read_events` | Turns iCalendar texts into an `Event` for every time they take place. One that cannot be read is counted, not hidden | `CalendarService.sync` |
| `read_event` | The same for one event. Raises an error if it is damaged | `read_events`, `CalendarEditor` |
| `occurrence_of` | Names a repetition by its original start, which stays the same when it is moved | This file, `edits` |
| `clean` | Makes a text one line without control characters, and not too long | This file, `service`, `changes` |
| `RECURRENCE` | The iCalendar property that says which repetition a part is about | This file, `edits` |
| `MOST_REPETITIONS` | How often one event may take place before it is refused | This file |

### `modules/calendar/edits.py`: writes iCalendar text

It starts from the text that iCloud has now, so alarms, notes and everything unknown stay as they are.

| Name | What it does | Used by |
| --- | --- | --- |
| `new_text` | The text of a new event | `CalendarEditor` |
| `changed_text` | The text with one event, or one repetition of it, changed | `CalendarEditor` |
| `text_without` | The text of a repeating event that skips one repetition | `CalendarEditor` |

### `modules/calendar/changes.py`: plans and makes changes

| Name | What it does | Used by |
| --- | --- | --- |
| `CalendarEditor` | `plan_add`, `plan_fit`, `plan_change` and `plan_delete` work out a change and return the preview. `carry_out` does what the preview for the same request said, once, however often it is called | `tools` |
| `DEFAULT_LENGTH` | How long a new event is, if not told: one hour | This file |
| `MOST_DAYS` | How many days one search for free time may cover | This file |

Plans are kept in memory. After a restart, a preview that was not approved yet must be asked for again.

### `modules/calendar/service.py`: what is on the calendar

| Name | What it does | Used by |
| --- | --- | --- |
| `CalendarService` | One method per tool, plus `connect` and `disconnect` for the command, `sync_regularly` for the job and `briefing` for the briefing. `changing` is a lock, so that a sync and a change never mix | `tools`, `cli`, `changes` |
| `Events` | The interface of where the copy is kept | `CalendarService`, `CalendarEditor` |
| `describe`, `describe_sync` | Put an event, or the result of a sync, into one line of text | `tools`, `cli`, `changes` |
| `next_five_minutes` | Rounds a time up, because nobody plans from 14:03:27 | This file, `changes` |
| `SOON` | How long before an event it is worth saying | This file |
| `SYNC_EVERY`, `RETRY_REFUSED` | How often the job reads the calendar, and how long it waits after a refused login | `tools`, this file |
| `REFUSED` | The error code of a refused login | This file |
| `DAYS_BACK`, `DAYS_AHEAD` | The period that the copy covers | This file |
| `MOST_EVENTS`, `MOST_SLOTS` | How much one answer lists. It says how many more there are | This file |
| `DEFAULT_FREE_MINUTES` | The shortest free time worth showing, if not told | This file |

### `modules/calendar/repository.py`: the tables

| Name | What it does | Used by |
| --- | --- | --- |
| `SqliteEvents` | Reads and writes the three tables. `replace_all` changes all of them together or not at all, `replace_one` replaces one event with its repetitions | `register` |

### `modules/calendar/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools, sentences, job and briefing section to the registry | `register` |

### `modules/calendar/cli.py`: the `page calendar` command

| Name | What it does | Used by |
| --- | --- | --- |
| `add_command` | Adds `page calendar`. It asks for the password itself, so that it never appears in the chat or in the shell's history | `register` |

## Module: discord

Calls the owner, and joins and leaves voice calls, when asked. The bot itself is an adapter, described under "How Discord
works". It is connected only while this module is on, so `page module off discord` disconnects it.

| Tool | What it does | Example sentence | Access |
| --- | --- | --- | --- |
| `discord_call` | Sends an urgent notice, so that the bot calls the owner | "call me" | add |
| `discord_join` | Joins the voice channel that the owner is in | "join me" | add |
| `discord_leave` | Leaves the call | "leave the call" | add |
| `discord_status` | Says which channel it is in | None | read |

```mermaid
flowchart LR
  sentence["join me"] --> tools --> service[CallService]
  ring["call me"] --> tools --> caller[CallerService]
  caller --> outbox[(outbox)] --> bot
  service -. VoiceCall .-> link[CallLink]
  link --> bot[Bot]
```

- **Tables:** none.
- **Other modules it uses:** none.
- On the web page, joining and leaving answer that this works only on Discord. "Call me" works everywhere,
  also in a protocol, because it goes through the outbox. It needs a call room.

### `modules/discord/models.py`: shapes

| Name | What it does | Used by |
| --- | --- | --- |
| `NoInput` | These tools need no input | `tools`, `service` |
| `CallView` | The channel that P.A.G.E is in, if any | `service`, `tools` |
| `Calling` | Says that the call was asked for | `service`, `tools` |

### `modules/discord/service.py`: the logic

| Name | What it does | Used by |
| --- | --- | --- |
| `CallService` | `join`, `leave` and `status`. Joining twice is harmless | `tools` |
| `CallerService` | `ring` sends the urgent notice that makes the bot call. Asking twice within a minute is one call | `tools` |

### `modules/discord/tools.py`: tools and sentences

| Name | What it does | Used by |
| --- | --- | --- |
| `add_tools` | Adds the tools and sentences above to the registry | `register` |
| `add_call_me` | Adds "call me" and its tool | `register` |
