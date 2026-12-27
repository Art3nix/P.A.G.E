# Decisions

Newest last. Where a decision differs from the build guide, the decision wins.

## Phase 0

1. **The repository is treated as public.** It holds an edited build guide and no personal
   information. The full guide and the assistant's real instructions stay outside Git, because
   making a repository public also publishes its history.
2. **The time zone is a setting** (`PAGE_TIMEZONE`, default UTC), so the owner's location is not in
   the code.
3. **`page migrate` is a separate command.** The guide lists only doctor, backup and restore.
   Creating or changing the database is explicit, so a backup can be taken first, and the doctor
   stays read-only.
4. **All pending migrations run in one transaction.** A failure leaves the database as it was.
5. **Commands use `argparse`,** and Pydantic is the only runtime dependency.
6. **Settings come only from the environment.** P.A.G.E does not read `.env` files itself, because
   systemd already does.
7. **The log formatter drops message text.** Privacy does not depend on every caller being careful.
8. **Backups are not encrypted yet.** Decide on encryption and an off-server copy before real data
   exists.

## Phase 1

These replace Phase 1 of the build guide, which was an inbox.

9. **Phase 1 tests the core.** P.A.G.E decides how each request is answered: by fixed rules, by a
   local model, or by a stronger model in the cloud. Two modules prove it, a focus timer and a
   thinking partner. There is no inbox. The interface is a web page, and speech comes last.
10. **P.A.G.E has its own router and its own loop for tool calls,** behind an interchangeable model
    provider. It no longer depends on one vendor's agent as its brain.
11. **A module fails alone.** Each is imported, registered and migrated separately. This replaces
    decision 4: migrations are all-or-nothing per module, no longer for everything together.
12. **One database file, locked per module.** A connection given to a module can use only tables that
    start with the module's name, enforced by SQLite's authorizer. Separate files were rejected:
    they would need a separate backup each, and those could not be made at the same moment.
13. **Modules never import each other.** The guide allowed the other module's service. A lookup by
    name comes with the first two modules that need each other.
14. **Removing a module never deletes data.** `page module purge` does, after a backup.
15. **The instant route uses written patterns, not a trained classifier.** A tool runs only when the
    whole sentence matches. A tool that needs approval cannot have patterns. Keep it to about five
    patterns per tool: looser wording is a model's job.
16. **The web page is plain HTML and JavaScript served by Python,** without a build step. It listens
    on `127.0.0.1` only and still asks for a key, because any program or website on the machine could
    otherwise reach it.
17. **New dependencies:** `hassil` for sentence patterns, and `starlette` with `uvicorn` for the web
    page. `httpx2` is needed only by Starlette's test client.

18. **The model works in the background and the page polls.** A small model on an ordinary processor
    can take minutes, longer than a phone keeps a request open. Polling needs no extra protocol.
19. **Only the button approves.** An approval is stored with the exact call. Neither the model nor a
    typed "yes" can give it.
20. (Replaced, see "An assistant like JARVIS".) **The conversation is not stored.** Modules store what is worth keeping. This may change when the
    thinking partner needs to continue a session.
21. **"Local" is checked, not assumed.** Ollama can pass a request on to its own cloud, so P.A.G.E
    asks Ollama where a model runs before sending anything.
22. **No client library for Ollama.** Its interface is a few lines of JSON over HTTP, which Python
    can do itself.

23. **P.A.G.E is an assistant to talk to.** The owner prefers modules that work through the chat over
    modules with their own screen. This replaces phases 4 and later of the build guide.
24. **Messages go through a stored outbox,** and each channel keeps its own place in it. A reminder is
    not lost when no page is open, and a new channel needs no change to any module.
25. **Modules contribute instead of calling each other.** Guidance for the chat, briefing sections and
    tools all meet in the core, so any module can be missing.

26. **Private marks stick to messages.** Hiding private tools from a cloud model is not enough: a local
    answer can repeat what a private tool said. So the whole exchange is marked and left out later.
27. **The owner's own instructions stay local,** because the free cloud service may use what it gets.
    A cloud model gets only the built-in instructions and those of the modules.
28. **The limits of the free quota are learned, not written down.** Google does not publish them, and
    they change. A refusal names the limit and how long it lasts.
