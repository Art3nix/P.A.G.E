# P.A.G.E

Personal Assistant Generally Essential: a single-user assistant with its own core and data, and
replaceable interfaces.

**Status:** an assistant to chat with, on a web page or on Discord, and to talk to, in a voice call or on
its dashboard, where it can learn to answer only your voice. It remembers, speaks up when something matters, runs protocols such as "good night",
watches the weather, the news, the computer and long jobs, and starts programs from your list, also on
your laptop, whose screen it can look at. It catches
ideas, answers from your notes and documents, reminds, briefs, brainstorms, gives advice, reads your mail and an iPhone calendar, which it changes when you approve, and hands work in your
projects to agents that can read the web, alone or as a team that plans, works and reviews. It also notes its own failures and drafts fixes for you to review. Fixed sentences work without any model. For the rest, a local model through Ollama
comes first, and Google's Gemini helps if you allow it. Private talk stays local. So far it was tested
only with stand-ins for the models, iCloud, mail, Discord, the weather, the news and web search.

Try "good morning", "system status", "what's the weather", "idea: a tea club", "remind me in 20 minutes to call Ada", "what should I do today", "brainstorm
about a tea club", "what's on this week", "create a business plan for this idea" or "I need some
advice".

## Try it

Needs Linux and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run page migrate    # create the database
uv run page doctor     # check that everything is healthy
uv run page key        # show the sign-in key for the web page
uv run page web        # open http://127.0.0.1:8765, or /dashboard there
```

Settings are environment variables, listed in [.env.example](.env.example).

## Documents

- [Architecture](docs/architecture.md): what each part does, how it is used and how it connects
- [Build guide](docs/BUILD_GUIDE.md): what is being built, and in which order
- [Decisions](docs/decisions.md): choices made since the guide
- [Runbook](docs/runbook.md): setup, backup, restore and problems
- [CLAUDE.md](CLAUDE.md): rules for anyone, human or not, changing the code

## Credits

- Weather data by [Open-Meteo.com](https://open-meteo.com), under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- Land on the globe from [Natural Earth](https://www.naturalearthdata.com), public domain
- Typeface [Saira Semi Condensed](https://github.com/Omnibus-Type/Saira), under the
  [SIL Open Font License](src/page/adapters/web/static/saira-LICENSE.txt)
