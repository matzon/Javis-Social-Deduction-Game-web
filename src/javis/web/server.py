"""
Single-port HTTP + WebSocket server for Autonomous Game Master.

Serves:
  GET /              -> Player Login & Mobile Controller (4-letter room code required)
  GET /host          -> Host Gamemaster Control Panel (LOCALHOST ONLY — blocked via Cloudflare!)
  GET /tv            -> Public Town Square Display (LOCAL/LAN ONLY — blocked via Cloudflare!)
  GET /static/<file> -> Static CSS/JS assets
  GET /qr.png        -> Live PNG QR code pointing to join URL (contains NO secret room code)
  GET /api/info      -> Public server info JSON (never exposes room_code externally)
  WS  /ws            -> Real-time bidirectional game state & actions

Security & Zero-Spoiler Guarantees:
  - External players on play.jarvisgamesuite.dk MUST enter the 4-letter Room Code to join.
  - Unauthenticated clients receive ZERO room code, ZERO player names, and ZERO game state.
  - /host and WS role="host" are strictly restricted to direct localhost (127.0.0.1 / ::1)
    with NO proxy/Cloudflare headers (CF-Connecting-IP / CF-Ray / X-Forwarded-For).
  - Secret roles are never printed to stdout/stderr.
"""

from __future__ import annotations

import asyncio
import http
import inspect
import json
import mimetypes
import os
import random
import secrets
from pathlib import Path
from typing import Any

import websockets

from ..features.botc.web_engine import MAX_PLAYERS as BOTC_MAX, MIN_PLAYERS as BOTC_MIN, BotcEngine
from ..features.town_of_javis.web_engine import MAX_PLAYERS as JAVIS_MAX, MIN_PLAYERS as JAVIS_MIN, JavisEngine
from .bots import next_bot_name, run_bot_turns, trigger_bot_nomination
from .lan import detect_lan_ip, make_qr_png

STATIC_DIR = Path(__file__).resolve().parent / "static"

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}

PROXY_HEADER_NAMES = (
    "cf-connecting-ip",
    "cf-ray",
    "x-forwarded-for",
    "x-real-ip",
    "forwarded",
)

LOCALHOST_IPS = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}


def _gen_room_code() -> str:
    # Avoid ambiguous letters I/O/L
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ"
    return "".join(secrets.choice(alphabet) for _ in range(4))


def _has_proxy_headers(headers: Any) -> bool:
    if not headers:
        return False
    for name in PROXY_HEADER_NAMES:
        try:
            if headers.get(name):
                return True
        except Exception:
            pass
    return False


def _extract_remote_ip(remote_address: Any) -> str:
    if isinstance(remote_address, tuple) and remote_address:
        return str(remote_address[0])
    return str(remote_address or "")


def is_direct_localhost(remote_address: Any, headers: Any) -> bool:
    """True ONLY for direct connections from the host PC (never via Cloudflare or LAN)."""
    ip = _extract_remote_ip(remote_address)
    return ip in LOCALHOST_IPS and not _has_proxy_headers(headers)


def _ws_headers(ws: Any) -> Any:
    # websockets 10-12: ws.request_headers; websockets 13+: ws.request.headers
    if hasattr(ws, "request_headers"):
        return ws.request_headers
    req = getattr(ws, "request", None)
    if req is not None and hasattr(req, "headers"):
        return req.headers
    return None