29. **Two cloud models:** a light one with more free requests by default, and a stronger one where a
    module asks for it. Both names are settings.

30. **A tool with a `private` input learns whether the chat is private.** Ideas, reminders and
    brainstorming sessions from a private chat are marked for good, and shown to a cloud model only as
    "(private)" or as a number.
31. **The advisor works only with a local model,** because it deals with the most personal things. It
    remembers only what the owner approves, word for word.
32. **The briefing is put together without a model,** so it cannot leave out or invent an appointment.
33. **Sentences never drop a part they do not understand.** If a pattern would lose a date, there is no
    pattern, and a model gets the sentence.
34. **The Discord bot is P.A.G.E's own,** not the plugin of the build guide. The guide was written for
    a brain that is a separate program. It is an adapter that the discord module switches on and off.
35. **The bot also works on the owner's server,** when mentioned and in voice calls, not only in direct
    messages. It still obeys one user ID only.
36. **It speaks only when alone with the owner,** because answers can be personal. With others in the
    call it needs to be called by name, and answers in writing.
37. **Speech runs on P.A.G.E's own machine:** Moonshine listens and a Piper voice speaks, both through
    `sherpa-onnx`. That costs nothing, and no recording leaves the machine or is stored. In a test on
    generated speech, a listening model four times as large was not clearly better. Moonshine fails on more
    than about 9 seconds, so longer speech is cut at its quietest moments. In four generated sentences of 11
    to 15 seconds, with and without noise, 5 or 6 of 193 words came out wrong.
38. **P.A.G.E reads voice packets itself.** discord.py cannot, the usual extension does not support the
    end-to-end encryption that Discord requires since March 2026, and Pycord's support for it is not
    released. It relies on inner parts of discord.py, so that library stays on version 2.7.
39. **New optional dependencies:** `discord.py[voice]`, and `sherpa-onnx` with `numpy`. Everything else
    works without them.
40. **A few words interrupt P.A.G.E, not the first sound.** Three words, its name or a "stop". The words are
    counted by the speech model, because length alone cannot tell a cough or P.A.G.E's own voice from a request.
    Until they are certain, nothing is lost: the voice only pauses.
41. **An interruption is a message of its own, not added to the text of the one before.** Sending the earlier
    request again could do it twice. The model sees both and is told to answer them together.

### Projects and agents

- **Private conversations cannot write to projects.** Agents and later chats may use a cloud model, and
  a mark on each file would have to be checked in every place that reads one.
- **An agent can only write a document.** Its answer is saved as a draft, and its one tool reads files
  of its own project. So instructions hidden in a file can at worst spoil a draft.
- **Project files are text in the database,** not files on the disk. They are part of every backup, and
  no file name can lead outside the project. `page projects export` copies them out.
- **Four agents to begin with:** analyst, planner, writer and reviewer. A developer and a tester need a
  sandbox to run code in, and research needs internet access. Both come later, if wanted.
- **Handing work to an agent needs no approval,** because it costs nothing and changes nothing. This
  must be reconsidered before a paid model is ever used.

### Private calls

- **A voice channel stands in for a private call.** Discord's interface for bots joins voice channels of
  servers only. The bot picks up when the owner enters that one channel, and in no other, so it never
  walks in on a call with friends.
- **A call from P.A.G.E is a few messages with a link,** because a bot cannot make Discord ring. The
  urgent text itself is always written first, so nothing depends on picking up.
- **`davey` stays below version 0.2.** It does the end-to-end encryption. From 0.2 on, new keys count only
  after two calls that discord.py 2.7 does not make, so a call stays silent in both directions. The tests
  use the real library on both sides of a call, with `cryptography` to play Discord's part.
- **Urgent is a mark on the notice.** Whoever sends it decides, and each channel does what it can with it.

### Calendar

These replace the Google calendar of the build guide's Phase 3.

- **iCloud is read over CalDAV, with an app-specific password.** The other way, a public calendar
  link, lets anyone who has the link read the calendar. Apple's newer sign-in without a password works
  only in apps that support it with Apple.
