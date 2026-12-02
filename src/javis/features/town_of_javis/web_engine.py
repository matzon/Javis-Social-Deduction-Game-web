"""
Fully Autonomous Game Master engine for Town of Javis (25 roles).

Implements deterministic Town of Salem / Mafia night resolution following
RESOLVE_ORDER (Control/Setup -> Buffs/Utility -> Killing -> Information),
Mafia private chat, Mayor reveal & weighted voting, secret trials,
Lovebirds, Poison, Arsonist douse/ignite, Jailor, Witch redirects, Veteran
alerts, Amnesiac remembering, and secondary win conditions.
"""

from __future__ import annotations

import random
from typing import Any

from .game import (
    MAFIA_KILL,
    MAFIA_ROLES,
    MAFIA_UTIL,
    NEUTRAL_BENIGN,
    NEUTRAL_EVIL,
    NEUTRAL_KILL,
    ROLE_SLOTS,
    TOWN_INFO,
    TOWN_KILL,
    TOWN_ROLES,
    TOWN_UTIL,
    check_winner,
    choose_role,
    create_role_pools,
    team_of,
)

MIN_PLAYERS = 6
MAX_PLAYERS = 15

ROLE_DESCRIPTIONS: dict[str, str] = {
    "Sheriff": "Each night, check 1 player to learn if they are Suspicious (Mafia except Godfather, or Serial Killer).",
    "Seer": "Each night, inspect 1 player to learn their role category (Town Info/Kill/Support, Mafia, or Neutral).",
    "Spy": "Each night, you automatically learn which players the Mafia visited.",
    "Tracker": "Each night, follow 1 player to learn who they visited that night.",
    "Jailor": "Each night, jail 1 player (roleblocks & protects them). From Night 2+, you may execute them (3 uses; executing Town loses all uses).",
    "Hunter": "From Night 2+, shoot 1 player (3 bullets; shooting Town loses remaining bullets).",
    "Veteran": "Up to 3 nights, go on alert: you gain defense and kill every player who visits you.",
    "Doctor": "Each night, heal 1 player to block attacks and cure poison (1 self-heal per game).",
    "Priest": "Each night, bless 1 other player to block attacks and cure poison (cannot bless the same player twice in a row).",
    "Guardian Angel": "Protect your assigned target (2 uses) from all attacks and cure poison. You win if they survive to the end.",
    "Mayor": "During the day, reveal yourself as Mayor so your vote counts for 2 (6–8p) or 3 (9+p)!",
    "Godfather": "Leader of the Mafia. You decide the Mafia's target (Mafioso visits if alive). You have basic defense at night and appear Not Suspicious to Sheriff.",
    "Mafioso": "Carry out the Mafia's nightly kill. You take over if the Godfather dies.",
    "Poisoner": "Each night, poison 1 player. They die at the end of the next night unless cured by Doctor, Priest, or Guardian Angel.",
    "Framer": "Each night, frame 1 player so they appear Suspicious/Mafia to investigators tonight.",
    "Blackmailer": "Each night, silence 1 player so they cannot speak the next day.",
    "Consigliere": "Each night, investigate 1 player to learn their exact role.",
    "Amnesiac": "Once per game (from Night 2+), pick a dead player to permanently become their role.",
    "Cupid": "On Night 1, link 2 players as Lovebirds. If one dies, the other immediately dies of heartbreak.",
    "Survivor": "Up to 4 nights, put on a bulletproof vest for defense. Survive to the end to win alongside the winners.",
    "Jester": "Get yourself voted out in a day trial to win!",
    "Executioner": "Get your assigned Town target voted out in a day trial to win! If they die at night, you become a Jester.",
    "Witch": "Each night, control 1 player and force them to target a 2nd player. You also learn their role. Win if alive when Town loses.",
    "Serial Killer": "Each night, kill 1 player. You have basic defense at night. If jailed and not executed, you stab the Jailor!",
    "Arsonist": "Each night, douse 1 player in gas OR ignite to kill all doused players (pierces basic defense & healing). You have basic defense at night.",
}


def role_category_label(role: str) -> str:
    if role in TOWN_INFO:
        return "Town Info"
    if role in TOWN_KILL:
        return "Town Killing"
    if role in TOWN_UTIL:
        return "Town Support"
    if role in MAFIA_ROLES:
        return "Mafia"
    return "Neutral"


def has_basic_defense(role: str) -> bool:
    return role in ("Godfather", "Serial Killer", "Arsonist")


