# Runbook

Run these as the user that owns the data. The database is `page.sqlite3` in `PAGE_DATA_DIR`, which
defaults to `~/.local/share/page`.

## Set up or update

```sh
git pull                                       # skip on first setup
uv sync --locked --no-dev                      # with your extras, see below
uv run --no-dev page backup /path/to/backups   # skip on first setup
uv run --no-dev page migrate
uv run --no-dev page doctor
```

`uv sync` removes every extra that you do not name. If you use voice, Discord or face recognition, name them
all each time:

```sh
uv sync --locked --no-dev --extra discord --extra speech --extra face
```

After an update, restart `page web` and `page discord`. Update a laptop the same way, with `--extra laptop` and
without the `page` commands.

Below, `page` is short for `uv run --no-dev page` in the folder of this repository.

`migrate` handles every module separately. If one fails, the message names it, the others are still
updated, and the exit code is 1.

`doctor` changes nothing. It exits with 1 if any check fails, and says what to do.

## Settings

Every setting is explained in `.env.example`, and all of them are optional. P.A.G.E does not read the file by
itself, so copy it to a place outside the repository and load it:

```sh
mkdir -p ~/.config
cp .env.example ~/.config/page.env
chmod 600 ~/.config/page.env
```

Remove the `#` only from lines that you fill in: some settings may not be empty. Put a value with spaces in
quotes. Then add this line to `~/.bashrc` and open a new terminal:

```sh
set -a; . ~/.config/page.env; set +a
```

After a change, open a new terminal and restart `page web` and `page discord`. Keys and passwords are not
settings. The commands that ask for them store them in the data folder.

## Keep it running

On a server with systemd, a service starts `page web` again after a crash or a restart. Write
`/etc/systemd/system/page-web.service`:

```ini
[Unit]
After=network-online.target
Wants=network-online.target

[Service]
User=your-user
ExecStart=/path/to/repository/.venv/bin/page web
EnvironmentFile=/home/your-user/.config/page.env
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

Then run `sudo systemctl daemon-reload` and `sudo systemctl enable --now page-web`. After an update or a changed
setting, run `sudo systemctl restart page-web`. `journalctl -u page-web` shows its log.

## Use the web page

```sh
page key    # shows the sign-in key
page web    # runs until stopped with Ctrl+C
```

Open `http://127.0.0.1:8765` and sign in. A browser stays signed in for 90 days. `page key --new`
followed by a restart of `page web` signs every browser out.

The page answers only on the machine it runs on. Never open its port to the internet. To use it under
another name, through a private network that forwards to this port, list that name in
`PAGE_WEB_HOSTS`.

## Use the dashboard

Open `http://127.0.0.1:8765/dashboard` and sign in with the same key. The buttons at the bottom are your
protocols and actions. `PAGE_ADDRESS` sets how P.A.G.E addresses you now and then, such as "boss".

Tell it where you are with "my place is ...", or there is no weather.

To talk to it, install the speech models once and restart `page web`:

```sh
uv sync --locked --no-dev --extra discord --extra speech
page discord --download-speech    # up to 200 MB. Needs no Discord account
```

Then press "Voice", allow the microphone and say "Page, system status". For eight seconds after an answer,
a reply needs no "Page". Browsers allow the microphone only at `127.0.0.1` or over HTTPS.

To interrupt it, just speak: after about three words it falls silent and answers you. "Stop" or "wait a second" only
silences it. It ignores a cough or a "yes, yes". A voice call on Discord works the same way.

### Choose the voice

Set `PAGE_VOICE` to one of these names, run `page discord --download-speech` with that setting in place, and
restart `page web` and `page discord`. A new voice is a download of 70 to 80 MB. All of them are women, and P.A.G.E
needs the same time for each.

| Name | Sounds like |
| --- | --- |
| `clara` | American, with a soft "s". The default |
| `nora` | American, a little higher and quicker, with a soft "s" |
| `ivy` | American, the highest of them |
| `amy` | American, slower, with the least noise in the background |
| `heather` | American, brighter |
| `jenny` | British |
| `linda` | American, slower, with the sharpest "s" |

`clara`, `nora` and `ivy` share one download. The descriptions come from measurements, so listen for yourself.

## Teach it your voice and face