- **The limits are in the code.** Apple cannot limit an app-specific password to reading or to
  calendars. So the adapter can change one event of a calendar and nothing else, and only the four
  tools that need the owner's approval use that. The password is asked for in the terminal, is kept
  in a file of its own, and goes only to addresses of iCloud.
- **Every change is shown first, and exactly that is done.** This includes adding an event, as the
  build guide asked. If the event or the time around it has changed since the preview, nothing
  happens and the owner is told to ask again.
- **A change touches as little as possible.** It starts from the event as iCloud has it now, and the
  new text is read again before it is sent. If anything else would change, the event is left alone.
- **Events with guests are left to the Calendar app.** Changing one could make iCloud write to other
  people, and nobody has tried what it sends.
- **Of a repeating event, one time is changed or deleted,** or the whole event is deleted. "From now
  on" is left to the Calendar app.
- **Without a named calendar, a new event goes to the one with the most events.** The preview names it.
- **P.A.G.E keeps a copy and answers from it.** Each answer says how old the copy is.
- **Events are private.** Cloud models never get them, so without a local model only typed
  sentences can ask about the calendar.
- **New dependencies:** `icalendar` and `recurring-ical-events`, because repetitions with exceptions
  and time zones are easy to get wrong. The CalDAV requests are few, so there is no library for them.

### An assistant like JARVIS

These replace the remaining phases of the build guide.

- **Memory is an index with topics.** One line per topic goes to the model with every question, and a
  topic is read only when needed. P.A.G.E also adds the few facts whose words fit the question, because
  small models do not always look. Word search is enough for that, so there is no vector database.
- **Everyday facts are saved without asking,** because a question for each would make memory useless. They
  show on the dashboard with an Undo button. Personal facts still need approval and never go to a cloud
  model. This loosens the rule that every long-term memory needs approval. The advisor keeps its own.
- **The conversation is stored after all,** the last 40 exchanges per channel, without anything private.
  This replaces decision 20.
- **A protocol is a list of typed sentences.** So it needs no model, does the same every time, works with
  modules that do not exist yet, and can contain nothing that needs approval.
- **Speaking first follows rules, not a model.** Modules report what they notice under a key, and each key is
  told once. A model that decides by itself would cost quota every minute and could invent things.
- **P.A.G.E can start programs, but only from a list that the owner writes by hand.** The model picks a
  name and nothing else. There is no tool that changes the list, and no shell.
- **Agents may read the public web,** but only pages that a search found or the task names, and never
  addresses inside the owner's network. They still only write drafts. The words of a search go to the
  search service, Tavily, which is free up to a monthly limit.
- **Any role can be described.** It changes what an agent is told, not what it may do, so adding one
  needs no approval. This replaces the fixed list of four.
- **The dashboard is a second page of the same server.** Modules hand over facts and it draws them, so
  no module needs drawing code. It loads nothing from the internet.
- **Voice in the browser uses the models of the Discord bot.** The speech recognition of browsers would send
  recordings to their makers. Speech can never approve anything.
- **The voice is a setting, `PAGE_VOICE`,** with a short list of tested Piper voices. Kokoro sounds more natural
  by reputation, but on four processor cores it needed 8 seconds for 6 seconds of speech, and Piper 0.4. The
  voice `heather` was trained on recordings that allow no commercial use, which is fine for one person at home.
- **The voices are not the compressed ones.** Those are 45 MB smaller to download, but took four times as long to
  speak on that machine, and none of them had less noise worth mentioning.
- **Every voice is softened before it is heard.** The first voice had a much sharper "s" than the others. The
  filter makes the "s" of that voice 7 decibels weaker and pauses 2 to 4 decibels quieter. A listening model
  understood the result about as well as before.
- **The page speaks an answer sentence by sentence, but not before the whole answer is written.** On four
  processor cores, an answer of 400 characters took 5.5 seconds to turn into sound, and its first sentence
  0.5. That was with the compressed voices; the ones used now need about a quarter of that. Speaking while the
  model still writes would save a little more, but P.A.G.E could say "I've added it" aloud before the check for
  promises without a tool has run.
- **The weather comes from Open-Meteo,** which is free for private use without an account. It gets the
  coordinates of the place that the owner sets.
