# P.A.G.E

Personal Assistant Generally Essential: a single-user assistant with its own core and data, and
replaceable interfaces.

**Status:** an assistant to chat with, on a web page or on Discord, also in voice calls. It catches
ideas, reminds, briefs, brainstorms, gives advice, reads an iPhone calendar, and hands work in your
projects to agents. Fixed sentences work without any model. For the rest, a local model through Ollama
comes first, and Google's Gemini helps if you allow it. Private talk stays local. So far it was tested
only with stand-ins for the models, iCloud and Discord.

Try "idea: a tea club", "remind me in 20 minutes to call Ada", "what should I do today", "brainstorm
about a tea club", "what's on this week", "create a business plan for this idea" or "I need some
advice".

## Try it

Needs Linux and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run page migrate    # create the database
uv run page doctor     # check that everything is healthy
uv run page key        # show the sign-in key for the web page
uv run page web        # open http://127.0.0.1:8765
```

Settings are environment variables, listed in [.env.example](.env.example).

## Documents

- [Architecture](docs/architecture.md): what each part does, how it is used and how it connects
- [Build guide](docs/BUILD_GUIDE.md): what is being built, and in which order
- [Decisions](docs/decisions.md): choices made since the guide
- [Runbook](docs/runbook.md): setup, backup, restore and problems
- [CLAUDE.md](CLAUDE.md): rules for anyone, human or not, changing the code
