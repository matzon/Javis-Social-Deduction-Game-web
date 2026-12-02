# Town of Javis + Blood on the Clocktower

Includes **two ways to play**:
1. **Autonomous Game Master (Local LAN Web App)** — No human GM needed! Run on one laptop/PC, everyone scans a QR code on their phone, and the app runs all 22 Trouble Brewing roles (with Option 1 Smart Storyteller rules) or all 25 Town of Javis roles automatically.
2. **Discord Bot** — Human narrator / Storyteller interface via Discord slash commands.

---

## Autonomous Game Master (Local Web App — No Human GM)

Play IRL when your Game Master isn't there. Works 100% offline on local Wi-Fi (or a phone hotspot).

### Quick Start

1. Install Python 3.14+ and [uv](https://docs.astral.sh/uv/), then sync the project dependencies:
   ```bash
   uv sync
   ```
2. Start the server on one laptop/PC:
   - **Solo Testing Mode (pre-populated table with bots — default 6 bots):**
     ```bash
     uv run run-web --demo
     ```
     *(Use `--demo 8` for 8 bots, or click `+ Bot` / `- Bot` in the lobby.)*
   - **Home Wi-Fi / Phone Hotspot:**
     ```bash
     uv run run-web
     ```
   - **Campus Wi-Fi / `eduroam` (Cloudflare HTTPS Tunnel — bypasses Wi-Fi client isolation & firewall):**
     ```bash
     uv run run-web --tunnel
     ```
   Optional flags: `--port 8080`, `--lan-ip 192.168.x.x`, `--public-url https://...`, `--fresh` (clear saved session), `--no-browser`.
3. Your browser opens the **Public Town Square (`/tv`)** with a big **QR code** (zero spoilers — safe to leave on a TV or laptop even if you're playing!).
4. Everyone on the same Wi-Fi scans the QR code on their phone (`http://<your-lan-ip>:8000/`), enters their name, and plays directly in Safari/Chrome.

### What It Automates

- **Blood on the Clocktower (Trouble Brewing, 5–15 players):**
  - All 22 roles (`Washerwoman`, `Librarian`, `Investigator`, `Chef`, `Empath`, `Fortune Teller`, `Undertaker`, `Monk`, `Ravenkeeper`, `Virgin`, `Slayer`, `Soldier`, `Mayor`, `Butler`, `Drunk`, `Recluse`, `Saint`, `Poisoner`, `Spy`, `Scarlet Woman`, `Baron`, `Imp`).
  - **Option 1 Smart Rules:** plausible misinformation for Drunk/Poisoned players, configurable Recluse/Spy misregistration, Mayor night-kill bounces, and Imp self-kill star-pass (Scarlet Woman priority).
  - Parallel 2-stage nights with **decoy ready buttons** so nobody can tell who has an active night ability, live public voting with Butler master enforcement & ghost votes, and automatic win detection.
- **Town of Javis (25 roles, 6–15 players):**
  - Deterministic Town of Salem night resolution (`Control/Setup → Buffs/Utility → Killing → Information`), private Mafia chat right on players' phones, Cupid Lovebirds, Jailor executions, Witch redirects, Veteran alerts, Arsonist douse/ignite, Poison + cures, Amnesiac remembering, Mayor reveal & weighted votes, secret trials, and Mafia Support promotion if all Mafia killers die.
- **IRL-Friendly Features:** Tap-to-peek role privacy shield, automatic phone reconnect via `localStorage`, personal notes scratchpad, and atomic save-to-disk (`web_state.json`) for crash recovery.

### Web App Files

- `src/javis/web/`: web launcher, HTTP/WebSocket server, LAN helpers, solo demo bots, and static UI.
- `src/javis/features/botc/`: Blood on the Clocktower role data, game logic, Discord commands, and web engine.
- `src/javis/features/town_of_javis/`: Town of Javis game logic, Discord commands, and web engine.
- `src/javis/discord_bot.py`: shared Discord bot setup and cross-game commands.
- `src/javis/shared/`: shared helpers and project paths.

---

## Discord Bot (Human Narrator / Storyteller)

A Discord interface for the game. The narrator opens a lobby, players click **Join**, and when the narrator clicks **Start** each player gets their role by DM. The narrator gets the night order.

### Run the Discord Bot

1. Install Python 3.14+ and [uv](https://docs.astral.sh/uv/), then sync the project dependencies:
   ```
   uv sync
   ```
2. Create a bot at https://discord.com/developers/applications (New Application, then the **Bot** tab, then **Reset Token** and copy it).
3. Put the token in `discordbot.env` in the folder **above** this one, written as `DISCORD_TOKEN=your-token`. See `.env.example` for the format. Never put the token in code or share that file.
4. Invite the bot: **OAuth2 > URL Generator**, tick `bot` and `applications.commands`, permissions `Send Messages`, `Create Private Threads`, `Send Messages in Threads` and `Manage Threads`, then open the link. The thread permissions are for the Mafia's private chat.
5. Start it:
   ```
   uv run bot
   ```

Tip: put your server ID in `GUILD_ID` (right-click the server with Developer Mode on, then Copy Server ID) so the commands appear right away.

## Commands

Narrator:
- `/newgame javis` (or pick `1`) opens a lobby (6 to 15 players); you become the narrator.
- `/night` starts a night. Every living night role gets a dropdown by DM, and you get one summary when all have chosen.
- `/nightsummary` shows tonight's choices so far.
- `/kill seat` kills a player and reveals their role.
- `/vote` opens the day vote. A majority puts someone on trial, then everyone votes Guilty or Innocent and you press **Close trial**.
- `/endgame` ends the game and reveals all roles.

Everyone:
- `/alive` lists living players.
- `/stats` shows how often each side has won.
- `/gametest players` rolls a fake game with that many players (6 to 15, or random if left empty) so you can check the role setup alone.

## How it works

- **Connecting:** `bot.run(TOKEN)` logs in and keeps a live connection to Discord open.
- **Slash commands:** `setup_hook` tells Discord which commands exist ("sync"). When someone uses one, Discord sends the bot an *interaction* and discord.py calls the matching `@bot.tree.command` function.
- **Buttons and dropdowns:** a `discord.ui.View` holds them. A click is also an interaction and runs that item's function.
- **Secret roles:** roles go out by DM. If someone has DMs closed, the **Show my role** button replies with an *ephemeral* message that only they can see.
- **Night actions:** the bot only collects choices. The summary lists them in resolve order (blocks, protections, kills, information), like Town of Salem, so a Doctor's heal is in place before the kill lands. You still decide what happens.
- **Winning:** after every death, Town of Javis checks who is alive. Town wins when all killers are dead; Mafia wins when they are at least half the living. Jester and Executioner win by a vote and the game goes on.
- **Saving:** running games are written to `games.json` after every change, so a restart keeps them. Lobby, role and trial buttons keep working after a restart; dropdowns don't, so rerun `/night` or `/vote`.
- **Balance:** every finished game is added to `game_log.json`. After a few dozen games, `/stats` shows if one side wins too often, and you can adjust `ROLE_SLOTS`.

## Blood on the Clocktower commands

All under `/botc`. The bot is the table and the cards; the Storyteller still runs the night.

Storyteller:
- `/newgame botc` (or pick `2`, or `/botc new`) opens a lobby (5 to 15 players). **Start** DMs each player their character (the Drunk is told a fake Townsfolk, the Imp gets 3 bluffs) and DMs you the grimoire with the table picture.
- `/botc night` announces night and shows you tonight's wake order.
- `/botc ask seat question picks` DMs a player a dropdown (for the Fortune Teller, Monk, Imp, ...). Their answer comes back to you by DM.
- `/botc tell seat message` DMs a player what they learn.
- `/botc kill seat` a player dies. Their character stays secret.
- `/botc day` starts the day and opens nominations.
- `/botc execute` ends the day and executes whoever is on the block.
- `/botc grimoire` shows you every character again.
- `/endgame winner` (or `/botc endgame winner`) reveals everyone.

Everyone:
- `/botc nominate seat` nominates a player. Then everyone clicks **Raise / lower hand**, and the Storyteller clicks **Close vote**.
- `/botc table` shows who sits where and who is dead.
- `/botc test players` rolls a fake game with that many players (5 to 15, or random if left empty) so you can check the setup alone.

Voting rules the bot checks: only the living nominate; each player nominates once and is nominated once per day; dead players keep one last vote; to go on the block you need at least half the living players *and* more votes than whoever is on it (a tie means nobody).

## How the files fit together

- `src/javis/discord_bot.py`: starts the bot and loads the game-specific Discord extensions.
- `src/javis/features/town_of_javis/`: Town of Javis rules, web engine, and Discord commands.
- `src/javis/features/botc/`: Clocktower roles, setup logic, web engine, table drawing, and Discord commands.
- `src/javis/shared/`: helpers used across features.

## Blood on the Clocktower files

- `src/javis/features/botc/roles.py`: normal Trouble Brewing roles (pools, setup counts, night order). Data only.
- `src/javis/features/botc/experimental_roles.py`: homebrew roles (Truth Speaker, Team Watcher, Pair Seer, Doubter, Forger).
- `src/javis/features/botc/role_generation.py`: setup generation, including Baron, Drunk, and bluffs.

Clocktower code is kept together under `src/javis/features/botc/`; the web and Discord interfaces use the same feature logic.