- **P.A.G.E recognises its owner and nobody else.** The voice decides, and the camera only changes how sure
  the voice has to be, because a face shows who is there and not who speaks. Requiring both would silence
  P.A.G.E whenever the owner is out of view. Other people are neither named nor stored.
- **The prints are a file, not a module's table,** so that they are in no backup and no tool can reach them.
- **Recognition models:** WeSpeaker ResNet34 for voices, among the best of four on short sentences, run by
  `sherpa-onnx`. YuNet and SFace for faces, because their licences (MIT and Apache 2.0) allow any use, unlike
  the better known InsightFace models. **New optional dependency:** `opencv-python-headless`, only for faces.
- **New dependency:** `psutil`, to read load, memory and battery on every system.

### First run with a real model

- **A local model sees an index and only the tools that fit.** All tools were 13,000 tokens, its window is
  8,192, and Ollama refuses what does not fit. Word comparison picks them, because asking a model first
  would double the wait. A larger window was rejected: it costs memory on the graphics card, and small models
  choose worse among many tools.
- **A cloud model still gets all tools.** It has room, and opening a module would cost a request.
- **Models get the owner's local time.** This tells a cloud service the offset from UTC, which it could guess
  from when requests arrive. The name of the time zone still stays here.
- **Answers are kept short in code too.** The instructions ask for it, but a small model still ended answers with
  offers and notes about the time in a test. Patterns take these off, except in brainstorming and advisor talks.
- **A request is its own permission.** P.A.G.E does not ask in words whether it should go on. The approval button
  stays for everything that needed it before.
- **Only local times reach a model,** because it showed UTC to the owner. The voice says times in the 12-hour
  form, since "10 PM" is clearer to hear than "22 hundred".
- **A promise without a tool is checked in code,** with a pattern, because a small model said "I'll keep that
  in mind" and saved nothing.
- **Agents may use 10 requests of the strong cloud model a day** until its real limit is known, then half of it.

### Answers from files

- **A copy with a word index, no embeddings.** SQLite can search text by itself, which needs no second model
  and little memory. It misses other words for the same thing, so the model is asked to add them. If that
  turns out too weak, embeddings can be added behind `Files` without changing the tools.
- **The chat names the sources, not only the model.** A small model forgets to, or names the wrong one.
- **Folders are private by default,** and the owner can allow cloud models to see one. Without a local model,
  only typed sentences can search the others.
- **Only the command line adds a folder,** like the list of programs, so a hidden instruction in a document
  cannot open more of the disk.
- **The copy is in the database,** so it is in backups too, and works while a disk is not connected.
- **New dependency:** `pypdf`, to read PDFs. It is plain Python, and runs as a separate program with a time
  limit. Scanned pages have no text, and reading them would need another model.

### Schedules

- **A schedule runs one sentence that works without a model,** like a step of a protocol. A stored question
  for a model was rejected: it would use up the free quota unseen, and could come out differently each time.
- **Events are the signals that modules send already,** given a name. So a schedule waits for something that
  the owner is told about anyway, and no module needs new code to be waited for.
- **A schedule runs in quiet hours too,** because the owner chose the time.

### Laptop

- **The laptop asks, and P.A.G.E never connects to it.** Remote control the usual way needs an open port on
  the laptop, and whoever takes over the server could then do anything there.
- **There are only two kinds of orders,** an action by its name and a look at the screen. Free shell access,
  moving the mouse and typing were rejected: a web page or a document could talk a model into misuse.
- **The laptop keeps its own list and checks it itself.** This extends the rule about `actions.json` to a
  second file, which P.A.G.E cannot change either.
- **A model on the laptop looks at the picture.** Screens show passwords and private messages, so a cloud
  model never sees one, and P.A.G.E's server does not either.
- **The laptop has a key of its own,** so a lost laptop can be locked out without signing out everywhere,
  and its key does not open the chat.
- **New optional dependency:** `pillow`, only for pictures of the screen.

### Mail

- **P.A.G.E cannot send mail at all.** It saves drafts, and the owner sends them from a mail app. A send tool
  behind an approval was rejected: a mail from a stranger is the easiest way to fool a model, and one
  careless click cannot be undone.
- **IMAP with an app password,** as with the calendar. It works with most services and needs no registration
  with Google. Microsoft no longer allows it, so Outlook mailboxes are left out.