class JavisEngine:
    """Autonomous Town of Javis Game Master."""

    game_type = "javis"

    def __init__(
        self,
        players: list[tuple[str, str]],
        *,
        rng: random.Random | None = None,
        preset_roles: dict[str, str] | None = None,
        preset_targets: dict[str, str] | None = None,
    ):
        if not (MIN_PLAYERS <= len(players) <= MAX_PLAYERS):
            raise ValueError(f"Town of Javis requires {MIN_PLAYERS} to {MAX_PLAYERS} players.")

        self.rng = rng or random.Random()
        self.players: list[str] = [pid for pid, _ in players]
        self.names: dict[str, str] = {pid: name for pid, name in players}

        if preset_roles is not None:
            self.roles: dict[str, str] = dict(preset_roles)
        else:
            roles_list = self._generate_roles(len(self.players))
            self.rng.shuffle(roles_list)
            self.roles = dict(zip(self.players, roles_list))

        self.initial_roles: dict[str, str] = dict(self.roles)
        self.alive: list[str] = list(self.players)

        # Assigned targets for Executioner & Guardian Angel
        self.targets: dict[str, str] = dict(preset_targets or {})
        for pid, role in self.roles.items():
            if pid in self.targets:
                continue
            others = [p for p in self.players if p != pid]
            if role == "Executioner":
                town = [p for p in others if self.roles[p] in TOWN_ROLES]
                self.targets[pid] = self.rng.choice(town or others)
            elif role == "Guardian Angel":
                self.targets[pid] = self.rng.choice(others)

        # Limited-use & persistent role state
        self.uses_left: dict[str, int] = {}
        self.doc_self_healed: dict[str, bool] = {}
        self.priest_last_target: dict[str, str] = {}
        self.jailor_lost_executes: dict[str, bool] = {}
        self.hunter_lost_bullets: dict[str, bool] = {}
        self.mayor_revealed: list[str] = []
        self.lovebirds: list[str] = []             # 2 player ids linked by Cupid
        self.doused: list[str] = []                # player ids doused by Arsonist
        self.poisoned: dict[str, int] = {}         # pid -> night number when poisoned
        self.blackmailed_id: str | None = None
        self.amnesiac_remembered: list[str] = []

        for pid, role in self.roles.items():
            self._init_role_resources(pid, role)

        # Round / phase state
        self.night: int = 0
        self.day: int = 0
        self.phase: str = "setup"
        self.night_submissions: dict[str, dict[str, Any]] = {}
        self.night_ready: list[str] = []
        self.night_briefings: dict[str, list[str]] = {p: [] for p in self.players}

        # Day voting & trials
        self.nominations: dict[str, str] = {}      # voter -> target_id or "skip"
        self.on_trial: str | None = None
        self.trial_votes: dict[str, str] = {}      # voter -> "guilty" | "innocent" | "abstain"
        self.trials_today: int = 0
        self.max_trials_per_day: int = 3

        # Logs, chat, winners
        self.public_log: list[dict[str, Any]] = []
        self.private_logs: dict[str, list[dict[str, Any]]] = {p: [] for p in self.players}
        self.mafia_chat: list[dict[str, Any]] = []
        self.secondary_winners: list[str] = []
        self.winner: str | None = None
        self.win_reason: str | None = None

        # Private opening info
        for pid in self.players:
            role = self.roles[pid]
            team = team_of(role)
            self._add_private(
                pid,
                f"You are Seat {self.seat(pid)}: **{role}** ({team}). {ROLE_DESCRIPTIONS[role]}",
                kind="role",
            )
            if team == "Mafia":
                mates = [
                    f"{self.label(o)} ({self.roles[o]})"
                    for o in self.players
                    if o != pid and team_of(self.roles[o]) == "Mafia"
                ]
                self._add_private(
                    pid,
                    "Mafia teammates: " + (", ".join(mates) if mates else "none (you are alone)"),
                    kind="role",
                )
            if role == "Executioner":
                self._add_private(pid, f"Your Executioner target is **{self.label(self.targets[pid])}**.", kind="role")
            elif role == "Guardian Angel":
                self._add_private(pid, f"Your Guardian Angel target is **{self.label(self.targets[pid])}**.", kind="role")

        self._start_night()

    def _init_role_resources(self, pid: str, role: str) -> None:
        if role == "Jailor":
            self.uses_left[pid] = 3
        elif role == "Hunter":
            self.uses_left[pid] = 3
        elif role == "Veteran":
            self.uses_left[pid] = 3
        elif role == "Guardian Angel":
            self.uses_left[pid] = 2
        elif role == "Survivor":
            self.uses_left[pid] = 4

    def _generate_roles(self, n: int) -> list[str]:
        # Deterministic version of TownOfJavis2.generate_roles using self.rng
        role_pools = create_role_pools()
        role_slots = ROLE_SLOTS[n]
        roles = []
        killing_neutral_present = False
        for role_type in role_slots:
            if role_type == "town_info":
                role = self.rng.choice(role_pools["town_info"])
                role_pools["town_info"].remove(role)
            elif role_type == "town_util":
                role = self.rng.choice(role_pools["town_util"])
                role_pools["town_util"].remove(role)
            elif role_type == "town_kill":
                role = self.rng.choice(role_pools["town_kill"])
                role_pools["town_kill"].remove(role)
            elif role_type == "mafia_kill":
                if n < 9:
                    role = "Mafioso"
                else:
                    role = role_pools["mafia_kill"].pop(0)
            elif role_type == "mafia_util":
                role = self.rng.choice(role_pools["mafia_util"])
                role_pools["mafia_util"].remove(role)
            elif role_type == "neutral":
                if n < 9 or killing_neutral_present:
                    nt = self.rng.randint(1, 2)
                else:
                    nt = self.rng.randint(1, 3)
                if nt == 1:
                    role = self.rng.choice(role_pools["neutral_benign"])
                    role_pools["neutral_benign"].remove(role)
                elif nt == 2:
                    role = self.rng.choice(role_pools["neutral_evil"])
                    role_pools["neutral_evil"].remove(role)
                else:
                    role = self.rng.choice(role_pools["neutral_kill"])
                    role_pools["neutral_kill"].remove(role)
                    killing_neutral_present = True
            else:
                role, killing_neutral_present = choose_role(role_type, n, role_pools, killing_neutral_present)
            roles.append(role)
        return roles

    # ------------------------------------------------------------------
    # Basic helpers
    # ------------------------------------------------------------------

    def seat(self, pid: str) -> int:
        return self.players.index(pid) + 1

    def label(self, pid: str) -> str:
        return f"#{self.seat(pid)} {self.names[pid]}"

    def vote_weight(self, pid: str) -> int:
        if pid in self.mayor_revealed and self.roles[pid] == "Mayor":
            return 3 if len(self.players) >= 9 else 2
        return 1

    def _add_public(self, text: str, kind: str = "info") -> None:
        self.public_log.append({
            "phase": self.phase,
            "day": self.day,
            "night": self.night,
            "kind": kind,
            "text": text,
        })

    def _add_private(self, pid: str, text: str, kind: str = "info") -> None:
        self.private_logs[pid].append({
            "phase": self.phase,
            "day": self.day,
            "night": self.night,
            "kind": kind,
            "text": text,
        })

    def _add_briefing(self, pid: str, text: str) -> None:
        self.night_briefings[pid].append(text)
        self._add_private(pid, text, kind="night")

    # ------------------------------------------------------------------
    # Mafia Private Chat
    # ------------------------------------------------------------------

    def send_mafia_chat(self, pid: str, text: str) -> None:
        if pid not in self.players or team_of(self.roles[pid]) != "Mafia":
            raise ValueError("Only Mafia members can use Mafia chat.")
        if pid not in self.alive:
            raise ValueError("Dead players cannot send Mafia chat.")
        clean = text.strip()[:280]
        if not clean:
            return
        self.mafia_chat.append({
            "sender_id": pid,
            "sender": self.label(pid),
            "role": self.roles[pid],
            "text": clean,
        })
        if len(self.mafia_chat) > 60:
            self.mafia_chat = self.mafia_chat[-60:]

    # ------------------------------------------------------------------
    # Night phase prompts & submission
    # ------------------------------------------------------------------

    def _night_prompt_for(self, pid: str) -> dict[str, Any]:
        if pid not in self.alive:
            return {"type": "wait", "title": f"Night {self.night}", "prompt": "You are dead. Watch how the town plays out."}

        role = self.roles[pid]
        alive_others = [p for p in self.alive if p != pid]
        alive_non_mafia = [p for p in self.alive if team_of(self.roles[p]) != "Mafia"]
        dead_players = [p for p in self.players if p not in self.alive]

        if role == "Cupid":
            if self.night == 1 and not self.lovebirds:
                return {
                    "type": "pick_players",
                    "picks": 2,
                    "allow_skip": False,
                    "allowed": list(self.alive),
                    "title": "Night 1 — Cupid",
                    "prompt": "Choose 2 players to link as Lovebirds for the entire game.",
                }
            return {"type": "decoy", "title": f"Night {self.night}", "prompt": "Your Lovebirds are already linked. Tap to confirm ready."}

        if role == "Witch":
            return {
                "type": "pick_players",
                "picks": 2,
                "allow_skip": True,
                "allowed": list(self.alive),
                "first_excludes_self": True,
                "title": f"Night {self.night} — Witch",
                "prompt": "Pick 1st player to control, then 2nd player as their new target (or Skip).",
            }

        if role == "Jailor":
            can_exec = self.night > 1 and self.uses_left.get(pid, 0) > 0 and not self.jailor_lost_executes.get(pid, False)
            return {
                "type": "pick_players",
                "picks": 1,
                "allow_skip": True,
                "allowed": alive_others,
                "modes": (
                    [{"id": "jail", "label": "Jail (Block & Protect)"}, {"id": "execute", "label": f"Jail & Execute ({self.uses_left.get(pid, 0)} left)"}]
                    if can_exec
                    else [{"id": "jail", "label": "Jail (Block & Protect)"}]
                ),
                "title": f"Night {self.night} — Jailor",
                "prompt": "Choose 1 player to jail tonight (blocks their action and protects them).",
            }

        if role == "Arsonist":
            modes = [{"id": "douse", "label": "Douse 1 player"}]
            if any(p in self.alive for p in self.doused):
                doused_count = sum(1 for p in self.doused if p in self.alive)
                modes.append({"id": "ignite", "label": f"Ignite all doused ({doused_count})"})
            return {
                "type": "ars_action",
                "allowed": alive_others,
                "modes": modes,
                "allow_skip": True,
                "title": f"Night {self.night} — Arsonist",
                "prompt": "Douse a player in gas, or Ignite all doused players!",
            }

        if role == "Veteran":
            left = self.uses_left.get(pid, 0)
            if left > 0:
                return {
                    "type": "toggle_self",
                    "action_id": "alert",
                    "action_label": f"Go on Alert ({left} left)",
                    "skip_label": "Rest tonight",
                    "title": f"Night {self.night} — Veteran",
                    "prompt": "Go on alert to gain defense and kill every visitor tonight?",
                }
            return {"type": "decoy", "title": f"Night {self.night} — Veteran", "prompt": "No alerts left. Tap to confirm ready."}

        if role == "Survivor":
            left = self.uses_left.get(pid, 0)
            if left > 0:
                return {
                    "type": "toggle_self",
                    "action_id": "vest",
                    "action_label": f"Put on Vest ({left} left)",
                    "skip_label": "Save vest",
                    "title": f"Night {self.night} — Survivor",
                    "prompt": "Put on a vest tonight for protection against basic attacks?",
                }
            return {"type": "decoy", "title": f"Night {self.night} — Survivor", "prompt": "No vests left. Tap to confirm ready."}

        if role == "Guardian Angel":
            left = self.uses_left.get(pid, 0)
            target = self.targets.get(pid)
            if left > 0 and target in self.alive:
                return {
                    "type": "toggle_self",
                    "action_id": "protect",
                    "action_label": f"Protect {self.label(target)} ({left} left)",
                    "skip_label": "Save protection",
                    "title": f"Night {self.night} — Guardian Angel",
                    "prompt": f"Protect your target ({self.label(target)}) from all attacks & cure poison tonight?",
                }
            return {"type": "decoy", "title": f"Night {self.night} — Guardian Angel", "prompt": "Tap to confirm ready."}

        if role == "Doctor":
            allowed = list(self.alive) if not self.doc_self_healed.get(pid, False) else alive_others
            return {
                "type": "pick_players",
                "picks": 1,
                "allow_skip": True,
                "allowed": allowed,
                "title": f"Night {self.night} — Doctor",
                "prompt": "Choose 1 player to heal tonight (blocks attacks & cures poison).",
            }

        if role == "Priest":
            last = self.priest_last_target.get(pid)
            allowed = [p for p in alive_others if p != last] or alive_others
            return {
                "type": "pick_players",
                "picks": 1,
                "allow_skip": True,
                "allowed": allowed,
                "title": f"Night {self.night} — Priest",
                "prompt": "Choose 1 other player to bless tonight (cannot bless the same player twice in a row).",
            }

        if role == "Hunter":
            left = self.uses_left.get(pid, 0)
            if self.night > 1 and left > 0 and not self.hunter_lost_bullets.get(pid, False):
                return {
                    "type": "pick_players",
                    "picks": 1,
                    "allow_skip": True,
                    "allowed": alive_others,
                    "title": f"Night {self.night} — Hunter",
                    "prompt": f"Choose 1 player to shoot ({left} bullets left), or Skip.",
                }
            return {"type": "decoy", "title": f"Night {self.night} — Hunter", "prompt": "Hold fire tonight. Tap to confirm ready."}

        if role == "Amnesiac":
            if self.night > 1 and dead_players and pid not in self.amnesiac_remembered:
                return {
                    "type": "pick_players",
                    "picks": 1,
                    "allow_skip": True,
                    "allowed": dead_players,
                    "title": f"Night {self.night} — Amnesiac",
                    "prompt": "Choose a dead player to permanently become their role (or Skip).",
                }
            return {"type": "decoy", "title": f"Night {self.night} — Amnesiac", "prompt": "Wait until someone dies to remember their role. Tap ready."}

        if role in ("Godfather", "Mafioso"):
            return {
                "type": "pick_players",
                "picks": 1,
                "allow_skip": True,
                "allowed": alive_non_mafia or alive_others,
                "title": f"Night {self.night} — {role}",
                "prompt": "Choose the Mafia's kill target tonight (Godfather overrides Mafioso if both alive).",
            }

        if role in ("Poisoner", "Framer", "Blackmailer", "Consigliere"):
            action_verb = {
                "Poisoner": "poison (dies next night unless cured)",
                "Framer": "frame as suspicious/Mafia tonight",
                "Blackmailer": "silence tomorrow",
                "Consigliere": "inspect to learn their exact role",
            }[role]
            return {
                "type": "pick_players",
                "picks": 1,
                "allow_skip": True,
                "allowed": alive_non_mafia or alive_others,
                "title": f"Night {self.night} — {role}",
                "prompt": f"Choose 1 player to {action_verb}.",
            }

        if role == "Serial Killer":
            return {
                "type": "pick_players",
                "picks": 1,
                "allow_skip": True,
                "allowed": alive_others,
                "title": f"Night {self.night} — Serial Killer",
                "prompt": "Choose 1 player to kill tonight.",
            }

        if role in ("Sheriff", "Seer", "Tracker"):
            verb = {
                "Sheriff": "check if they are Suspicious",
                "Seer": "learn their role category",
                "Tracker": "follow and see who they visit",
            }[role]
            return {
                "type": "pick_players",
                "picks": 1,
                "allow_skip": True,
                "allowed": alive_others,
                "title": f"Night {self.night} — {role}",
                "prompt": f"Choose 1 player to {verb}.",
            }

        # Spy, Mayor, Jester, Executioner -> decoy ready button
        return {
            "type": "decoy",
            "title": f"Night {self.night}",
            "prompt": "Tap below to confirm you are ready (everyone taps at night so abilities stay secret).",
        }

    def _start_night(self) -> None:
        self.night += 1
        self.phase = "night_actions"
        self.night_submissions = {}
        self.night_ready = []
        self.night_briefings = {p: [] for p in self.players}
        self.blackmailed_id = None
        self._add_public(f"Night {self.night} falls. Everyone check your phone!", kind="phase")

    def submit_night_action(
        self,
        pid: str,
        targets: list[str] | None = None,
        *,
        mode: str | None = None,
        skip: bool = False,
    ) -> None:
        if self.phase != "night_actions":
            raise ValueError("Not currently in night actions phase.")
        if pid not in self.alive:
            raise ValueError("Dead players cannot act at night.")

        prompt = self._night_prompt_for(pid)
        ptype = prompt["type"]
        targets = list(targets or [])

        if ptype == "decoy":
            self.night_submissions[pid] = {"skip": True, "targets": [], "mode": None}
        elif ptype == "toggle_self":
            if skip or mode == "skip":
                self.night_submissions[pid] = {"skip": True, "targets": [], "mode": "skip"}
            else:
                self.night_submissions[pid] = {"skip": False, "targets": [pid], "mode": prompt["action_id"]}
        elif ptype == "ars_action":
            if skip or mode == "skip":
                self.night_submissions[pid] = {"skip": True, "targets": [], "mode": "skip"}
            elif mode == "ignite":
                self.night_submissions[pid] = {"skip": False, "targets": [], "mode": "ignite"}
            else:
                if len(targets) != 1 or targets[0] not in prompt["allowed"]:
                    raise ValueError("Choose 1 valid player to douse.")
                self.night_submissions[pid] = {"skip": False, "targets": targets, "mode": "douse"}
        elif ptype == "pick_players":
            if skip and prompt.get("allow_skip", True):
                self.night_submissions[pid] = {"skip": True, "targets": [], "mode": "skip"}
            else:
                picks = prompt["picks"]
                allowed = set(prompt["allowed"])
                if len(targets) != picks:
                    raise ValueError(f"Choose exactly {picks} player(s).")
                if picks == 2 and not prompt.get("first_excludes_self") and len(set(targets)) != 2:
                    raise ValueError("Choose 2 distinct players.")
                if prompt.get("first_excludes_self") and targets[0] == pid:
                    raise ValueError("You cannot control yourself.")
                if not all(t in allowed for t in targets):
                    raise ValueError("Invalid target selection.")
                chosen_mode = mode
                if "modes" in prompt:
                    valid_modes = {m["id"] for m in prompt["modes"]}
                    chosen_mode = mode if mode in valid_modes else prompt["modes"][0]["id"]
                self.night_submissions[pid] = {"skip": False, "targets": targets, "mode": chosen_mode}

        if all(p in self.night_submissions for p in self.alive):
            self._resolve_night()

    # ------------------------------------------------------------------
    # Night Resolution Engine (Control -> Buffs -> Killing -> Info)
    # ------------------------------------------------------------------

    def _resolve_night(self) -> None:
        # Working maps for tonight
        jailed: set[str] = set()
        jailor_of: dict[str, str] = {}
        jailor_exec_targets: list[tuple[str, str]] = []  # (jailor_id, prisoner_id)
        roleblocked: set[str] = set()
        redirects: dict[str, str] = {}                   # controlled_pid -> new_target_pid
        framed: set[str] = set()
        healed: set[str] = set()                         # basic attack protection + poison cure
        healers_of: dict[str, list[str]] = {}            # target -> [doctor/priest ids]
        ga_protected: set[str] = set()                   # powerful protection + poison cure
        basic_defense_tonight: set[str] = set()          # Survivor vest / Veteran alert / natural basic defense
        veterans_on_alert: set[str] = set()
        visits: dict[str, list[str]] = {p: [] for p in self.alive}  # visitor -> [targets visited]
        mafia_visits: list[str] = []
        attacks: dict[str, list[dict[str, Any]]] = {}    # target -> list of {attacker, power, reason}
        pending_amnesiac: list[tuple[str, str]] = []     # (amnesiac_id, dead_pid)

        def add_attack(target: str, attacker: str, power: str, reason: str) -> None:
            attacks.setdefault(target, []).append({"attacker": attacker, "power": power, "reason": reason})

        def record_visit(visitor: str, target: str) -> None:
            if target not in visits.setdefault(visitor, []):
                visits[visitor].append(target)
            if team_of(self.roles[visitor]) == "Mafia":
                mafia_visits.append(target)

        def effective_target(actor: str) -> str | None:
            if actor in redirects:
                return redirects[actor]
            sub = self.night_submissions.get(actor)
            if not sub or sub.get("skip") or not sub.get("targets"):
                return None
            return sub["targets"][0]

        # Natural basic defense
        for p in self.alive:
            if has_basic_defense(self.roles[p]):
                basic_defense_tonight.add(p)

        # ---- STAGE 1: CONTROL / SETUP ----

        # 1a. Jailor (overrides everything on prisoner)
        for pid in self.alive:
            if self.roles[pid] != "Jailor":
                continue
            sub = self.night_submissions.get(pid)
            if not sub or sub.get("skip") or not sub.get("targets"):
                continue
            prisoner = sub["targets"][0]
            jailed.add(prisoner)
            roleblocked.add(prisoner)
            jailor_of[prisoner] = pid
            self._add_briefing(prisoner, "You were **jailed** tonight! Your night ability could not be used, and you were protected from outside attacks.")
            if sub.get("mode") == "execute" and self.night > 1 and self.uses_left.get(pid, 0) > 0 and not self.jailor_lost_executes.get(pid, False):
                self.uses_left[pid] -= 1
                jailor_exec_targets.append((pid, prisoner))
                add_attack(prisoner, pid, "unstoppable", "executed by the Jailor")
            else:
                # Serial Killer stabs Jailor if jailed and not executed!
                if self.roles[prisoner] == "Serial Killer":
                    add_attack(pid, prisoner, "basic", "stabbed by the Serial Killer you jailed")
                    self._add_briefing(prisoner, "You stabbed the Jailor who jailed you!")

        # 1b. Veteran Alert (active unless jailed!)
        for pid in self.alive:
            if self.roles[pid] == "Veteran" and pid not in roleblocked:
                sub = self.night_submissions.get(pid)
                if sub and not sub.get("skip") and sub.get("mode") == "alert" and self.uses_left.get(pid, 0) > 0:
                    self.uses_left[pid] -= 1
                    veterans_on_alert.add(pid)
                    basic_defense_tonight.add(pid)
                    self._add_briefing(pid, "You went on **alert** tonight.")

        # 1c. Cupid (Night 1)
        for pid in self.alive:
            if self.roles[pid] == "Cupid" and self.night == 1 and not self.lovebirds and pid not in roleblocked:
                sub = self.night_submissions.get(pid)
                if sub and len(sub.get("targets", [])) == 2:
                    a, b = sub["targets"]
                    self.lovebirds = [a, b]
                    self._add_briefing(pid, f"You linked **{self.label(a)}** and **{self.label(b)}** as Lovebirds!")
                    self._add_briefing(a, f"Cupid linked you as **Lovebirds** with **{self.label(b)}**! If one dies, both die.")
                    self._add_briefing(b, f"Cupid linked you as **Lovebirds** with **{self.label(a)}**! If one dies, both die.")

        # 1d. Witch (redirects victim -> new_target, learns victim's role)
        for pid in self.alive:
            if self.roles[pid] == "Witch" and pid not in roleblocked:
                sub = self.night_submissions.get(pid)
                if sub and not sub.get("skip") and len(sub.get("targets", [])) == 2:
                    victim, new_t = sub["targets"]
                    record_visit(pid, victim)
                    if victim in jailed:
                        self._add_briefing(pid, f"Your target ({self.label(victim)}) was in jail — your control failed.")
                    else:
                        redirects[victim] = new_t
                        self._add_briefing(pid, f"You controlled **{self.label(victim)}** (role: **{self.roles[victim]}**) to target **{self.label(new_t)}**.")
                        self._add_briefing(victim, "A **Witch** controlled your actions tonight!")

        # 1e. Framer, Blackmailer, Poisoner
        for pid in self.alive:
            if pid in roleblocked:
                continue
            role = self.roles[pid]
            if role not in ("Framer", "Blackmailer", "Poisoner"):
                continue
            target = effective_target(pid)
            if not target:
                continue
            record_visit(pid, target)
            if target in jailed:
                self._add_briefing(pid, f"{self.label(target)} was in jail — your ability had no effect.")
                continue
            if role == "Framer":
                framed.add(target)
                self._add_briefing(pid, f"You framed **{self.label(target)}** tonight.")
            elif role == "Blackmailer":
                self.blackmailed_id = target
                self._add_briefing(pid, f"You blackmailed **{self.label(target)}** for tomorrow.")
                self._add_briefing(target, "**YOU ARE BLACKMAILED!** You may not speak during tomorrow's day phase.")
            elif role == "Poisoner":
                self.poisoned[target] = self.night
                self._add_briefing(pid, f"You poisoned **{self.label(target)}**.")
                self._add_briefing(target, "You were **poisoned**! You will die at the end of tomorrow night unless cured.")

        # ---- STAGE 2: BUFFS / UTILITY ----

        for pid in self.alive:
            role = self.roles[pid]
            sub = self.night_submissions.get(pid)
            if pid in roleblocked:
                if role == "Priest":
                    self.priest_last_target.pop(pid, None)
                continue
            if (not sub or sub.get("skip")) and pid not in redirects:
                if role == "Priest":
                    self.priest_last_target.pop(pid, None)
                continue

            if role == "Survivor":
                if self.uses_left.get(pid, 0) > 0:
                    self.uses_left[pid] -= 1
                    basic_defense_tonight.add(pid)
                    self._add_briefing(pid, "You put on a bulletproof vest tonight.")

            elif role == "Guardian Angel":
                target = self.targets.get(pid)
                if self.uses_left.get(pid, 0) > 0 and target in self.alive:
                    self.uses_left[pid] -= 1
                    ga_protected.add(target)
                    healed.add(target)
                    healers_of.setdefault(target, []).append(pid)
                    if target in self.poisoned:
                        del self.poisoned[target]
                    self._add_briefing(pid, f"You protected **{self.label(target)}** tonight!")
                    self._add_briefing(target, "Your **Guardian Angel** watched over you tonight!")

            elif role == "Doctor":
                target = effective_target(pid)
                if target:
                    if target == pid:
                        if self.doc_self_healed.get(pid, False):
                            continue
                        self.doc_self_healed[pid] = True
                    else:
                        record_visit(pid, target)
                    healed.add(target)
                    healers_of.setdefault(target, []).append(pid)
                    if target in self.poisoned:
                        del self.poisoned[target]
                        self._add_briefing(target, "A Doctor cured your poison!")

            elif role == "Priest":
                target = effective_target(pid)
                if target and target != pid:
                    record_visit(pid, target)
                    self.priest_last_target[pid] = target
                    healed.add(target)
                    healers_of.setdefault(target, []).append(pid)
                    if target in self.poisoned:
                        del self.poisoned[target]
                        self._add_briefing(target, "A Priest cured your poison!")

            elif role == "Amnesiac":
                target = sub["targets"][0] if sub.get("targets") else None
                if target and target not in self.alive and pid not in self.amnesiac_remembered:
                    pending_amnesiac.append((pid, target))

        # ---- STAGE 3: KILLING ----

        # 3a. Mafia Kill (Godfather directs Mafioso if both alive & unjailed)
        gf = next((p for p in self.alive if self.roles[p] == "Godfather"), None)
        maf = next((p for p in self.alive if self.roles[p] == "Mafioso"), None)
        mafia_target = None
        mafia_visitor = None

        if gf and gf not in roleblocked:
            gf_t = effective_target(gf)
            if gf_t:
                mafia_target = gf_t
                mafia_visitor = maf if (maf and maf not in roleblocked) else gf
        if mafia_target is None and maf and maf not in roleblocked:
            maf_t = effective_target(maf)
            if maf_t:
                mafia_target = maf_t
                mafia_visitor = maf

        if mafia_target and mafia_visitor:
            record_visit(mafia_visitor, mafia_target)
            add_attack(mafia_target, mafia_visitor, "basic", "killed by the Mafia")

        # 3b. Serial Killer
        for pid in self.alive:
            if self.roles[pid] == "Serial Killer" and pid not in roleblocked:
                target = effective_target(pid)
                if target:
                    record_visit(pid, target)
                    add_attack(target, pid, "basic", "stabbed by the Serial Killer")

        # 3c. Arsonist
        for pid in self.alive:
            if self.roles[pid] == "Arsonist" and pid not in roleblocked:
                sub = self.night_submissions.get(pid)
                if (not sub or sub.get("skip")) and pid not in redirects:
                    continue
                if sub and sub.get("mode") == "ignite" and pid not in redirects:
                    ignited_any = False
                    for dp in list(self.doused):
                        if dp in self.alive:
                            add_attack(dp, pid, "unstoppable", "incinerated by the Arsonist")
                            ignited_any = True
                    self.doused = []
                    self._add_briefing(pid, "You **ignited** all doused players!" if ignited_any else "You tried to ignite, but nobody alive was doused.")
                else:
                    target = effective_target(pid)
                    if target:
                        record_visit(pid, target)
                        if target not in jailed:
                            if target not in self.doused:
                                self.doused.append(target)
                            self._add_briefing(pid, f"You doused **{self.label(target)}** in gas.")

        # 3d. Hunter
        for pid in self.alive:
            if self.roles[pid] == "Hunter" and pid not in roleblocked and self.night > 1:
                if self.uses_left.get(pid, 0) > 0 and not self.hunter_lost_bullets.get(pid, False):
                    target = effective_target(pid)
                    if target:
                        self.uses_left[pid] -= 1
                        record_visit(pid, target)
                        add_attack(target, pid, "basic", "shot by the Hunter")
                        if team_of(self.roles[target]) == "Town":
                            self.hunter_lost_bullets[pid] = True
                            self._add_briefing(pid, "You shot a Town member! You lose your remaining bullets.")

        # 3e. Information visits (recorded BEFORE Veteran check so visitors to Veteran die!)
        info_targets: dict[str, str] = {}
        for pid in self.alive:
            if pid in roleblocked:
                continue
            role = self.roles[pid]
            if role in ("Sheriff", "Seer", "Tracker", "Consigliere"):
                target = effective_target(pid)
                if target:
                    record_visit(pid, target)
                    info_targets[pid] = target

        # 3f. Veteran kills EVERY visitor!
        for vet in veterans_on_alert:
            for visitor, vtargets in visits.items():
                if visitor != vet and vet in vtargets:
                    add_attack(visitor, vet, "powerful", "shot by the Veteran on alert")
                    self._add_briefing(vet, "You shot someone who visited you on alert!")

        # 3g. Resolve all attacks against defenses/heals/jail
        night_deaths: list[tuple[str, str]] = []
        killed_ids: set[str] = set()

        for target, att_list in attacks.items():
            if target not in self.alive:
                continue
            for att in att_list:
                power = att["power"]
                attacker = att["attacker"]
                # Jailed players are immune to everything except their Jailor's execution
                if target in jailed and attacker != jailor_of.get(target):
                    self._add_briefing(attacker, f"Your target ({self.label(target)}) was in jail!")
                    continue
                # Guardian Angel protects against everything (except Jailor execute)
                if target in ga_protected and attacker != jailor_of.get(target):
                    self._add_briefing(target, "You were attacked, but your Guardian Angel saved you!")
                    continue
                # Powerful / Unstoppable attacks
                if power == "basic":
                    if target in healed:
                        self._add_briefing(target, "You were attacked, but someone healed/blessed you!")
                        for h in healers_of.get(target, []):
                            self._add_briefing(h, f"Your target ({self.label(target)}) was attacked tonight — you saved them!")
                        continue
                    if target in basic_defense_tonight:
                        self._add_briefing(target, "Someone attacked you, but your defense saved you!")
                        self._add_briefing(attacker, f"Your target ({self.label(target)}) had defense too strong to kill!")
                        continue
                elif power == "powerful":
                    # Veteran's powerful attack is blocked only by healed or GA (not basic defense)
                    if target in healed:
                        self._add_briefing(target, "You were attacked, but someone healed/blessed you!")
                        for h in healers_of.get(target, []):
                            self._add_briefing(h, f"Your target ({self.label(target)}) was attacked tonight — you saved them!")
                        continue

                if target not in killed_ids:
                    killed_ids.add(target)
                    night_deaths.append((target, att["reason"]))

        # Check Jailor executing a Town member
        for jid, prisoner in jailor_exec_targets:
            if prisoner in killed_ids and team_of(self.roles[prisoner]) == "Town":
                self.jailor_lost_executes[jid] = True
                self._add_briefing(jid, "You executed a Town member! You have lost all remaining executions.")

        # 3h. Poison expiration (poisoned on a PREVIOUS night and not cured tonight)
        for pid, pnight in list(self.poisoned.items()):
            if pnight < self.night and pid in self.alive:
                del self.poisoned[pid]
                if pid not in killed_ids:
                    killed_ids.add(pid)
                    night_deaths.append((pid, "succumbed to poison"))

        # ---- STAGE 4: INFORMATION ----
        for pid, target in info_targets.items():
            role = self.roles[pid]
            if role == "Sheriff":
                trole = self.roles[target]
                suspicious = (
                    (team_of(trole) == "Mafia" and trole != "Godfather")
                    or trole == "Serial Killer"
                    or target in framed
                )
                verdict = "SUSPICIOUS" if suspicious else "NOT suspicious"
                self._add_briefing(pid, f"**Sheriff:** {self.label(target)} seems **{verdict}**.")
            elif role == "Seer":
                cat = "Mafia" if target in framed else role_category_label(self.roles[target])
                self._add_briefing(pid, f"**Seer:** {self.label(target)} registers as **{cat}**.")
            elif role == "Tracker":
                tvisits = visits.get(target, [])
                if tvisits:
                    vstr = ", ".join(self.label(v) for v in tvisits)
                    self._add_briefing(pid, f"**Tracker:** {self.label(target)} visited **{vstr}** tonight.")
                else:
                    self._add_briefing(pid, f"**Tracker:** {self.label(target)} stayed home (visited nobody).")
            elif role == "Consigliere":
                self._add_briefing(pid, f"**Consigliere:** {self.label(target)} is the **{self.roles[target]}**.")

        # Spy automatic info
        for pid in self.alive:
            if self.roles[pid] == "Spy" and pid not in roleblocked:
                unique_mv = sorted(set(mafia_visits), key=lambda p: self.seat(p))
                if unique_mv:
                    vstr = ", ".join(self.label(v) for v in unique_mv)
                    self._add_briefing(pid, f"**Spy:** The Mafia visited: **{vstr}**.")
                else:
                    self._add_briefing(pid, "**Spy:** The Mafia made no visits tonight.")

        # ---- APPLY DEATHS & AMNESIAC ----
        death_messages: list[str] = []
        for pid, reason in night_deaths:
            death_messages.extend(self._apply_death(pid, reason=reason, by_vote=False))

        # Apply Amnesiac remembering (if Amnesiac survived tonight)
        for amn_id, dead_pid in pending_amnesiac:
            if amn_id in self.alive:
                new_role = self.roles[dead_pid]
                self.roles[amn_id] = new_role
                self.amnesiac_remembered.append(amn_id)
                self._init_role_resources(amn_id, new_role)
                if new_role == "Executioner":
                    town = [p for p in self.alive if p != amn_id and self.roles[p] in TOWN_ROLES]
                    self.targets[amn_id] = self.rng.choice(town or [p for p in self.alive if p != amn_id])
                elif new_role == "Guardian Angel":
                    self.targets[amn_id] = self.rng.choice([p for p in self.alive if p != amn_id])
                self._add_briefing(amn_id, f"You remembered you were the **{new_role}** ({team_of(new_role)})!")
                self._add_public(f"An **Amnesiac** has remembered that they were the **{new_role}**!", kind="ability")

        if death_messages:
            for msg in death_messages:
                self._add_public(msg, kind="death")
        else:
            self._add_public(f"Night {self.night} ended with **no deaths**!", kind="info")

        # Check winner right after night deaths
        if self._check_and_finish():
            return

        # Enter night_results briefing phase
        self.phase = "night_results"
        self.night_ready = []
        for pid in self.players:
            if not self.night_briefings[pid]:
                self.night_briefings[pid].append(
                    "Nothing unusual happened to you tonight." if pid in self.alive else "You are dead. Waiting for day."
                )

    def _apply_death(self, pid: str, *, reason: str, by_vote: bool) -> list[str]:
        """Remove a player, reveal role, cascade Lovebirds & Executioner->Jester."""
        if pid not in self.alive:
            return []
        self.alive.remove(pid)
        role = self.roles[pid]
        msgs = [f"**{self.label(pid)}** died ({reason}). They were the **{role}**."]

        # Jester & Executioner vote wins
        if by_vote:
            if role == "Jester":
                msgs.append(f"The Jester ({self.label(pid)}) got lynched — **Jester wins!** (Game continues.)")
                self.secondary_winners.append(f"Jester ({self.label(pid)})")
            for ex, target in list(self.targets.items()):
                if target == pid and self.roles.get(ex) == "Executioner":
                    msgs.append(f"Executioner ({self.label(ex)}) got their target lynched — **Executioner wins!** (Game continues.)")
                    self.secondary_winners.append(f"Executioner ({self.label(ex)})")
        else:
            # If Executioner's target dies at night, Executioner becomes Jester
            for ex, target in list(self.targets.items()):
                if target == pid and ex in self.alive and self.roles.get(ex) == "Executioner":
                    self.roles[ex] = "Jester"
                    self._add_briefing(ex, "Your Executioner target died at night! You have become a **Jester** — get yourself voted out to win!")

        # Lovebirds heartbreak cascade
        if pid in self.lovebirds:
            partner = next((p for p in self.lovebirds if p != pid), None)
            if partner and partner in self.alive:
                msgs.extend(self._apply_death(partner, reason=f"died of heartbreak over {self.label(pid)}", by_vote=False))

        # Promote a living Mafia Support member to Mafioso if no Mafia Killer remains
        if role in MAFIA_KILL:
            has_mafia_killer = any(self.roles[p] in MAFIA_KILL for p in self.alive)
            if not has_mafia_killer:
                util_mafia = [p for p in self.alive if self.roles[p] in MAFIA_UTIL]
                if util_mafia:
                    promoted = util_mafia[0]
                    old_r = self.roles[promoted]
                    self.roles[promoted] = "Mafioso"
                    self._add_briefing(
                        promoted,
                        f"All Mafia killers are dead! You have been promoted from **{old_r}** to **Mafioso**.",
                    )

        return msgs

    # ------------------------------------------------------------------
    # Dawn & Day Actions (Mayor Reveal, Nominations, Secret Trial)
    # ------------------------------------------------------------------

    def ready_for_day(self, pid: str, *, force: bool = False) -> None:
        if self.phase != "night_results":
            raise ValueError("Not currently in night results phase.")
        if not force:
            if pid not in self.players:
                raise ValueError("Unknown player.")
            if pid not in self.night_ready:
                self.night_ready.append(pid)
            if not set(self.alive).issubset(set(self.night_ready)):
                return
        self._start_day()

    def _start_day(self) -> None:
        self.day += 1
        self.phase = "day_nominations"
        self.nominations = {}
        self.on_trial = None
        self.trial_votes = {}
        self.trials_today = 0
        self._add_public(f"Day {self.day} begins! Discuss and nominate someone for trial, or vote to skip to night.", kind="phase")

    def reveal_mayor(self, pid: str) -> None:
        if self.phase not in ("day_nominations", "day_trial"):
            raise ValueError("Mayor can only reveal during the day.")
        if pid not in self.alive or self.roles[pid] != "Mayor":
            raise ValueError("Only a living Mayor can reveal.")
        if pid in self.mayor_revealed:
            raise ValueError("Already revealed as Mayor.")
        self.mayor_revealed.append(pid)
        w = self.vote_weight(pid)
        self._add_public(f"**{self.label(pid)}** has revealed themselves as the **Mayor**! Their vote now counts as **{w}**!", kind="ability")

    def _majority_needed(self) -> int:
        return len(self.alive) // 2 + 1

    def nominate(self, voter_id: str, target_id: str) -> None:
        """target_id is an alive player id or 'skip'."""
        if self.phase != "day_nominations":
            raise ValueError("Nominations are not open right now.")
        if voter_id not in self.alive:
            raise ValueError("Only living players can nominate.")
        if target_id != "skip" and target_id not in self.alive:
            raise ValueError("Invalid nomination target.")

        self.nominations[voter_id] = target_id

        # Tally weighted votes
        counts: dict[str, int] = {}
        for v, t in self.nominations.items():
            if v in self.alive:
                counts[t] = counts.get(t, 0) + self.vote_weight(v)

        needed = self._majority_needed()
        top_target, top_votes = max(counts.items(), key=lambda x: x[1])
        if top_votes < needed:
            return

        if top_target == "skip":
            self._add_public(f"Day {self.day} voting skipped ({top_votes} votes). Night falls.", kind="vote")
            self._start_night()
            return

        # Put top_target on trial!
        self.on_trial = top_target
        self.trial_votes = {}
        self.nominations = {}
        self.trials_today += 1
        self.phase = "day_trial"
        self._add_public(
            f"**{self.label(top_target)}** is on trial ({top_votes} votes)! Hear their defense, then vote Guilty or Innocent.",
            kind="vote",
        )

    def cast_trial_vote(self, voter_id: str, verdict: str) -> None:
        if self.phase != "day_trial" or self.on_trial is None:
            raise ValueError("No trial is active.")
        if voter_id not in self.alive or voter_id == self.on_trial:
            raise ValueError("You cannot vote in this trial.")
        if verdict not in ("guilty", "innocent", "abstain"):
            raise ValueError("Verdict must be guilty, innocent, or abstain.")

        self.trial_votes[voter_id] = verdict

        # Auto-close once every eligible living voter has voted
        eligible = [p for p in self.alive if p != self.on_trial]
        if all(p in self.trial_votes for p in eligible):
            self.close_trial()

    def close_trial(self) -> None:
        if self.phase != "day_trial" or self.on_trial is None:
            raise ValueError("No trial is active.")

        accused = self.on_trial
        guilty = sum(self.vote_weight(p) for p, v in self.trial_votes.items() if p in self.alive and v == "guilty")
        innocent = sum(self.vote_weight(p) for p, v in self.trial_votes.items() if p in self.alive and v == "innocent")
        self.on_trial = None
        self.trial_votes = {}

        if guilty > innocent:
            self._add_public(
                f"Trial of **{self.label(accused)}**: **{guilty} Guilty**, {innocent} Innocent — **GUILTY!**",
                kind="vote",
            )
            msgs = self._apply_death(accused, reason="lynched by the town", by_vote=True)
            for m in msgs:
                self._add_public(m, kind="death")
            if not self._check_and_finish():
                self._start_night()
        else:
            self._add_public(
                f"Trial of **{self.label(accused)}**: {guilty} Guilty, **{innocent} Innocent** — **INNOCENT!**",
                kind="vote",
            )
            if self.trials_today >= self.max_trials_per_day:
                self._add_public("Maximum trials reached for today. Night falls.", kind="phase")
                self._start_night()
            else:
                self.phase = "day_nominations"

    # ------------------------------------------------------------------
    # Win Condition Checks
    # ------------------------------------------------------------------

    def _check_and_finish(self) -> bool:
        if self.phase == "game_over":
            return True
        winner = check_winner([self.roles[p] for p in self.alive])
        if not winner:
            return False

        # Collect end-of-game secondary winners
        for pid in self.players:
            role = self.roles[pid]
            if role == "Survivor" and pid in self.alive:
                tag = f"Survivor ({self.label(pid)})"
                if tag not in self.secondary_winners:
                    self.secondary_winners.append(tag)
            elif role == "Guardian Angel" and self.targets.get(pid) in self.alive:
                tag = f"Guardian Angel ({self.label(pid)})"
                if tag not in self.secondary_winners:
                    self.secondary_winners.append(tag)
            elif role == "Witch" and pid in self.alive and winner != "Town":
                tag = f"Witch ({self.label(pid)})"
                if tag not in self.secondary_winners:
                    self.secondary_winners.append(tag)

        self.winner = winner
        extra = f" Also won: {', '.join(self.secondary_winners)}." if self.secondary_winners else ""
        self.win_reason = f"{winner} achieved their win condition!{extra}"
        self.phase = "game_over"
        self._add_public(f"**{winner} wins!**{extra}", kind="gameover")
        return True

    # ------------------------------------------------------------------
    # State Views (STRICT ZERO-SPOILER SEPARATION)
    # ------------------------------------------------------------------

    def public_state(self) -> dict[str, Any]:
        players_pub = []
        for pid in self.players:
            is_alive = pid in self.alive
            row: dict[str, Any] = {
                "id": pid,
                "seat": self.seat(pid),
                "name": self.names[pid],
                "alive": is_alive,
                "revealed_mayor": pid in self.mayor_revealed,
                "vote_weight": self.vote_weight(pid) if pid in self.mayor_revealed else 1,
            }
            # In Town of Javis, dead players' roles are public (and all roles at game_over)
            if not is_alive or self.phase == "game_over":
                row["role"] = self.roles[pid]
                row["team"] = team_of(self.roles[pid])
                row["category"] = role_category_label(self.roles[pid])
            players_pub.append(row)

        nom_tally = None
        if self.phase == "day_nominations":
            counts: dict[str, int] = {}
            for v, t in self.nominations.items():
                if v in self.alive:
                    counts[t] = counts.get(t, 0) + self.vote_weight(v)
            nom_tally = {
                "needed": self._majority_needed(),
                "counts": counts,
                "trials_today": self.trials_today,
                "max_trials": self.max_trials_per_day,
            }

        trial_info = None
        if self.phase == "day_trial" and self.on_trial is not None:
            eligible = [p for p in self.alive if p != self.on_trial]
            trial_info = {
                "accused_id": self.on_trial,
                "accused_label": self.label(self.on_trial),
                "voted_count": len([p for p in eligible if p in self.trial_votes]),
                "eligible_count": len(eligible),
            }

        progress = None
        if self.phase == "night_actions":
            progress = {"done": len(self.night_submissions), "total": len(self.alive), "label": "Night actions"}
        elif self.phase == "night_results":
            done = len([p for p in self.alive if p in self.night_ready])
            progress = {"done": done, "total": len(self.alive), "label": "Ready for Day"}

        state: dict[str, Any] = {
            "game_type": self.game_type,
            "phase": self.phase,
            "night": self.night,
            "day": self.day,
            "alive_count": len(self.alive),
            "nominations": nom_tally,
            "trial": trial_info,
            "progress": progress,
            "players": players_pub,
            "public_log": self.public_log[-40:],
            "winner": self.winner,
            "win_reason": self.win_reason,
            "secondary_winners": self.secondary_winners,
        }

        if self.phase == "game_over":
            state["reveal"] = {
                "lovebirds": [self.label(p) for p in self.lovebirds] if self.lovebirds else [],
                "targets": {self.label(k): self.label(v) for k, v in self.targets.items()},
                "secondary_winners": self.secondary_winners,
            }

        return state

    def player_state(self, pid: str) -> dict[str, Any]:
        if pid not in self.players:
            raise ValueError("Unknown player.")

        role = self.roles[pid]
        team = team_of(role)
        action: dict[str, Any] | None = None

        if self.phase == "night_actions":
            if pid in self.night_submissions:
                action = {"type": "submitted", "title": f"Night {self.night}", "prompt": "Choice locked in. Waiting for others..."}
            else:
                action = self._night_prompt_for(pid)
        elif self.phase == "night_results":
            action = {
                "type": "night_results",
                "title": f"Night {self.night} Report",
                "messages": list(self.night_briefings.get(pid, [])),
                "ready": pid in self.night_ready,
            }
        elif self.phase == "day_nominations":
            action = {
                "type": "javis_nominate",
                "is_alive": pid in self.alive,
                "my_choice": self.nominations.get(pid),
                "can_reveal_mayor": pid in self.alive and role == "Mayor" and pid not in self.mayor_revealed,
            }
        elif self.phase == "day_trial":
            action = {
                "type": "javis_trial",
                "is_accused": pid == self.on_trial,
                "can_vote": pid in self.alive and pid != self.on_trial,
                "my_verdict": self.trial_votes.get(pid),
                "can_reveal_mayor": pid in self.alive and role == "Mayor" and pid not in self.mayor_revealed,
            }

        extra_info: list[str] = []
        if team == "Mafia":
            mates = [f"{self.label(o)} ({self.roles[o]})" for o in self.players if o != pid and team_of(self.roles[o]) == "Mafia"]
            extra_info.append("Mafia team: " + (", ".join(mates) if mates else "only you"))
        if pid in self.targets:
            extra_info.append(f"Target: {self.label(self.targets[pid])}")
        if pid in self.lovebirds:
            partner = next((p for p in self.lovebirds if p != pid), None)
            if partner:
                extra_info.append(f"Lovebird partner: {self.label(partner)}")
        if pid == self.blackmailed_id and self.phase in ("day_nominations", "day_trial"):
            extra_info.append("BLACKMAILED — DO NOT SPEAK TODAY!")
        if pid in self.poisoned:
            extra_info.append("POISONED — will die next night unless healed!")

        return {
            "me": {
                "id": pid,
                "seat": self.seat(pid),
                "name": self.names[pid],
                "alive": pid in self.alive,
                "shown_role": role,
                "category": role_category_label(role),
                "team": team,
                "ability": ROLE_DESCRIPTIONS[role],
                "extra_info": extra_info,
                "is_blackmailed": pid == self.blackmailed_id and self.phase in ("day_nominations", "day_trial"),
                "is_mafia": team == "Mafia",
            },
            "action": action,
            "mafia_chat": self.mafia_chat if team == "Mafia" else None,
            "private_log": self.private_logs.get(pid, []),
        }

    # ------------------------------------------------------------------
    # Host / Gamemaster Total Control Overrides
    # ------------------------------------------------------------------

    def gm_state(self) -> dict[str, Any]:
        """Full secret Gamemaster view for the local Host Console only."""
        rows = []
        for pid in self.players:
            role = self.roles[pid]
            flags = []
            if pid in self.targets:
                flags.append(f"Target: {self.label(self.targets[pid])}")
            if pid in self.lovebirds:
                partner = next((p for p in self.lovebirds if p != pid), None)
                if partner:
                    flags.append(f"Lovebird ♥ {self.names[partner]}")
            if pid in self.poisoned:
                flags.append("Poisoned")
            if pid in self.doused:
                flags.append("Doused")
            if pid == self.blackmailed_id:
                flags.append("Blackmailed")
            if pid in self.mayor_revealed:
                flags.append(f"Mayor ({self.vote_weight(pid)}x)")
            if pid in self.uses_left:
                flags.append(f"{self.uses_left[pid]} uses left")

            pending = False
            if self.phase == "night_actions" and pid in self.alive and pid not in self.night_submissions:
                pending = True
            elif self.phase == "night_results" and pid in self.alive and pid not in self.night_ready:
                pending = True
            elif self.phase == "day_trial" and pid in self.alive and pid != self.on_trial and pid not in self.trial_votes:
                pending = True

            rows.append({
                "id": pid,
                "seat": self.seat(pid),
                "name": self.names[pid],
                "alive": pid in self.alive,
                "role": role,
                "shown_role": role,
                "team": team_of(role),
                "category": role_category_label(role),
                "flags": flags,
                "pending": pending,
            })

        return {
            "players": rows,
            "lovebirds": [self.label(p) for p in self.lovebirds] if self.lovebirds else [],
            "mafia_chat": list(self.mafia_chat[-20:]),
            "secondary_winners": list(self.secondary_winners),
        }

    def gm_force_resolve_night(self) -> None:
        if self.phase != "night_actions":
            raise ValueError("Not currently in night actions phase.")
        for pid in list(self.alive):
            if pid not in self.night_submissions:
                self.night_submissions[pid] = {"skip": True, "targets": [], "mode": "skip"}
        self._resolve_night()

    def gm_skip_day(self) -> None:
        if self.phase not in ("day_nominations", "day_trial"):
            raise ValueError("Not currently in a day phase.")
        self.on_trial = None
        self.trial_votes = {}
        self.nominations = {}
        self._add_public(f"Game Master ended Day {self.day}. Night falls.", kind="phase")
        self._start_night()

    def gm_kill(self, pid: str) -> None:
        if pid not in self.alive:
            raise ValueError("Player is not alive.")
        msgs = self._apply_death(pid, reason="eliminated by the Game Master", by_vote=False)
        for m in msgs:
            self._add_public(m, kind="death")
        self._check_and_finish()

    def gm_revive(self, pid: str) -> None:
        if pid not in self.players:
            raise ValueError("Unknown player.")
        if pid in self.alive:
            raise ValueError("Player is already alive.")
        self.alive.append(pid)
        self.alive.sort(key=lambda p: self.players.index(p))
        self._add_public(f"**{self.label(pid)}** has been revived by the Game Master!", kind="ability")

    def gm_announce(self, text: str) -> None:
        clean = text.strip()[:400]
        if not clean:
            raise ValueError("Announcement cannot be empty.")
        self._add_public(f"**[Game Master]** {clean}", kind="phase")

    def gm_whisper(self, pid: str, text: str) -> None:
        if pid not in self.players:
            raise ValueError("Unknown player.")
        clean = text.strip()[:400]
        if not clean:
            raise ValueError("Message cannot be empty.")
        msg = f"**[Game Master tells you]** {clean}"
        if self.phase == "night_results":
            self._add_briefing(pid, msg)
        else:
            self._add_private(pid, msg, kind="night")

    def gm_end_game(self, winner: str, reason: str | None = None) -> None:
        self.winner = winner
        self.win_reason = reason or f"{winner} declared winner by the Game Master."
        self.phase = "game_over"
        self._add_public(f"**{winner} wins!** {self.win_reason}", kind="gameover")

    # ------------------------------------------------------------------
    # Serialization (JSON crash-recovery)
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "game_type": self.game_type,
            "players": self.players,
            "names": self.names,
            "roles": self.roles,
            "initial_roles": self.initial_roles,
            "alive": self.alive,
            "targets": self.targets,
            "uses_left": self.uses_left,
            "doc_self_healed": self.doc_self_healed,
            "priest_last_target": self.priest_last_target,
            "jailor_lost_executes": self.jailor_lost_executes,
            "hunter_lost_bullets": self.hunter_lost_bullets,
            "mayor_revealed": self.mayor_revealed,
            "lovebirds": self.lovebirds,
            "doused": self.doused,
            "poisoned": self.poisoned,
            "blackmailed_id": self.blackmailed_id,
            "amnesiac_remembered": self.amnesiac_remembered,
            "night": self.night,
            "day": self.day,
            "phase": self.phase,
            "night_submissions": self.night_submissions,
            "night_ready": self.night_ready,
            "night_briefings": self.night_briefings,
            "nominations": self.nominations,
            "on_trial": self.on_trial,
            "trial_votes": self.trial_votes,
            "trials_today": self.trials_today,
            "max_trials_per_day": self.max_trials_per_day,
            "public_log": self.public_log,
            "private_logs": self.private_logs,
            "mafia_chat": self.mafia_chat,
            "secondary_winners": self.secondary_winners,
            "winner": self.winner,
            "win_reason": self.win_reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], rng: random.Random | None = None) -> "JavisEngine":
        eng = cls.__new__(cls)
        eng.rng = rng or random.Random()
        for k, v in data.items():
            if k != "game_type":
                setattr(eng, k, v)
        return eng