class GameRoom:
    """Manages room code login, host control, game engine lifecycle, persistence, and WebSockets."""

    def __init__(
        self,
        *,
        lan_ip: str | None = None,
        port: int = 8000,
        public_url: str | None = None,
        state_file: str | Path | None = None,
        rng: random.Random | None = None,
        demo_mode: bool = False,
        demo_bots: int = 0,
        require_room_code: bool | None = None,
    ):
        self.lan_ip = lan_ip or detect_lan_ip()
        self.port = port
        self.public_url: str | None = public_url.rstrip("/") if public_url else None
        self.state_file = Path(state_file) if state_file else None
        self.rng = rng
        self.demo_mode: bool = bool(demo_mode or demo_bots > 0)
        self.require_room_code: bool = (not self.demo_mode) if require_room_code is None else bool(require_room_code)

        self.room_code: str = _gen_room_code()
        self.game_type: str = "botc"  # "botc" | "javis"
        self.config: dict[str, Any] = {
            "small_game_evil_info": False,
            "misregister_prob": 0.5,
        }

        # Lobby members (preserved across rounds so the same group can replay instantly)
        self.lobby_players: list[dict[str, Any]] = []  # [{id, name, token, is_bot?}]
        self.leader_id: str | None = None              # Used only in demo_mode
        self.next_player_num: int = 1

        # Active engine (None when in lobby)
        self.engine: BotcEngine | JavisEngine | None = None

        # Live WebSocket connections
        # ws -> {"role": "host" | "tv" | "player", "player_id": str | None, "is_local_host": bool, "is_proxied": bool}
        self.clients: dict[Any, dict[str, Any]] = {}

        # Cache QR PNG bytes for current URL
        self._qr_cache_url: str = ""
        self._qr_cache_bytes: bytes = b""

        if self.state_file and self.state_file.exists():
            self._load()

        if demo_bots > 0 and not self.lobby_players and self.engine is None:
            for _ in range(min(demo_bots, BOTC_MAX - 1)):
                self.add_bot_player()

    @property
    def join_url(self) -> str:
        if self.public_url:
            return f"{self.public_url}/"
        return f"http://{self.lan_ip}:{self.port}/"

    @property
    def tv_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/tv"

    @property
    def host_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/host"

    def set_public_url(self, url: str | None) -> None:
        self.public_url = url.rstrip("/") if url else None
        self._qr_cache_url = ""
        self._qr_cache_bytes = b""

    def qr_png(self) -> bytes:
        url = self.join_url
        if url != self._qr_cache_url or not self._qr_cache_bytes:
            self._qr_cache_url = url
            self._qr_cache_bytes = make_qr_png(url)
        return self._qr_cache_bytes

    def info_dict(self, *, include_code: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "url": self.join_url,
            "is_tunneled": bool(self.public_url),
            "requires_code": self.require_room_code,
            "demo_mode": self.demo_mode,
            "game_type": self.game_type,
            "phase": self.engine.phase if self.engine else "lobby",
        }
        if include_code:
            data["room_code"] = self.room_code
            data["host_url"] = self.host_url
            data["tv_url"] = self.tv_url
            data["lan_ip"] = self.lan_ip
            data["port"] = self.port
            data["player_count"] = len(self.lobby_players)
        return data

    # ------------------------------------------------------------------
    # Persistence (atomic JSON write)
    # ------------------------------------------------------------------

    def _save(self) -> None:
        if not self.state_file:
            return
        payload = {
            "room_code": self.room_code,
            "game_type": self.game_type,
            "config": self.config,
            "lobby_players": self.lobby_players,
            "leader_id": self.leader_id,
            "next_player_num": self.next_player_num,
            "engine": self.engine.to_dict() if self.engine else None,
        }
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        os.replace(tmp, self.state_file)

    def _load(self) -> None:
        if not self.state_file or not self.state_file.exists():
            return
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            self.room_code = data.get("room_code", self.room_code)
            self.game_type = data.get("game_type", "botc")
            self.config.update(data.get("config", {}))
            self.lobby_players = data.get("lobby_players", [])
            self.leader_id = data.get("leader_id")
            self.next_player_num = data.get("next_player_num", len(self.lobby_players) + 1)
            eng_data = data.get("engine")
            if eng_data:
                if eng_data.get("game_type") == "botc":
                    self.engine = BotcEngine.from_dict(eng_data, rng=self.rng)
                elif eng_data.get("game_type") == "javis":
                    self.engine = JavisEngine.from_dict(eng_data, rng=self.rng)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Player & Bot helpers
    # ------------------------------------------------------------------

    def find_by_token(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        for p in self.lobby_players:
            if secrets.compare_digest(str(p.get("token", "")), token):
                return p
        return None

    def connected_player_ids(self) -> set[str]:
        return {
            meta["player_id"]
            for meta in self.clients.values()
            if meta.get("role") == "player" and meta.get("player_id")
        }

    def bot_ids(self) -> set[str]:
        return {p["id"] for p in self.lobby_players if p.get("is_bot")}

    def add_bot_player(self) -> dict[str, Any]:
        if self.engine is not None:
            raise ValueError("Cannot add bots after game has started.")
        max_p = BOTC_MAX if self.game_type == "botc" else JAVIS_MAX
        if len(self.lobby_players) >= max_p:
            raise ValueError(f"Lobby is full (max {max_p} players).")
        pid = f"p{self.next_player_num}"
        self.next_player_num += 1
        name = next_bot_name({p["name"] for p in self.lobby_players})
        bot = {"id": pid, "name": name, "token": secrets.token_urlsafe(12), "is_bot": True}
        self.lobby_players.append(bot)
        return bot

    def remove_bot_player(self) -> None:
        if self.engine is not None:
            raise ValueError("Cannot remove bots after game has started.")
        for i in range(len(self.lobby_players) - 1, -1, -1):
            if self.lobby_players[i].get("is_bot"):
                self.lobby_players.pop(i)
                return
        raise ValueError("No bots to remove.")

    def room_public_payload(self, *, include_code: bool = False) -> dict[str, Any]:
        connected = self.connected_player_ids()
        min_p = BOTC_MIN if self.game_type == "botc" else JAVIS_MIN
        max_p = BOTC_MAX if self.game_type == "botc" else JAVIS_MAX
        payload: dict[str, Any] = {
            "join_url": self.join_url,
            "is_tunneled": bool(self.public_url),
            "requires_code": self.require_room_code,
            "demo_mode": self.demo_mode,
            "host_controlled": not self.demo_mode,
            "game_type": self.game_type,
            "config": dict(self.config),
            "in_game": self.engine is not None,
            "leader_id": self.leader_id if self.demo_mode else None,
            "min_players": min_p,
            "max_players": max_p,
            "lobby_players": [
                {
                    "id": p["id"],
                    "seat": idx + 1,
                    "name": p["name"],
                    "connected": True if p.get("is_bot") else (p["id"] in connected),
                    "is_bot": bool(p.get("is_bot")),
                    "is_leader": self.demo_mode and p["id"] == self.leader_id,
                }
                for idx, p in enumerate(self.lobby_players)
            ],
        }
        if include_code:
            payload["room_code"] = self.room_code
            payload["tv_url"] = self.tv_url
            payload["host_url"] = self.host_url
        return payload

    def state_for_client(self, meta: dict[str, Any]) -> dict[str, Any]:
        role = meta.get("role", "player")
        pid = meta.get("player_id")

        # 1. Host Console (strictly localhost-verified)
        if role == "host" and meta.get("is_local_host"):
            return {
                "type": "state",
                "locked": False,
                "is_host": True,
                "is_leader": True,
                "my_id": None,
                "room": self.room_public_payload(include_code=True),
                "game": self.engine.public_state() if self.engine else None,
                "gm": self.engine.gm_state() if self.engine else None,
                "private": None,
            }

        # 2. TV Display (local/LAN only — never proxied through Cloudflare)
        if role == "tv" and not meta.get("is_proxied"):
            return {
                "type": "state",
                "locked": False,
                "is_host": False,
                "is_leader": False,
                "my_id": None,
                "room": self.room_public_payload(include_code=True),
                "game": self.engine.public_state() if self.engine else None,
                "gm": None,
                "private": None,
            }

        # 3. Unauthenticated Player -> LOCKED Login Screen (zero leaks!)
        if not pid:
            return {
                "type": "state",
                "locked": True,
                "is_host": False,
                "is_leader": False,
                "my_id": None,
                "room": {
                    "join_url": self.join_url,
                    "in_game": self.engine is not None,
                    "requires_code": self.require_room_code,
                    "demo_mode": self.demo_mode,
                    "game_type": self.game_type,
                    # Only expose room_code to unauthenticated client in demo_mode!
                    **({"room_code": self.room_code, "lobby_players": self.room_public_payload()["lobby_players"]} if self.demo_mode else {}),
                },
                "game": None,
                "gm": None,
                "private": None,
            }

        # 4. Authenticated Player
        is_demo_leader = self.demo_mode and pid == self.leader_id
        payload: dict[str, Any] = {
            "type": "state",
            "locked": False,
            "is_host": False,
            "is_leader": is_demo_leader,
            "my_id": pid,
            "room": self.room_public_payload(include_code=True),
            "game": self.engine.public_state() if self.engine else None,
            "gm": None,
            "private": None,
        }
        if self.engine and pid in self.engine.players:
            payload["private"] = self.engine.player_state(pid)
        return payload

    # ------------------------------------------------------------------
    # Authority Checks
    # ------------------------------------------------------------------

    def _has_admin_authority(self, meta: dict[str, Any]) -> bool:
        if meta.get("role") == "host" and meta.get("is_local_host"):
            return True
        if self.demo_mode and meta.get("player_id") and meta.get("player_id") == self.leader_id:
            return True
        return False

    def _require_admin(self, meta: dict[str, Any]) -> None:
        if not self._has_admin_authority(meta):
            raise ValueError("Only the Host computer can do that.")

    # ------------------------------------------------------------------
    # Message dispatcher
    # ------------------------------------------------------------------

    async def handle_message(self, ws: Any, raw: str) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            await self._send(ws, {"type": "error", "message": "Invalid JSON."})
            return

        action = msg.get("type")
        meta = self.clients.setdefault(
            ws,
            {"role": "player", "player_id": None, "is_local_host": False, "is_proxied": True},
        )

        try:
            if action == "hello":
                requested = msg.get("role", "player")
                if requested == "host":
                    if not meta.get("is_local_host"):
                        await self._send(ws, {"type": "error", "message": "Host console is only accessible directly on the host computer."})
                        return
                    meta["role"] = "host"
                    meta["player_id"] = None
                elif requested == "tv":
                    if meta.get("is_proxied"):
                        await self._send(ws, {"type": "error", "message": "Town Square TV view is only available locally."})
                        return
                    meta["role"] = "tv"
                    meta["player_id"] = None
                else:
                    meta["role"] = "player"
                    meta["player_id"] = None
                    player = self.find_by_token(msg.get("token"))
                    if player:
                        meta["player_id"] = player["id"]
                await self._send(ws, self.state_for_client(meta))
                if meta["player_id"]:
                    await self.broadcast()
                return

            if action == "ping":
                await self._send(ws, {"type": "pong"})
                return

            if meta["role"] == "tv":
                raise ValueError("TV display is read-only.")

            if action == "join":
                if meta["role"] == "host":
                    raise ValueError("Use the player page to join as a player.")
                await self._act_join(ws, meta, msg)
                return

            # Admin / Host-only actions
            if action in (
                "set_config",
                "shuffle_seats",
                "move_seat",
                "kick_player",
                "add_bot",
                "remove_bot",
                "demo_bot_nominate",
                "start_game",
                "play_again",
                "abort_game",
                "regenerate_code",
                "reset_room",
                "gm_force_resolve_night",
                "gm_force_dawn",
                "gm_close_vote",
                "gm_close_trial",
                "gm_end_day",
                "gm_skip_day",
                "gm_kill",
                "gm_revive",
                "gm_announce",
                "gm_whisper",
                "gm_end_game",
            ):
                self._require_admin(meta)
                self._dispatch_admin_action(action, msg)
                self._save()
                await self.broadcast()
                return

            # Regular Player actions
            pid = meta.get("player_id")
            if not pid:
                raise ValueError("Please log in with the 4-letter room code first.")

            if action == "leave":
                self._act_leave(ws, meta, pid)
            else:
                self._dispatch_player_game_action(meta, pid, action, msg)
                if self.demo_mode and self.engine is not None:
                    run_bot_turns(self.engine, self.bot_ids(), self.rng)

            self._save()
            await self.broadcast()
        except ValueError as exc:
            await self._send(ws, {"type": "error", "message": str(exc)})
        except Exception as exc:
            await self._send(ws, {"type": "error", "message": f"Server error: {exc}"})

    # ------------------------------------------------------------------
    # Lobby & Host Admin Actions
    # ------------------------------------------------------------------

    async def _act_join(self, ws: Any, meta: dict[str, Any], msg: dict[str, Any]) -> None:
        if self.engine is not None:
            raise ValueError("A game is already in progress. Ask the Host when the next round opens!")

        if self.require_room_code:
            code = str(msg.get("code", "")).strip().upper()
            if not secrets.compare_digest(code, self.room_code):
                raise ValueError("Invalid 4-letter room code. Check the Host screen!")

        name = str(msg.get("name", "")).strip()
        if not name:
            raise ValueError("Please enter your name.")
        if len(name) > 20:
            name = name[:20]

        max_p = BOTC_MAX if self.game_type == "botc" else JAVIS_MAX
        if len(self.lobby_players) >= max_p:
            raise ValueError(f"Lobby is full (max {max_p} players).")

        if any(p["name"].lower() == name.lower() for p in self.lobby_players):
            raise ValueError("That name is already taken in this lobby.")

        pid = f"p{self.next_player_num}"
        self.next_player_num += 1
        token = secrets.token_urlsafe(18)
        entry = {"id": pid, "name": name, "token": token, "is_bot": False}

        if self.demo_mode and (self.leader_id is None or self.leader_id in self.bot_ids()):
            self.lobby_players.insert(0, entry)
            self.leader_id = pid
        else:
            self.lobby_players.append(entry)
            if self.leader_id is None:
                self.leader_id = pid

        meta["player_id"] = pid
        self._save()
        await self._send(ws, {"type": "joined", "player_id": pid, "token": token, "name": name, "room_code": self.room_code})
        await self.broadcast()

    def _act_leave(self, ws: Any, meta: dict[str, Any], pid: str) -> None:
        if self.engine is not None:
            raise ValueError("Cannot leave after the game has started.")
        self.lobby_players = [p for p in self.lobby_players if p["id"] != pid]
        meta["player_id"] = None
        if self.leader_id == pid:
            humans = [p["id"] for p in self.lobby_players if not p.get("is_bot")]
            self.leader_id = humans[0] if humans else (self.lobby_players[0]["id"] if self.lobby_players else None)

    def _dispatch_admin_action(self, action: str, msg: dict[str, Any]) -> None:
        if action == "set_config":
            if self.engine is not None:
                raise ValueError("Cannot change settings after game has started.")
            if "game_type" in msg:
                gt = msg["game_type"]
                if gt not in ("botc", "javis"):
                    raise ValueError("Unknown game type.")
                self.game_type = gt
            if "small_game_evil_info" in msg:
                self.config["small_game_evil_info"] = bool(msg["small_game_evil_info"])
            if "misregister_prob" in msg:
                prob = float(msg["misregister_prob"])
                self.config["misregister_prob"] = max(0.0, min(1.0, prob))

        elif action == "shuffle_seats":
            if self.engine is not None:
                raise ValueError("Cannot shuffle seats mid-game.")
            (self.rng or random).shuffle(self.lobby_players)

        elif action == "move_seat":
            if self.engine is not None:
                raise ValueError("Cannot reorder seats mid-game.")
            target_id = msg.get("player_id")
            direction = msg.get("direction")
            idx = next((i for i, p in enumerate(self.lobby_players) if p["id"] == target_id), None)
            if idx is None:
                raise ValueError("Player not found.")
            if direction == "up" and idx > 0:
                self.lobby_players[idx - 1], self.lobby_players[idx] = self.lobby_players[idx], self.lobby_players[idx - 1]
            elif direction == "down" and idx < len(self.lobby_players) - 1:
                self.lobby_players[idx + 1], self.lobby_players[idx] = self.lobby_players[idx], self.lobby_players[idx + 1]

        elif action == "kick_player":
            if self.engine is not None:
                raise ValueError("Cannot kick players mid-game.")
            target_id = msg.get("player_id")
            self.lobby_players = [p for p in self.lobby_players if p["id"] != target_id]
            for cmeta in self.clients.values():
                if cmeta.get("player_id") == target_id:
                    cmeta["player_id"] = None

        elif action == "add_bot":
            self.add_bot_player()

        elif action == "remove_bot":
            self.remove_bot_player()

        elif action == "demo_bot_nominate":
            if self.engine is None:
                raise ValueError("No running game.")
            if not trigger_bot_nomination(self.engine, self.bot_ids(), self.rng):
                raise ValueError("No bot can nominate right now.")

        elif action == "regenerate_code":
            self.room_code = _gen_room_code()

        elif action == "reset_room":
            self.engine = None
            self.lobby_players = []
            self.leader_id = None
            self.room_code = _gen_room_code()
            for cmeta in self.clients.values():
                if cmeta.get("role") == "player":
                    cmeta["player_id"] = None

        elif action == "start_game":
            if self.engine is not None:
                raise ValueError("Game already running.")
            players = [(p["id"], p["name"]) for p in self.lobby_players]
            if self.game_type == "botc":
                self.engine = BotcEngine(
                    players,
                    small_game_evil_info=bool(self.config.get("small_game_evil_info", False)),
                    misregister_prob=float(self.config.get("misregister_prob", 0.5)),
                    rng=self.rng,
                )
            else:
                self.engine = JavisEngine(players, rng=self.rng)
            if self.demo_mode or self.bot_ids():
                run_bot_turns(self.engine, self.bot_ids(), self.rng)

        elif action == "play_again":
            if self.engine is None or self.engine.phase != "game_over":
                raise ValueError("Game is not finished yet.")
            self.engine = None

        elif action == "abort_game":
            if self.engine is None:
                raise ValueError("No running game.")
            self.engine = None

        # ---- In-game GM Total Control Overrides ----
        elif action == "gm_force_resolve_night":
            if self.engine is None:
                raise ValueError("No running game.")
            self.engine.gm_force_resolve_night()
            if self.bot_ids():
                run_bot_turns(self.engine, self.bot_ids(), self.rng)

        elif action == "gm_force_dawn":
            if self.engine is None:
                raise ValueError("No running game.")
            if isinstance(self.engine, BotcEngine):
                self.engine.ready_for_dawn("host", force=True)
            else:
                self.engine.ready_for_day("host", force=True)
            if self.bot_ids():
                run_bot_turns(self.engine, self.bot_ids(), self.rng)

        elif action == "gm_close_vote":
            if not isinstance(self.engine, BotcEngine):
                raise ValueError("Only applies to Blood on the Clocktower votes.")
            self.engine.close_vote()
            if self.bot_ids():
                run_bot_turns(self.engine, self.bot_ids(), self.rng)

        elif action == "gm_close_trial":
            if not isinstance(self.engine, JavisEngine):
                raise ValueError("Only applies to Town of Javis trials.")
            self.engine.close_trial()
            if self.bot_ids():
                run_bot_turns(self.engine, self.bot_ids(), self.rng)

        elif action == "gm_end_day":
            if not isinstance(self.engine, BotcEngine):
                raise ValueError("Only applies to Blood on the Clocktower.")
            self.engine.toggle_end_day_ready("host", force=True)
            if self.bot_ids():
                run_bot_turns(self.engine, self.bot_ids(), self.rng)

        elif action == "gm_skip_day":
            if not isinstance(self.engine, JavisEngine):
                raise ValueError("Only applies to Town of Javis.")
            self.engine.gm_skip_day()
            if self.bot_ids():
                run_bot_turns(self.engine, self.bot_ids(), self.rng)

        elif action == "gm_kill":
            if self.engine is None:
                raise ValueError("No running game.")
            self.engine.gm_kill(str(msg.get("target_id", "")))
            if self.bot_ids():
                run_bot_turns(self.engine, self.bot_ids(), self.rng)

        elif action == "gm_revive":
            if self.engine is None:
                raise ValueError("No running game.")
            self.engine.gm_revive(str(msg.get("target_id", "")))

        elif action == "gm_announce":
            if self.engine is None:
                raise ValueError("No running game.")
            self.engine.gm_announce(str(msg.get("text", "")))

        elif action == "gm_whisper":
            if self.engine is None:
                raise ValueError("No running game.")
            self.engine.gm_whisper(str(msg.get("target_id", "")), str(msg.get("text", "")))

        elif action == "gm_end_game":
            if self.engine is None:
                raise ValueError("No running game.")
            self.engine.gm_end_game(str(msg.get("winner", "")), msg.get("reason"))

    def _dispatch_player_game_action(self, meta: dict[str, Any], pid: str, action: str | None, msg: dict[str, Any]) -> None:
        if self.engine is None:
            raise ValueError("No game is currently running.")

        if isinstance(self.engine, BotcEngine):
            if action == "night_action":
                self.engine.submit_night_action(pid, msg.get("targets"))
            elif action == "ready_dawn":
                force = bool(msg.get("force", False))
                if force:
                    self._require_admin(meta)
                self.engine.ready_for_dawn(pid, force=force)
            elif action == "nominate":
                self.engine.nominate(pid, str(msg.get("target_id", "")))
            elif action == "vote":
                self.engine.cast_vote(pid, str(msg.get("choice", "")))
            elif action == "close_vote":
                if not self._has_admin_authority(meta):
                    raise ValueError("Only the Host can close the vote.")
                self.engine.close_vote()
            elif action == "claim_slayer":
                self.engine.claim_slayer(pid, str(msg.get("target_id", "")))
            elif action == "end_day_ready":
                force = bool(msg.get("force", False))
                if force:
                    self._require_admin(meta)
                self.engine.toggle_end_day_ready(pid, force=force)
            else:
                raise ValueError(f"Unknown action: {action}")
        else:
            if action == "night_action":
                self.engine.submit_night_action(
                    pid,
                    msg.get("targets"),
                    mode=msg.get("mode"),
                    skip=bool(msg.get("skip", False)),
                )
            elif action == "ready_dawn":
                force = bool(msg.get("force", False))
                if force:
                    self._require_admin(meta)
                self.engine.ready_for_day(pid, force=force)
            elif action == "nominate":
                self.engine.nominate(pid, str(msg.get("target_id", "")))
            elif action == "trial_vote":
                self.engine.cast_trial_vote(pid, str(msg.get("verdict", "")))
            elif action == "close_trial":
                self._require_admin(meta)
                self.engine.close_trial()
            elif action == "reveal_mayor":
                self.engine.reveal_mayor(pid)
            elif action == "mafia_chat":
                self.engine.send_mafia_chat(pid, str(msg.get("text", "")))
            else:
                raise ValueError(f"Unknown action: {action}")

    # ------------------------------------------------------------------
    # WebSocket transport helpers
    # ------------------------------------------------------------------

    async def _send(self, ws: Any, payload: dict[str, Any]) -> None:
        try:
            await ws.send(json.dumps(payload))
        except Exception:
            pass

    async def broadcast(self) -> None:
        dead: list[Any] = []
        for ws, meta in list(self.clients.items()):
            try:
                await ws.send(json.dumps(self.state_for_client(meta)))
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.pop(ws, None)

    async def handle_ws(self, ws: Any, _path: str | None = None) -> None:
        headers = _ws_headers(ws)
        remote = getattr(ws, "remote_address", None)
        self.clients[ws] = {
            "role": "player",
            "player_id": None,
            "is_local_host": is_direct_localhost(remote, headers),
            "is_proxied": _has_proxy_headers(headers),
        }
        try:
            async for raw in ws:
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", errors="replace")
                await self.handle_message(ws, raw)
        except websockets.ConnectionClosed:
            pass
        finally:
            had_player = self.clients.pop(ws, {}).get("player_id")
            if had_player:
                await self.broadcast()

    # ------------------------------------------------------------------
    # HTTP GET Router (served on the same port as WebSockets!)
    # ------------------------------------------------------------------

    def handle_http_get(
        self,
        raw_path: str,
        *,
        remote_address: Any = None,
        headers: Any = None,
    ) -> tuple[http.HTTPStatus, list[tuple[str, str]], bytes] | None:
        path = raw_path.split("?", 1)[0]
        if path == "/ws":
            return None

        local_host = is_direct_localhost(remote_address, headers)
        proxied = _has_proxy_headers(headers)

        if path == "/" or path == "/index.html":
            return self._serve_static_file("index.html")

        if path == "/host" or path == "/host.html":
            if not local_host:
                return (
                    http.HTTPStatus.FORBIDDEN,
                    [("Content-Type", "text/plain; charset=utf-8")],
                    b"403 Forbidden: Host Gamemaster Console is only accessible directly on the host computer.",
                )
            return self._serve_static_file("host.html")

        if path == "/tv" or path == "/tv.html":
            if proxied:
                return (
                    http.HTTPStatus.FORBIDDEN,
                    [("Content-Type", "text/plain; charset=utf-8")],
                    b"403 Forbidden: Town Square TV display is only accessible locally.",
                )
            return self._serve_static_file("tv.html")

        if path == "/qr.png":
            body = self.qr_png()
            return (
                http.HTTPStatus.OK,
                [("Content-Type", "image/png"), ("Cache-Control", "no-cache")],
                body,
            )

        if path == "/api/info":
            body = json.dumps(self.info_dict(include_code=local_host)).encode("utf-8")
            return (
                http.HTTPStatus.OK,
                [("Content-Type", "application/json; charset=utf-8"), ("Cache-Control", "no-cache")],
                body,
            )

        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            if "/" in rel or "\\" in rel or ".." in rel or not rel:
                return (http.HTTPStatus.FORBIDDEN, [("Content-Type", "text/plain")], b"Forbidden")
            return self._serve_static_file(rel)

        return (http.HTTPStatus.NOT_FOUND, [("Content-Type", "text/plain")], b"Not Found")

    def _serve_static_file(self, filename: str) -> tuple[http.HTTPStatus, list[tuple[str, str]], bytes]:
        target = (STATIC_DIR / filename).resolve()
        if target.parent != STATIC_DIR.resolve() or not target.is_file():
            return (http.HTTPStatus.NOT_FOUND, [("Content-Type", "text/plain")], b"Not Found")
        ctype = CONTENT_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        body = target.read_bytes()
        return (
            http.HTTPStatus.OK,
            [
                ("Content-Type", ctype),
                ("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0"),
                ("Pragma", "no-cache"),
            ],
            body,
        )


def _uses_modern_websockets_api() -> bool:
    sig = inspect.signature(websockets.serve)
    params = list(sig.parameters.keys())
    return bool(params and params[0] == "handler")


async def start_server(
    room: GameRoom,
    *,
    host: str = "0.0.0.0",
    port: int | None = None,
):
    """Start the dual HTTP + WebSocket server and return the websockets server object."""
    bind_port = room.port if port is None else port

    if _uses_modern_websockets_api():
        from websockets.datastructures import Headers
        from websockets.http11 import Response

        async def process_request_modern(connection: Any, request: Any):
            res = room.handle_http_get(
                request.path,
                remote_address=getattr(connection, "remote_address", None),
                headers=getattr(request, "headers", None),
            )
            if res is None:
                return None
            status, headers, body = res
            return Response(status.value, status.phrase, Headers(headers), body)

        async def ws_handler_modern(ws: Any):
            await room.handle_ws(ws)

        server = await websockets.serve(
            ws_handler_modern,
            host,
            bind_port,
            process_request=process_request_modern,
            ping_interval=20,
            ping_timeout=20,
        )
    else:
        from websockets.legacy.server import WebSocketServerProtocol

        class HostAwareProtocol(WebSocketServerProtocol):
            async def process_request(self, path: str, request_headers: Any):
                return room.handle_http_get(
                    path,
                    remote_address=self.remote_address,
                    headers=request_headers,
                )

        async def ws_handler_legacy(ws: Any, path: str = "/ws"):
            await room.handle_ws(ws, path)

        server = await websockets.serve(
            ws_handler_legacy,
            host,
            bind_port,
            create_protocol=HostAwareProtocol,
            ping_interval=20,
            ping_timeout=20,
        )

    if bind_port == 0 and server.sockets:
        room.port = server.sockets[0].getsockname()[1]

    return server