- **Only the beginning of each mail is stored,** for two weeks. The whole text is fetched when it is read.
- **Mail is private.** Summaries need the local model.
- **A mail is worth a message only if the owner waits for it.** Everything else shows in the briefing and
  on the dashboard.

### Teams of agents

- **Code decides the order, models decide the content.** Agents that call each other freely were rejected: they
  can go in circles, and with a free quota of a few requests a day that ends in nothing. Here a goal takes
  at most 10 tasks.
- **One agent at a time still,** because later steps build on earlier ones, and one local model answers one
  question at a time anyway.
- **A team writes drafts, like a single agent.** It cannot act outside the project, so no step needs approval.
- **One message at the end,** not one for each document.

### Small models and calendar changes

Tried with the real `qwen3:4b-instruct` and an invented calendar.

- **A time goes to the model as a pattern, not as the format "time".** Ollama enforces that format with
  seconds and a zone, such as `10:00:00Z`, and the calendar refuses a zone. So no new time ever worked.
- **A day may be a word.** The model often counted to the wrong Friday. Listing the next dates in the
  instructions made it worse. Copying the word "friday" works, and code turns the nine fixed words into a
  date. That is a list of choices, not a parser of dates.
- **A question instead of an action gets one push.** Asked to move an event, the model often asked which
  one, although the tool finds that out. Other wordings of the instructions did not help reliably.

### Repairing itself

- **P.A.G.E drafts fixes and never applies them.** A draft is a patch that the owner reviews with Git. It has no
  access to GitHub, because that key could change the code that enforces its own limits.
- **Drafts are not tested by P.A.G.E.** That would mean running code that a model wrote, next to the owner's
  data. The tests run on the owner's branch instead.
- **Failures are collected from the log,** which cannot carry private text. So a report lacks the message of
  an exception, and the agent has to work from the place in the code.
- **"I cannot" is noticed in code,** with a pattern, because a small model never reported it with a tool in a
  test. That keeps the owner's own words, so an agent gets them only after the owner has seen them.
- **One draft a day without being asked,** so that the chat keeps its cloud quota.
- **The agent is a loop of its own,** because modules never import each other. It may move to agents that
  work in several steps once the core offers them.
- **Wrong tool input is logged as `input_invalid`,** no longer as a crash.
- **For mistakes of a model, the agent is told where the cause usually is.** The place in the code is only the
  check that noticed them. An agent once concluded from it that no change to the code could help, while the
  tool demanded a form of time that it then refused.

### Ideas from FounderOS

Only ideas were taken from that project, no code.

- **A playbook is text that agents follow, so it needs approval.** Everything else that an agent reads is
  only material. A role was not enough: it says who does the work, not how the owner wants it.
- **The playbook that a task names is handed over by code, alone.** In a test with `qwen3:4b-instruct`, an agent
  that also saw the others opened a wrong one and followed that. Only if no name fits does the agent choose.
- **A changed fact replaces the old one without approval,** because nothing is lost: the old one is kept, and
  undo brings it back.
- **Code notices similar facts, the model decides.** Asked by the instructions alone, a small model would not
  look for older facts. An error with the number of the old fact makes it choose.
- **A new topic no longer needs a description from the model.** The small model forgot it, and got the error only
  after the owner had approved the fact. Now the topic's name fills in.
- **The source of a fact is the owner's own message,** added by the chat. A source that a model writes could
  be invented.
- **One card for all that waits.** Drafts and fixes are no longer repeated on their modules' tiles.

## Findings for later phases (checked December 2026)

- **MCP Python SDK:** version 2 is current. `FastMCP` is now `MCPServer`, and older examples fail.
- **Approvals:** the official Discord plugin relays permission prompts. The message shows only the
  tool name until "See more" is pressed, so give each risky action its own clearly named tool, and
  pass the affected text as an argument.
- **Attachments:** the plugin's reply tool can attach almost any file the service user can read.
  Permission rules in settings files cannot filter MCP tool arguments, so block attachments with a
  hook.
- **Claude Code auto memory** writes notes without approval. Turn it off for the brain.
- **Channels need feature flags.** Do not set `DISABLE_TELEMETRY` or
  `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` for the brain.
