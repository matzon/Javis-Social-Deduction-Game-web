# Project layout and setup

## Running the Discord bot

1. Install [uv](https://docs.astral.sh/uv/) and run `uv sync` from the project folder.
2. Put `DISCORD_TOKEN=your-token` in `discordbot.env` in the folder above the project folder. Keep the token outside the repository.
3. Run `uv run bot`.

The main [README](../README.md) explains how to create and invite the bot.

## Code layout

The Python application uses a `src/` layout. Game rules, Discord commands, and web engines are grouped under the game feature they belong to. Shared helpers live in `javis.shared`.

| Path | Responsibility |
|---|---|
| `src/javis/features/town_of_javis/game.py` | Town of Javis roles, setup, night order, and win checks. |
| `src/javis/features/town_of_javis/discord.py` | Town of Javis Discord commands and persistent game state. |
| `src/javis/features/town_of_javis/web_engine.py` | Town of Javis engine for the local web app. |
| `src/javis/features/botc/roles.py` | Blood on the Clocktower roles, setup counts, and night orders. |
| `src/javis/features/botc/role_generation.py` | Clocktower setup generation. |
| `src/javis/features/botc/discord.py` | Clocktower Discord commands and persistent game state. |
| `src/javis/features/botc/web_engine.py` | Clocktower engine for the local web app. |
| `src/javis/features/botc/table.py` | Table drawing and neighbour helpers. |
| `src/javis/discord_bot.py` | Discord application entry point and cross-game commands. |
| `src/javis/web/` | Web server, CLI, LAN/tunnel support, demo bots, and static assets. |
| `src/javis/shared/` | Helpers and stable project paths shared by features. |

Discord Cogs are loaded as extensions by `src/javis/discord_bot.py`; each extension provides a `setup()` function.

## Project data files

Running games and statistics are saved beside the project in `games.json`, `botc_games.json`, and `game_log.json`. The web app saves its session to `web_state.json`. These local files are ignored by Git.

## Where to make changes

- Change Town of Javis rules in `src/javis/features/town_of_javis/game.py` and its web engine in `web_engine.py`.
- Change Clocktower role data in `src/javis/features/botc/roles.py` and setup generation in `role_generation.py`.
- Change a game's Discord commands in that feature's `discord.py`.
- Change shared web transport or demo behavior in `src/javis/web/`.