Until it knows your voice, P.A.G.E answers whoever is near the microphone. To change that, once:

```sh
uv sync --locked --no-dev --extra discord --extra speech --extra face
page owner --download             # about 37 MB
```

Restart `page web`, press "Know me" on the dashboard and read five sentences aloud, with the microphone that
you will use. "Learn my face too" is optional: it takes five photos, and from then on the camera is on while
"Voice" is on. That makes short sentences work better while you are in view. You can leave out `--extra face`
if you do not want it.

If it often refuses you, learn your voice again in the place where you use it. "Forget me", or
`page owner --forget`, deletes everything it learned. The prints are not in backups, so teach it again
after moving to another machine. It is a filter and not a lock: a recording of your voice could fool it.

## Protocols and speaking first

"Show my protocols" lists them. Say or press a name to run one. To add one, write
"new protocol movie night: leave me alone for 3 hours; say Enjoy". Every step is a sentence that works
without a model.

P.A.G.E speaks up when something matters, but not between 22:00 and 7:30. Change that with "quiet hours from
23:00 to 8:00". "Leave me alone for 2 hours" and "you can talk again" work at any time. To end it for
good, run `page module off initiative`.

## Schedules

"Run good morning every weekday at 7:30" lets P.A.G.E do that by itself, while `page web` runs. Any sentence
that works without a model is fine, such as "run system status every monday at 9:00". For an agent, write
"run let the researcher work in tea shop on new competitors every monday at 8:00".

To wait for an event, ask a model: "whenever a long job finishes, make a backup". "Show my schedules" lists
them, and "pause schedule 2" and "resume schedule 2" do what they say.

## Memory

It remembers everyday things by itself and shows them on the dashboard for a day, with an Undo button.
"Forget that" takes back the last one. When something changes, just say so: the new fact takes the place of
the old one. "How do you know that I like tea" says when you said it, and what was true before. To read all of it, run `page memory export /path/to/new/folder`.

## Answer from your files

```sh
page files add ~/notes                      # reads it now, and again every 5 minutes
page files add ~/shop --name shop --cloud   # cloud models may see this one
page files list                             # also names files that could not be read
page files cloud shop no
page files remove shop                      # forgets the copy. Your files stay
```

Then ask "what did I decide about pricing?". The line above the answer names the files and the lines or
pages that it came from. "What do my notes say about pricing" shows the passages without any model.

It reads text, Markdown, code and PDFs. It skips hidden files, links, data files whose names sound like
passwords, texts over 1 MB, and scanned PDFs, which hold only pictures. It never changes a file.

P.A.G.E reads folders of the machine that it runs on. What it read is also in the backups. Without a
local model, a cloud model can answer only from folders added with `--cloud`.

## Follow a long job

P.A.G.E can follow any program that writes its progress into a log file:

```sh
page machine watch "bridge model" --file /path/to/run.log --pattern "step (\d+)" --total 5000
page machine jobs
page machine unwatch "bridge model"
```

The brackets in the pattern mark the number that grows. `--done "text"` names a line that means the end, if
reaching the total does not. "How are my jobs" asks for it in the chat. You get a message when a job
finishes, or when its log has been silent for 30 minutes.

## Let it start programs

```sh
page actions example    # writes actions.json into the data folder
page actions check      # shows what is in it
```

Edit the file. Each action has a `name`, the program with its arguments in `run`, and optionally `says` and
`"ask": true` to be asked each time. The examples are for P.A.G.E in WSL on a Windows laptop. P.A.G.E
runs these programs on the machine where `page web` runs. For your laptop, see the next part.

## Laptop

If P.A.G.E runs on a server, a small program lets it start programs on your laptop and look at its screen.
The laptop needs an address of P.A.G.E with HTTPS, through your private network. It opens no port itself.

