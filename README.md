# P.A.G.E

Personal Assistant Generally Essential: a single-user assistant with its own core and data, and
replaceable interfaces.

**Status:** Phase 1 in progress. There is a focus timer with a web page, typed commands that need no
model, and a chat with a local model through Ollama or a cloud model through Gemini. A Discord bot
reads messages and talks in voice calls. More modules come next.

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