1. Where P.A.G.E runs: `page laptop-key` shows the key.
2. On the laptop, install [uv](https://docs.astral.sh/uv/), copy this repository there, and in its folder:

   ```sh
   uv sync --locked --no-dev --extra laptop
   uv run --no-dev page-laptop connect https://your-page-address    # asks for the key
   uv run --no-dev page-laptop example    # writes actions.json into .page-laptop in your home folder
   uv run --no-dev page-laptop check
   uv run --no-dev page-laptop            # works until stopped
   ```

3. Edit `actions.json` there. It has the same form as above. To open an app or a web page on Windows, start
   it with `cmd.exe`, `/c`, `start`, `""`, as in the examples. A program that stays open is otherwise ended
   after 20 seconds.
4. For questions about the screen, install Ollama on the laptop, download a model that can see, such as
   `qwen3-vl:4b`, and run `connect` again with `--model qwen3-vl:4b`.
5. To start it with Windows, press Windows+R, open `shell:startup`, and put a shortcut to
   `.venv\Scripts\page-laptop-hidden.exe` there.

Then say "laptop status", "open the browser" or "what's on my screen". `page laptop-key --new` locks the
laptop out at once.

## Use a local model

Without a model, only typed commands work. To add one:

1. Install [Ollama](https://ollama.com/download) and download a model that can use tools, with
   `ollama pull <model>`.
2. Set `OLLAMA_NO_CLOUD=1` for Ollama and restart it. P.A.G.E refuses Ollama's cloud models anyway;
   this makes sure of it.
3. Set `PAGE_OLLAMA_MODEL` to the model's name as `ollama list` shows it, open a new terminal and restart
   `page web`.
4. Run `PAGE_CLOUD=false page say "how are you"`. Without `PAGE_CLOUD=false`, Gemini could answer and hide a
   problem. On the web page, "Local only" does the same.

To add your own instructions for the
assistant, write them in `instructions.md` in the data folder. Never put them in Git.

### On Windows, with P.A.G.E in WSL

Install Ollama inside WSL too. With the usual network settings of WSL, P.A.G.E there cannot reach an Ollama that
runs on Windows at `127.0.0.1`. These steps have not been tried on a real machine yet:

1. Quit Ollama in the Windows tray. With an NVIDIA card, `nvidia-smi` in WSL should list it.
2. In WSL, install Ollama:

   ```sh
   sudo apt-get install -y zstd curl
   curl -fsSL https://ollama.com/install.sh | sh
   curl http://127.0.0.1:11434    # should say "Ollama is running"
   ```

   If it does not say so, run `ollama serve` in a second terminal and leave it open.
3. Run `ollama pull qwen3.5:4b`, which is up to 4 GB and can use tools. Then go on with step 2 above.

### On a laptop, with P.A.G.E on a server

Leave `PAGE_OLLAMA_URL` as it is, and run this on the laptop while you want to use its model:

```sh
ssh -N -R 11434:127.0.0.1:11434 your-user@your-server
```

### Without a model

To try the chat without any model, run `uv run python tests/fake_ollama.py` and start `page web` with
the settings that it prints. It reacts to a few words, such as "quick", "sessions" and "delete".

## Use a cloud model

Gemini answers when the local model cannot, and where a stronger model is needed. It is free within
limits, and Google may use what the free service gets to improve its products. So keep personal
things private: tick "Private" on the page.

1. Create a key in [Google AI Studio](https://aistudio.google.com/apikey), in a project **without
   billing**. With billing on, requests would cost money.
2. Run `page cloud-key` and paste the key. It is stored in `gemini-key` in the data folder. Never put it
   in a chat, in Git or in a setting.
3. Restart `page web`. The switch above the chat now offers Auto, Local only and Cloud.

`PAGE_CLOUD=false` switches the cloud off completely. `page doctor` shows what is set up. The page shows
the requests used today, and the limit once Google has refused one.

## Projects and agents

Agents need a model and work only while `page web` runs. Ask for something longer in the chat, such as
a business plan, or use the Projects card. A message appears when the draft is ready.

```sh
page say "what are my agents doing"
page projects export "tea shop" /path/to/new/folder    # copies the files out of the database
```

Without more, agents have no internet access. For research, create a free key at
[Tavily](https://app.tavily.com), run `page search-key`, paste the key and restart `page web`. The words of
a search go to Tavily.

For a role that is not there, describe it: "let a tax adviser who knows small companies look at this".
"Which roles are there" lists them.

To say once how you want a kind of work done, write a playbook: under Playbooks on the Projects card, or in
the chat, "save a playbook for business plans: start with the numbers, one page at most". Name it like the
work, because an agent gets it by itself when its task contains that name. "Show my playbooks" lists them.

Agents share the models with the chat, and take at most half of the free cloud quota of a day. With a
local model, the chat is slower while one works. A private conversation cannot hand anything over.
Cancel a task on the card or in the chat.

For something larger, give a goal to a team: "let the team work in tea shop on a plan for the opening". It
plans, works and reviews, and one message at the end lists the drafts. That can take hours with a local model,
and days with only the free cloud quota. "What are my agents doing" shows how far it is.

`tests/fake_ollama.py` also plays this through: write "business plan" in the chat.

## Review a fix that P.A.G.E drafted

P.A.G.E notes its own failures and what it cannot do yet, and drafts one fix a day while `page web` runs.
Drafting needs a cloud model in practice, because a small local one cannot read enough code. Nothing changes
until you apply a draft yourself. See them on the Repair card, or say "show your issues" and "fix issue 3".

1. Read the summary and the patch. Look closely at the files that are named as sensitive.
2. Write it into a file and apply it on a new branch, in a copy of the repository:

   ```sh
   page repair export 3 fix.patch
   git switch -c fix-issue-3
   git apply --3way fix.patch
   uv run ruff check && uv run pyright && uv run pytest
   ```

   These tests run code that a model wrote, so read it before.
3. Check that it contains nothing personal, push it and open a pull request.
4. After the update, press "Mark as fixed". If the problem comes back, the issue opens again.

A wish from a private conversation is never drafted. Press "Reword" and take out what is private. Do the same
with requests that P.A.G.E noted in your own words, if they contain anything personal.

To switch all of this off, run `page module off repair`.

## Connect an iPhone calendar

P.A.G.E reads the calendars that the iPhone keeps in iCloud, and changes them only after you approved
the exact change.

1. On the iPhone, open the Calendar app and tap Calendars. Those listed under iCloud are the ones that
   P.A.G.E can use. Calendars under Google, Outlook or Subscribed are not in iCloud, so it cannot.
2. Sign in at [account.apple.com](https://account.apple.com). Under Sign-In and Security, open
   App-Specific Passwords and create one named P.A.G.E. This needs two-factor authentication.
3. Where P.A.G.E runs, set `PAGE_TIMEZONE` and run `page migrate`, then:

   ```sh
   page calendar connect
   ```

   Type the email of the Apple Account and the new password, which looks like `abcd-efgh-ijkl-mnop`.
   P.A.G.E refuses anything that does not look like one, so the main password cannot be sent by mistake.
4. Compare `page say "what's on this week"` with the iPhone.

The calendar is then read every 15 minutes while `page web` runs. `page calendar sync` reads it at
once.

To change something, ask in the chat, which needs a local model: "find two hours for the gym this
week", "move the dentist to Friday at 10", "cancel lunch tomorrow". Without a model, use "Add an event"
in the calendar panel of the web page. P.A.G.E shows what it would do and waits for Approve. Try it
with an event of your own first, and look at the iPhone afterwards.

After an update from a version that could only read, run `page migrate` and `page calendar sync` once.

Such a password gives access to iCloud mail, contacts and calendars, and Apple cannot limit it further.
It is in `icloud-login.json` in the data folder, which only the user running P.A.G.E can read, and not
in backups. The copy of the events is in the database, so it is in backups.

To stop, run `page calendar disconnect` and revoke the password at account.apple.com. Changing the main
password of the Apple Account revokes it too, and then `connect` needs a new one.

To try the calendar without an account, run `uv run python tests/fake_icloud.py <empty folder>`. It
fills a database with invented events and prints how to open it.

## Connect your mail

P.A.G.E needs an app password, which works without your main password. For Gmail, switch on 2-step
verification and create one at [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords).
For iCloud, create one at [account.apple.com](https://account.apple.com). Mailboxes of Outlook and Hotmail
do not work, because Microsoft accepts no passwords from programs.

```sh
page mail connect                                # asks for the address and the app password
page mail connect --server imap.mail.example     # for a service that P.A.G.E does not know
page mail disconnect                             # forgets the login and the copy
```

Then ask "do I have new mail", "read mail 3" or "tell me when Ada writes". Summaries and answers need a local
model, because mail never goes to a cloud model. An answer waits in the drafts of your mail app, and only
you can send it. The app password itself could do more than P.A.G.E does, so revoke it if the computer is lost.

## Use Discord

Set it up once:

1. Create an application in the [Developer Portal](https://discord.com/developers/applications). Under
   "Installation", set the install link to "None". Under "Bot", switch "Public Bot" off. No privileged
   intent is needed.
2. Under "Bot", press "Reset Token" and copy it. Whoever has the token controls the bot, so never put it
   in a chat, in Git or in a setting.
3. Invite the bot to your server: open the address below with the "Application ID" from "General
   Information". It asks only for viewing channels, sending messages, connecting and speaking.
   `https://discord.com/oauth2/authorize?client_id=APPLICATION_ID&scope=bot&permissions=3149824`
4. In the Discord app, switch on "Developer Mode" under "Advanced". Then right-click your own name and your
   server and choose "Copy ID". Set `PAGE_DISCORD_OWNER_ID` and `PAGE_DISCORD_SERVER_ID`.
5. Install and start:

```sh
sudo apt install libopus0
uv sync --locked --no-dev --extra discord --extra speech
page discord --set-token          # asks for the token
page discord --download-speech    # up to 200 MB
page discord                      # runs until stopped
```

Now write "how much time is left" to the bot in a direct message. For a call, join a voice channel on
your server, then write "join me". "Leave the call" ends it, and so does leaving the channel yourself.

Write or say "private on" to keep cloud models out of the conversation, and "private off" to end that.
It is off again after a restart. Discord itself can always read what is written there.

Hearing and speaking needs about 400 MB of free memory. Without the `speech` extra or its download, the
bot only reads and writes. To keep it running, add a second service like the one under "Keep it running",
called `page-discord.service`, with `page discord` instead of `page web`.

### Private calls with P.A.G.E

Discord lets no bot into a direct call, so you call each other in a voice channel of your own:

1. Create a server just for the two of you: "+" in the server list, then "Create My Own". Invite the bot
   to it as in step 3 above, and nobody else. Set `PAGE_DISCORD_SERVER_ID` to this server.
2. Right-click its voice channel and choose "Copy Channel ID". Set `PAGE_DISCORD_CALL_ROOM_ID` to it, for
   `page discord` and for `page web`. Restart both.
3. On your phone, allow notifications for Discord. While you are active on a computer, Discord holds them
   back, so set "Push Notification Inactive Timeout" to 1 minute in Discord's notification settings there.

To call P.A.G.E, enter the voice channel. It joins and says "I'm listening". To try the other direction,
write "call me": it sends you a link to the channel, up to three times. It does the same shortly before
an event in your calendar. For no calls at all, remove `PAGE_DISCORD_CALL_ROOM_ID`.

If P.A.G.E joins but stays silent, look at the direct messages: it writes there what is wrong. After every
update, run the `uv sync` command from above again, because calls depend on exact versions of libraries.

`page module off discord` disconnects the bot without stopping the program. Reminders come from
`page web`, so keep that running too.

## Modules

```sh
page module list
page module off focus    # keeps its data
page module on focus
page module purge focus --backup /path/to/backups    # deletes its data; cannot be undone
```

A running web page notices these changes by itself. After changing code, restart it. A purge needs
the module to be off or removed, makes a backup first, and asks you to type the name.

## Back up

```sh
page backup /path/to/backups
```

"Make a backup" in the chat, and the good night protocol, write to `backups` in the data folder. That
protects against mistakes, not against a broken disk, so copy them elsewhere now and then, and delete
old ones.

This is safe while P.A.G.E is running. Do not copy `page.sqlite3` by hand: recent writes can be in a
separate `-wal` file. Backups contain private data and are not encrypted.

## Restore

1. Stop everything that uses the database.
2. Move `page.sqlite3`, `page.sqlite3-wal` and `page.sqlite3-shm` out of the data folder, keeping them
   together. `restore` refuses to overwrite them.
3. Run `page restore /path/to/backups/page-<time>.sqlite3`.
4. Run `page migrate`, then `page doctor`.

A backup holds only the database. On a new machine, also set these up again, or copy them from the old data
folder: `instructions.md`, `actions.json`, the keys and logins (`cloud-key`, `search-key`, `discord --set-token`,
`calendar connect`, `mail connect`), the laptop's key, the speech and recognition models, and your voice and
face. The settings file is not in the backup either.

To rehearse, set `PAGE_DATA_DIR` to an empty folder and restore there.

## Problems

| Message | Meaning |
| --- | --- |
| There is no database yet | Run `page migrate`, and check `PAGE_DATA_DIR` |
| The database is busy | Another process held the write lock for 10 seconds. Nothing was saved |
| Migration ... was edited after it was applied | Restore the original file from Git and add a new one |
| ... needs a database update | A module has new migrations. Back up, then run `page migrate` |
| ... cannot start (SomeError) | That module's code is broken. The others work. Switch it off or fix it |
| Discord refused the bot token | Reset the token in the Developer Portal, and store it with `--set-token` |
| The bot is online but silent | Compare `PAGE_DISCORD_OWNER_ID` with your user ID. On the server, mention the bot |
| It joins a call but hears nothing | Look for `discord.decrypt` in the log. Leave the call and ask it to join again |
| There is no voice, or "To add a voice, run ..." | Install the speech models, see "Use the dashboard" |
| I heard something, but could not make out any words | Say it again, closer to the microphone. If it happens every time, look for errors in the terminal |
| It pauses or stops by itself while it speaks | Its voice reaches the microphone. Turn the speakers down or use headphones, and teach it your voice, so that only you can interrupt it |
| I did not recognise your voice | Say a longer sentence, or learn the voice again. Typing always works |
| I can't recognise anyone yet | Run `page owner --download`, then restart `page web` |
| I can't read what I know of your voice | Run `page owner --forget`, then teach it again |
| The browser gave me no microphone | Allow it in the browser, and open the page at `127.0.0.1` |
| ... has a mistake at ... Nothing can run | Correct `actions.json`, then run `page actions check` |
| The search service refused the key | Run `page search-key` again, then restart `page web` |
| Your laptop is not connected right now | Start `page-laptop` there. `page-laptop check` says what is wrong |
| This is not the key from `page laptop-key` | Run `page-laptop connect` again with the current key |
| Port ... is taken | `page web` is already running, or set another `PAGE_WEB_PORT` |
| Invalid settings. PAGE_... | The line for that setting is empty, misspelled or has a wrong value. Correct it or put `#` in front |
| Ollama refused the request (status 400) | Probably the model cannot use tools. Try another one |
| The local model thinks for a long time before every answer | Some models, such as `qwen3:4b`, cannot turn that off. P.A.G.E hides the reasoning, but it still takes time. Use one that answers directly, such as `qwen3:4b-instruct` |
| Ollama cannot be reached | Ollama is not running, or `PAGE_OLLAMA_URL` is wrong. In WSL, see "Use a local model" |
| Ollama does not have the model | Download it with `ollama pull`, or correct `PAGE_OLLAMA_MODEL` |
| That is too long for the local model | Start a new chat, or shorten `instructions.md` |
| (Nothing was saved or changed just now: no tool ran.) | The model claimed something that it did not do. Ask again, more directly |
| The model took too long | The first answer after a pause is the slowest. Try again, or use a smaller model |
| Gemini did not accept the key | Run `page cloud-key` again, then restart `page web` |
| The free cloud quota is used up | It starts again at midnight in California. Local answers still work |
| This is private, so only a local model may answer | Set up a local model, or start a new chat without "Private" |
| ... refused the login. Create a new app password | The app password for your mail was revoked, or the service wants another one |
| Apple refused the calendar login | The app-specific password was revoked, for example by a new main password. Create one and run `page calendar connect` |
| ... could not be read, after an answer about the calendar | iCloud refused one calendar, or an event is damaged. Everything else is shown |
| The calendar has changed since you saw this | An event was added or moved between the preview and Approve. Ask again to see the new preview |
| iCloud did not confirm the change | The connection broke. Look at the iPhone, then ask again if the change is missing |
| P.A.G.E cannot change this event without a risk of damage | The event has something unusual in it, such as a change "from now on". Use the Calendar app |
| The page says "Invalid host header" | Add the name in the address bar to `PAGE_WEB_HOSTS` |
| The database has a newer version | The code is older than the data. Update the code |

Logs go to stderr as one JSON object per line, without any private text.
