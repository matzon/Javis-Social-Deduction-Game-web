"""
Fully Autonomous Game Master engine for Blood on the Clocktower (Trouble Brewing).

Implements all 22 Trouble Brewing roles, all 4 win conditions, 2-stage parallel
nights (with decoy prompts for non-acting players so nobody leaks info IRL),
and Option 1 Smart Rules heuristics for Storyteller-judgment mechanics
(Drunk/Poisoned plausible misinformation, Recluse/Spy misregistration,
Mayor bounce, and Imp star-pass).
"""

from __future__ import annotations

import random
from typing import Any

from .role_generation import generate_roles
from .roles import DEMONS, MINIONS, OUTSIDERS, TOWNSFOLK
from .table import role_category

MIN_PLAYERS = 5
MAX_PLAYERS = 15

ALL_ROLES = TOWNSFOLK + OUTSIDERS + MINIONS + DEMONS

ROLE_DESCRIPTIONS: dict[str, str] = {
    "Washerwoman": "You start knowing that 1 of 2 players is a particular Townsfolk.",
    "Librarian": "You start knowing that 1 of 2 players is a particular Outsider (or that zero are in play).",
    "Investigator": "You start knowing that 1 of 2 players is a particular Minion.",
    "Chef": "You start knowing how many pairs of evil players there are.",
    "Empath": "Each night, you learn how many of your 2 alive neighbours are evil.",
    "Fortune Teller": "Each night, choose 2 players: you learn if either is a Demon. There is a good player that registers as a Demon to you.",
    "Undertaker": "Each night*, you learn which character died by execution today.",
    "Monk": "Each night*, choose a player (not yourself): they are safe from the Demon tonight.",
    "Ravenkeeper": "If you die at night, you are woken to choose a player: you learn their character.",
    "Virgin": "The 1st time you are nominated, if the nominator is a Townsfolk, they are executed immediately.",
    "Slayer": "Once per game, during the day, publicly choose a player: if they are the Demon, they die.",
    "Soldier": "You are safe from the Demon.",
    "Mayor": "If only 3 players live & no execution occurs, your team wins. If you die at night, another player might die instead.",
    "Butler": "Each night, choose a player (not yourself): tomorrow, you may only vote if they are voting too.",
    "Drunk": "You do not know you are the Drunk. You think you are a Townsfolk character, but you are not.",
    "Recluse": "You might register as evil & as a Minion or Demon, even if dead.",
    "Saint": "If you die by execution, your team loses.",
    "Poisoner": "Each night, choose a player: they are poisoned tonight and tomorrow day.",
    "Spy": "Each night, you see the Grimoire. You might register as good & as a Townsfolk or Outsider, even if dead.",
    "Scarlet Woman": "If there are 5 or more players alive & the Demon dies, you become the Demon.",
    "Baron": "There are extra Outsiders in play. [+2 Outsiders]",
    "Imp": "Each night*, choose a player: they die. If you kill yourself this way, a Minion becomes the Imp.",
}


def is_evil_role(role: str) -> bool:
    return role in MINIONS or role in DEMONS


def team_of_role(role: str) -> str:
    return "Evil" if is_evil_role(role) else "Good"


class BotcEngine:
    """Autonomous Blood on the Clocktower (Trouble Brewing) Storyteller."""

    game_type = "botc"

    def __init__(
        self,
        players: list[tuple[str, str]],
        *,
        small_game_evil_info: bool = False,
        misregister_prob: float = 0.5,
        rng: random.Random | None = None,
        preset_setup: dict[str, Any] | None = None,
    ):
        if not (MIN_PLAYERS <= len(players) <= MAX_PLAYERS):
            raise ValueError(f"Blood on the Clocktower requires {MIN_PLAYERS} to {MAX_PLAYERS} players.")

        self.rng = rng or random.Random()
        self.small_game_evil_info = bool(small_game_evil_info)
        self.misregister_prob = float(misregister_prob)

        self.players: list[str] = [pid for pid, _ in players]
        self.names: dict[str, str] = {pid: name for pid, name in players}

        # Setup roles
        if preset_setup is not None:
            self.roles: dict[str, str] = dict(preset_setup["roles"])
            self.drunk_shown_as: str | None = preset_setup.get("drunk_shown_as")
            self.bluffs: list[str] = list(preset_setup.get("bluffs", []))
            self.red_herring_id: str | None = preset_setup.get("red_herring_id")
        else:
            setup = self._generate_setup(len(self.players))
            roles_list = list(setup["roles"])
            self.rng.shuffle(roles_list)
            self.roles = dict(zip(self.players, roles_list))
            self.drunk_shown_as = setup["drunk_shown_as"]
            self.bluffs = list(setup["bluffs"])
            self.red_herring_id = None

        self.initial_roles: dict[str, str] = dict(self.roles)

        if self.red_herring_id is None:
            good_players = [p for p in self.players if not is_evil_role(self.roles[p])]
            # Prefer a Good player who isn't the Fortune Teller if possible, though FT is legal
            non_ft_good = [p for p in good_players if self.shown_role(p) != "Fortune Teller"]
            pool = non_ft_good or good_players
            self.red_herring_id = self.rng.choice(pool) if pool else None

        # Core live state
        self.alive: list[str] = list(self.players)
        self.dead_vote_used: list[str] = []
        self.night: int = 0
        self.day: int = 0
        self.phase: str = "setup"

        # Ongoing ability trackers
        self.poisoned_id: str | None = None
        self.monk_protected_id: str | None = None
        self.butler_master_id: str | None = None
        self.virgin_used: bool = False
        self.slayer_claims_used: list[str] = []  # player ids who have publicly claimed Slayer

        # Night step tracking
        self.night_submissions: dict[str, Any] = {}  # pid -> action payload
        self.night_ready: list[str] = []             # pids ready for dawn (during night_results)
        self.pending_night_deaths: list[str] = []    # pids who died tonight (announced at dawn)
        self.ravenkeeper_id: str | None = None       # set during night_ravenkeeper sub-phase
        self.pending_ft_picks: dict[str, list[str]] = {}
        self.last_night_summary: list[str] = []      # public announcements for dawn

        # Day tracking
        self.executed_today: str | None = None
        self.executed_and_died_today: str | None = None
        self.nominators: list[str] = []
        self.nominated: list[str] = []
        self.vote_on: str | None = None
        self.vote_nominator: str | None = None
        self.vote_choices: dict[str, str] = {}       # pid -> "yes" | "no"
        self.block: str | None = None
        self.block_votes: int = 0
        self.end_day_ready: list[str] = []

        # Logs & end state
        self.public_log: list[dict[str, Any]] = []
        self.private_logs: dict[str, list[dict[str, Any]]] = {p: [] for p in self.players}
        self.night_briefings: dict[str, list[str]] = {p: [] for p in self.players}
        self.storyteller_notes: list[str] = []       # Revealed only at game_over!
        self.winner: str | None = None
        self.win_reason: str | None = None

        # Record initial role assignment into each player's private log
        for pid in self.players:
            shown = self.shown_role(pid)
            cat = role_category(shown)
            self._add_private(
                pid,
                f"You are Seat {self.seat(pid)}: **{shown}** ({cat}). {ROLE_DESCRIPTIONS[shown]}",
                kind="role",
            )

        # Immediately start Night 1
        self._start_night()

    # ------------------------------------------------------------------
    # Setup helper using injected RNG
    # ------------------------------------------------------------------

    def _generate_setup(self, n: int) -> dict[str, Any]:
        # Re-use botc.generate_roles logic with our injectable RNG for determinism
        if self.rng is random:
            return generate_roles(n)
        from .roles import SETUP_COUNTS

        townsfolk, outsiders, minions, demons = SETUP_COUNTS[n]
        evil_roles = self.rng.sample(DEMONS, demons) + self.rng.sample(MINIONS, minions)
        if "Baron" in evil_roles:
            townsfolk -= 2
            outsiders += 2
        good_roles = self.rng.sample(TOWNSFOLK, townsfolk) + self.rng.sample(OUTSIDERS, outsiders)
        roles = good_roles + evil_roles

        not_in_play = [r for r in TOWNSFOLK + OUTSIDERS if r not in roles]
        drunk_shown_as = None
        if "Drunk" in roles:
            fake_tf = [r for r in not_in_play if r in TOWNSFOLK]
            drunk_shown_as = self.rng.choice(fake_tf)
            not_in_play.remove(drunk_shown_as)
        bluffs = self.rng.sample(not_in_play, 3)
        return {"roles": roles, "drunk_shown_as": drunk_shown_as, "bluffs": bluffs}

    # ------------------------------------------------------------------
    # Basic helpers
    # ------------------------------------------------------------------

    def seat(self, pid: str) -> int:
        return self.players.index(pid) + 1

    def label(self, pid: str) -> str:
        return f"#{self.seat(pid)} {self.names[pid]}"

    def shown_role(self, pid: str) -> str:
        role = self.roles[pid]
        if role == "Drunk" and self.drunk_shown_as:
            return self.drunk_shown_as
        return role

    def is_healthy(self, pid: str) -> bool:
        return self.roles[pid] != "Drunk" and self.poisoned_id != pid

    def ability_works(self, pid: str) -> bool:
        return pid in self.alive and self.is_healthy(pid)

    def can_vote(self, pid: str) -> bool:
        return pid in self.alive or (pid in self.players and pid not in self.dead_vote_used)

    def alive_neighbours(self, pid: str) -> tuple[str, str]:
        idx = self.players.index(pid)
        n = len(self.players)
        left = (idx - 1) % n
        while self.players[left] not in self.alive and left != idx:
            left = (left - 1) % n
        right = (idx + 1) % n
        while self.players[right] not in self.alive and right != idx:
            right = (right + 1) % n
        return self.players[left], self.players[right]

    def votes_needed(self) -> int:
        return (len(self.alive) + 1) // 2

    def _add_public(self, text: str, kind: str = "info") -> None:
        self.public_log.append({
            "phase": self.phase,
            "day": self.day,
            "night": self.night,
            "kind": kind,
            "text": text,
        })

    def _add_private(self, pid: str, text: str, kind: str = "info") -> None:
        entry = {
            "phase": self.phase,
            "day": self.day,
            "night": self.night,
            "kind": kind,
            "text": text,
        }
        self.private_logs[pid].append(entry)

    def _add_briefing(self, pid: str, text: str) -> None:
        self.night_briefings[pid].append(text)
        self._add_private(pid, text, kind="night")

    def _note(self, text: str) -> None:
        self.storyteller_notes.append(f"[N{self.night}/D{self.day}] {text}")

    # ------------------------------------------------------------------
    # Option 1 Smart Rules: Misregistration & Plausible Misinformation
    # ------------------------------------------------------------------

    def _registers_as_evil(self, pid: str, allow_dead_misreg: bool = False) -> bool:
        role = self.roles[pid]
        can_misreg = self.is_healthy(pid) and (allow_dead_misreg or pid in self.alive)
        if role == "Recluse" and can_misreg:
            if self.rng.random() < self.misregister_prob:
                self._note(f"Recluse ({self.label(pid)}) registered as Evil.")
                return True
            return False
        if role == "Spy" and can_misreg:
            if self.rng.random() < self.misregister_prob:
                self._note(f"Spy ({self.label(pid)}) registered as Good.")
                return False
            return True
        return is_evil_role(role)

    def _registers_as_demon(self, pid: str, *, for_slayer: bool = False) -> bool:
        role = self.roles[pid]
        if role in DEMONS:
            return True
        if role == "Recluse" and self.is_healthy(pid):
            prob = 0.25 if for_slayer else self.misregister_prob
            if self.rng.random() < prob:
                self._note(f"Recluse ({self.label(pid)}) registered as the Demon.")
                return True
        return False

    def _registers_as_townsfolk(self, pid: str) -> bool:
        role = self.roles[pid]
        if role in TOWNSFOLK:
            return True
        if role == "Spy" and self.ability_works(pid):
            if self.rng.random() < self.misregister_prob:
                self._note(f"Spy ({self.label(pid)}) registered as a Townsfolk.")
                return True
        return False

    def _character_seen_by_ability(self, pid: str, *, allow_dead_misreg: bool = True) -> str:
        """What character Undertaker / Ravenkeeper sees for pid (when healthy)."""
        role = self.roles[pid]
        can_misreg = self.is_healthy(pid) and (allow_dead_misreg or pid in self.alive)
        if role == "Recluse" and can_misreg and self.rng.random() < self.misregister_prob:
            fake = self.rng.choice(MINIONS + DEMONS)
            self._note(f"Recluse ({self.label(pid)}) registered as {fake}.")
            return fake
        if role == "Spy" and can_misreg and self.rng.random() < self.misregister_prob:
            good_bluffs = [r for r in self.bluffs if r in TOWNSFOLK + OUTSIDERS]
            fake = self.rng.choice(good_bluffs or TOWNSFOLK)
            self._note(f"Spy ({self.label(pid)}) registered as {fake}.")
            return fake
        return role

    def _plausible_fake_role(self, exclude: set[str], pool: list[str] | None = None) -> str:
        candidates = [r for r in (pool or ALL_ROLES) if r not in exclude]
        # Prefer Demon bluffs or not-in-play roles to make lies coherent
        preferred = [r for r in candidates if r in self.bluffs or r not in self.roles.values()]
        return self.rng.choice(preferred or candidates or ALL_ROLES)

    def _grimoire_snapshot(self, perturb: bool = False) -> list[dict[str, Any]]:
        roles_map = dict(self.roles)
        if perturb:
            non_spies = [p for p in self.players if self.roles[p] != "Spy"]
            if len(non_spies) >= 2:
                a, b = self.rng.sample(non_spies, 2)
                roles_map[a], roles_map[b] = roles_map[b], roles_map[a]
        rows = []
        for pid in self.players:
            role = roles_map[pid]
            extra = []
            if role == "Drunk" and self.drunk_shown_as:
                extra.append(f"thinks {self.drunk_shown_as}")
            if pid == self.poisoned_id and not perturb:
                extra.append("Poisoned")
            if pid == self.red_herring_id:
                extra.append("Red Herring")
            rows.append({
                "id": pid,
                "seat": self.seat(pid),
                "name": self.names[pid],
                "role": role,
                "alive": pid in self.alive,
                "notes": extra,
            })
        return rows

    # ------------------------------------------------------------------
    # Night phase lifecycle
    # ------------------------------------------------------------------

    def _night_prompt_for(self, pid: str) -> dict[str, Any]:
        """Build the night_actions prompt for one player (including decoys!)."""
        if pid not in self.alive:
            return {"type": "wait", "title": f"Night {self.night}", "prompt": "You are dead. Rest while the living act."}

        shown = self.shown_role(pid)
        others = [p for p in self.players if p != pid]
        all_p = list(self.players)

        if shown == "Poisoner":
            return {
                "type": "pick_players",
                "picks": 1,
                "allowed": all_p,
                "title": f"Night {self.night} — Poisoner",
                "prompt": "Choose 1 player to poison tonight and tomorrow.",
            }
        if shown == "Butler":
            return {
                "type": "pick_players",
                "picks": 1,
                "allowed": others,
                "title": f"Night {self.night} — Butler",
                "prompt": "Choose your master (not yourself). Tomorrow you may only vote if they vote.",
            }
        if shown == "Fortune Teller":
            return {
                "type": "pick_players",
                "picks": 2,
                "allowed": all_p,
                "title": f"Night {self.night} — Fortune Teller",
                "prompt": "Choose 2 players to sense if either is the Demon.",
            }
        if self.night > 1 and shown == "Monk":
            return {
                "type": "pick_players",
                "picks": 1,
                "allowed": others,
                "title": f"Night {self.night} — Monk",
                "prompt": "Choose 1 other player to protect from the Demon tonight.",
            }
        if self.night > 1 and shown == "Imp":
            return {
                "type": "pick_players",
                "picks": 1,
                "allowed": all_p,
                "title": f"Night {self.night} — Imp",
                "prompt": "Choose 1 player to kill tonight (choose yourself to star-pass to a Minion).",
            }

        # Decoy prompt for every living player without an active pick
        return {
            "type": "decoy",
            "title": f"Night {self.night}",
            "prompt": "Tap below to confirm you are awake/ready (everyone taps at night so abilities stay secret).",
        }

    def _required_night_submitters(self) -> list[str]:
        return list(self.alive)

    def _start_night(self) -> None:
        self.night += 1
        self.phase = "night_actions"
        self.night_submissions = {}
        self.night_ready = []
        self.pending_night_deaths = []
        self.ravenkeeper_id = None
        self.pending_ft_picks = {}
        self.last_night_summary = []
        self.monk_protected_id = None
        self.night_briefings = {p: [] for p in self.players}
        self._add_public(f"Night {self.night} falls. Everyone look at your phone.", kind="phase")

    def submit_night_action(self, pid: str, targets: list[str] | None = None) -> None:
        """Submit a player's night action (or decoy confirm, or Ravenkeeper pick)."""
        if pid not in self.players:
            raise ValueError("Unknown player.")

        if self.phase == "night_ravenkeeper":
            if pid != self.ravenkeeper_id:
                raise ValueError("Waiting for another player right now.")
            targets = list(targets or [])
            if len(targets) != 1 or targets[0] not in self.players:
                raise ValueError("Choose exactly 1 player.")
            self._resolve_ravenkeeper_choice(pid, targets[0])
            return

        if self.phase != "night_actions":
            raise ValueError("Not currently accepting night actions.")
        if pid not in self.alive:
            raise ValueError("Dead players do not act at night.")

        prompt = self._night_prompt_for(pid)
        if prompt["type"] == "decoy":
            self.night_submissions[pid] = {"type": "decoy", "targets": []}
        else:
            targets = list(targets or [])
            picks = prompt["picks"]
            allowed = set(prompt["allowed"])
            if len(targets) != picks or len(set(targets)) != picks:
                raise ValueError(f"Choose exactly {picks} distinct player(s).")
            if not all(t in allowed for t in targets):
                raise ValueError("Invalid target selection.")
            self.night_submissions[pid] = {"type": "pick", "targets": targets}

        # Auto-resolve once every living player has submitted
        if all(p in self.night_submissions for p in self._required_night_submitters()):
            self._resolve_night_stage_one()

    def _resolve_night_stage_one(self) -> None:
        """Resolve poison, protection, butler, and kills; pause for Ravenkeeper if needed."""
        # Clear previous night's poison before applying new Poisoner choice
        self.poisoned_id = None
        self.monk_protected_id = None
        self.butler_master_id = None

        # 1. Poisoner
        for pid in self.alive:
            if self.roles[pid] == "Poisoner" and self.ability_works(pid):
                sub = self.night_submissions.get(pid)
                if sub and sub["targets"]:
                    self.poisoned_id = sub["targets"][0]
                    self._note(f"Poisoner ({self.label(pid)}) poisoned {self.label(self.poisoned_id)}.")

        # 2. Butler
        for pid in self.alive:
            if self.roles[pid] == "Butler":
                sub = self.night_submissions.get(pid)
                if sub and sub["targets"]:
                    self.butler_master_id = sub["targets"][0]
                    self._add_briefing(pid, f"Your master tomorrow is **{self.label(self.butler_master_id)}**.")

        # 3. Capture Fortune Teller picks for Stage 2 (after deaths)
        self.pending_ft_picks = {}
        for pid in self.alive:
            if self.shown_role(pid) == "Fortune Teller":
                sub = self.night_submissions.get(pid)
                if sub and len(sub["targets"]) == 2:
                    self.pending_ft_picks[pid] = list(sub["targets"])

        if self.night == 1:
            self._resolve_night_one_info()
            self._enter_night_results()
            return

        # Night 2+:
        # 4. Monk protection
        for pid in self.alive:
            if self.roles[pid] == "Monk" and self.ability_works(pid):
                sub = self.night_submissions.get(pid)
                if sub and sub["targets"]:
                    target = sub["targets"][0]
                    if target != pid:
                        self.monk_protected_id = target
                        self._note(f"Monk ({self.label(pid)}) protected {self.label(target)}.")

        # 5. Imp kill (resolves for current alive Imp)
        imp_ids = [p for p in self.alive if self.roles[p] in DEMONS]
        for imp_id in imp_ids:
            sub = self.night_submissions.get(imp_id)
            if not sub or not sub["targets"]:
                continue
            target = sub["targets"][0]
            if not self.ability_works(imp_id):
                self._note(f"Imp ({self.label(imp_id)}) was poisoned — kill failed.")
                continue
            self._resolve_imp_attack(imp_id, target)

        # Check if game already ended before waking Ravenkeeper (e.g., <=2 alive or Demon dead)
        if self._check_win_conditions():
            return

        # Check if Ravenkeeper died tonight
        rk_victim = next(
            (p for p in self.pending_night_deaths if self.shown_role(p) == "Ravenkeeper"),
            None,
        )
        if rk_victim is not None:
            self.ravenkeeper_id = rk_victim
            self.phase = "night_ravenkeeper"
            self._add_private(
                rk_victim,
                "You died in the night! As the **Ravenkeeper**, choose 1 player to learn their character.",
                kind="prompt",
            )
            return

        self._resolve_night_stage_two()

    def _resolve_imp_attack(self, imp_id: str, target: str) -> None:
        if target not in self.alive:
            self._note(f"Imp targeted already-dead {self.label(target)} (sink kill).")
            return
        if target == self.monk_protected_id:
            self._note(f"Imp attacked {self.label(target)}, but Monk protection saved them.")
            return

        # Self-kill star-pass (handles its own transfer so Scarlet Woman doesn't double-trigger)
        if target == imp_id:
            self._kill_at_night(imp_id, allow_sw_takeover=False)
            self._note(f"Imp ({self.label(imp_id)}) killed themselves (star-pass).")
            alive_minions = [p for p in self.alive if self.roles[p] in MINIONS]
            if alive_minions:
                sw = next((p for p in alive_minions if self.roles[p] == "Scarlet Woman" and self.is_healthy(p)), None)
                healthy_minions = [p for p in alive_minions if self.is_healthy(p)]
                new_imp = sw or (self.rng.choice(healthy_minions) if healthy_minions else self.rng.choice(alive_minions))
                old_role = self.roles[new_imp]
                self.roles[new_imp] = "Imp"
                self._note(f"Star-pass: {self.label(new_imp)} ({old_role}) became the new Imp.")
                self._add_briefing(
                    new_imp,
                    f"The Imp star-passed to you! You are now the **Imp** (previously {old_role}).",
                )
            return

        # Soldier immunity
        if self.roles[target] == "Soldier" and self.ability_works(target):
            self._note(f"Imp attacked Soldier ({self.label(target)}), who is safe from the Demon.")
            return

        # Mayor bounce (Option 1 Smart Rule)
        if self.roles[target] == "Mayor" and self.ability_works(target):
            bounce_pool = [
                p for p in self.alive
                if p != target
                and p != imp_id
                and p != self.monk_protected_id
                and not (self.roles[p] == "Soldier" and self.ability_works(p))
            ]
            # Prefer good non-demon players unless <=4 alive (where bouncing to minion helps balance)
            good_bounce = [p for p in bounce_pool if not is_evil_role(self.roles[p])]
            if len(self.alive) > 4 and good_bounce:
                bounce_pool = good_bounce
            if bounce_pool:
                victim = self.rng.choice(bounce_pool)
                self._note(f"Mayor bounce! Imp targeted {self.label(target)}, bounced to {self.label(victim)}.")
                self._kill_at_night(victim)
                return

        self._kill_at_night(target)

    def _kill_at_night(self, pid: str, *, allow_sw_takeover: bool = True) -> None:
        if pid in self.alive:
            alive_before = len(self.alive)
            was_demon = self.roles[pid] in DEMONS
            was_poisoner = self.roles[pid] == "Poisoner"
            self.alive.remove(pid)
            self.pending_night_deaths.append(pid)
            if was_poisoner:
                self.poisoned_id = None
            if was_demon and allow_sw_takeover:
                self._check_scarlet_woman_takeover(alive_before)

    def _resolve_ravenkeeper_choice(self, rk_id: str, target: str) -> None:
        if self.is_healthy(rk_id):
            seen = self._character_seen_by_ability(target, allow_dead_misreg=True)
        else:
            seen = self._plausible_fake_role({self.roles[target]})
            self._note(f"Broken Ravenkeeper ({self.label(rk_id)}) shown fake role {seen} for {self.label(target)}.")
        self._add_briefing(rk_id, f"**Ravenkeeper:** {self.label(target)} is the **{seen}**.")
        self.ravenkeeper_id = None
        self._resolve_night_stage_two()

    def _resolve_night_one_info(self) -> None:
        # Evil team info (7+ players or small_game_evil_info enabled)
        show_evil_info = len(self.players) >= 7 or self.small_game_evil_info
        demons = [p for p in self.players if self.roles[p] in DEMONS]
        minions = [p for p in self.players if self.roles[p] in MINIONS]

        if show_evil_info:
            for m in minions:
                demon_str = ", ".join(self.label(d) for d in demons)
                other_m = [self.label(o) for o in minions if o != m]
                msg = f"**Minion Info:** Your Demon is **{demon_str}**."
                if other_m:
                    msg += f" Fellow Minion(s): {', '.join(other_m)}."
                self._add_briefing(m, msg)
            for d in demons:
                minion_str = ", ".join(self.label(m) for m in minions) or "none"
                bluff_str = ", ".join(self.bluffs)
                self._add_briefing(
                    d,
                    f"**Demon Info:** Your Minion(s): **{minion_str}**. Not-in-play bluffs: **{bluff_str}**.",
                )
        else:
            for e in demons + minions:
                self._add_briefing(
                    e,
                    "Small game (5–6 players): Evil players do not learn each other or bluffs on Night 1.",
                )

        # First night Townsfolk info
        for pid in self.players:
            shown = self.shown_role(pid)
            healthy = self.ability_works(pid)
            if shown == "Washerwoman":
                self._give_pair_info(pid, "Townsfolk", healthy)
            elif shown == "Librarian":
                self._give_pair_info(pid, "Outsider", healthy)
            elif shown == "Investigator":
                self._give_pair_info(pid, "Minion", healthy)
            elif shown == "Chef":
                self._give_chef_info(pid, healthy)
            elif shown == "Empath":
                self._give_empath_info(pid, healthy)
            elif shown == "Fortune Teller":
                self._give_ft_info(pid, healthy)
            elif shown == "Spy":
                self._give_spy_info(pid, healthy)

    def _resolve_night_stage_two(self) -> None:
        """Compute Night 2+ info roles (after deaths) and check win conditions."""
        for pid in self.alive:
            shown = self.shown_role(pid)
            healthy = self.ability_works(pid)
            if shown == "Empath":
                self._give_empath_info(pid, healthy)
            elif shown == "Fortune Teller":
                self._give_ft_info(pid, healthy)
            elif shown == "Undertaker":
                self._give_undertaker_info(pid, healthy)
            elif shown == "Spy":
                self._give_spy_info(pid, healthy)

        if self._check_win_conditions():
            return

        self._enter_night_results()

    def _enter_night_results(self) -> None:
        self.phase = "night_results"
        self.night_ready = []
        for pid in self.players:
            if not self.night_briefings[pid]:
                if pid in self.alive:
                    self.night_briefings[pid].append("You have no new information tonight.")
                else:
                    self.night_briefings[pid].append("You are dead. Waiting for dawn.")

    # ------------------------------------------------------------------
    # Specific info role generators
    # ------------------------------------------------------------------

    def _give_pair_info(self, pid: str, target_category: str, healthy: bool) -> None:
        others = [p for p in self.players if p != pid]
        pool_map = {
            "Townsfolk": TOWNSFOLK,
            "Outsider": OUTSIDERS,
            "Minion": MINIONS,
        }
        category_pool = pool_map[target_category]

        if healthy:
            # Eligible true targets of target_category (plus Spy/Recluse misregistration)
            true_targets: list[tuple[str, str]] = []
            for p in others:
                r = self.roles[p]
                if r in category_pool:
                    true_targets.append((p, r))
                elif target_category in ("Townsfolk", "Outsider") and r == "Spy" and self.ability_works(p):
                    if self.rng.random() < self.misregister_prob * 0.5:
                        fake_r = self._plausible_fake_role(set(self.roles.values()), category_pool)
                        true_targets.append((p, fake_r))
                elif target_category == "Minion" and r == "Recluse" and self.ability_works(p):
                    if self.rng.random() < self.misregister_prob * 0.5:
                        fake_r = self.rng.choice(MINIONS)
                        true_targets.append((p, fake_r))

            if not true_targets:
                self._add_briefing(pid, f"**{self.shown_role(pid)}:** There are **0 {target_category}s** in play.")
                return

            true_p, shown_r = self.rng.choice(true_targets)
            decoy_pool = [p for p in others if p != true_p]
            decoy_p = self.rng.choice(decoy_pool)
            pair = [true_p, decoy_p]
            self.rng.shuffle(pair)
            self._add_briefing(
                pid,
                f"**{self.shown_role(pid)}:** One of **{self.label(pair[0])}** or **{self.label(pair[1])}** is the **{shown_r}**.",
            )
            return

        # Broken (Drunk or Poisoned) — plausible false pair
        if target_category == "Outsider":
            has_outsider = any(self.roles[p] in OUTSIDERS for p in others)
            if has_outsider and self.rng.random() < 0.35:
                self._note(f"Broken Librarian ({self.label(pid)}) told 0 Outsiders.")
                self._add_briefing(pid, "**Librarian:** There are **0 Outsiders** in play.")
                return

        non_matching = [p for p in others if self.roles[p] not in category_pool]
        pair = self.rng.sample(non_matching, 2) if len(non_matching) >= 2 else self.rng.sample(others, 2)
        exclude = {self.roles[pair[0]], self.roles[pair[1]]}
        fake_role = self._plausible_fake_role(exclude, category_pool)
        self._note(
            f"Broken {self.shown_role(pid)} ({self.label(pid)}) shown false pair "
            f"{self.label(pair[0])}/{self.label(pair[1])} as {fake_role}."
        )
        self._add_briefing(
            pid,
            f"**{self.shown_role(pid)}:** One of **{self.label(pair[0])}** or **{self.label(pair[1])}** is the **{fake_role}**.",
        )

    def _give_chef_info(self, pid: str, healthy: bool) -> None:
        evil_flags = [self._registers_as_evil(p) for p in self.players]
        n = len(self.players)
        pairs = sum(1 for i in range(n) if evil_flags[i] and evil_flags[(i + 1) % n])
        if not healthy:
            if pairs == 0:
                fake = 1
            else:
                fake = self.rng.choice([pairs - 1, pairs + 1])
            self._note(f"Broken Chef ({self.label(pid)}) shown {fake} instead of {pairs}.")
            pairs = fake
        noun = "pair" if pairs == 1 else "pairs"
        self._add_briefing(pid, f"**Chef:** There {'is' if pairs == 1 else 'are'} **{pairs}** adjacent {noun} of evil players.")

    def _give_empath_info(self, pid: str, healthy: bool) -> None:
        left, right = self.alive_neighbours(pid)
        count = int(self._registers_as_evil(left)) + int(self._registers_as_evil(right))
        if not healthy:
            wrong_options = [c for c in (0, 1, 2) if c != count]
            # Slight preference for 1 or 0 over 2 for plausibility
            fake = self.rng.choice(wrong_options)
            self._note(f"Broken Empath ({self.label(pid)}) shown {fake} instead of {count}.")
            count = fake
        self._add_briefing(
            pid,
            f"**Empath:** Between your alive neighbours ({self.label(left)} & {self.label(right)}), **{count}** {'is' if count == 1 else 'are'} evil.",
        )

    def _give_ft_info(self, pid: str, healthy: bool) -> None:
        picks = self.pending_ft_picks.get(pid)
        if not picks or len(picks) != 2:
            return
        a, b = picks
        real_yes = any(
            t == self.red_herring_id or self._registers_as_demon(t)
            for t in (a, b)
        )
        result = real_yes
        if not healthy:
            # Flip 80% of the time so broken info is misleading but not mechanically invertible
            if self.rng.random() < 0.8:
                result = not real_yes
            self._note(
                f"Broken Fortune Teller ({self.label(pid)}) checked {self.label(a)} & {self.label(b)}: "
                f"shown {'YES' if result else 'NO'} (true was {'YES' if real_yes else 'NO'})."
            )
        verdict = "YES — one of them registers as a Demon" if result else "NO — neither registers as a Demon"
        self._add_briefing(pid, f"**Fortune Teller ({self.label(a)} & {self.label(b)}):** **{verdict}**.")

    def _give_undertaker_info(self, pid: str, healthy: bool) -> None:
        executed = self.executed_and_died_today
        if executed is None:
            self._add_briefing(pid, "**Undertaker:** Nobody died by execution yesterday.")
            return
        if healthy:
            seen = self._character_seen_by_ability(executed, allow_dead_misreg=True)
        else:
            seen = self._plausible_fake_role({self.roles[executed]})
            self._note(
                f"Broken Undertaker ({self.label(pid)}) shown {seen} for executed {self.label(executed)}."
            )
        self._add_briefing(pid, f"**Undertaker:** {self.label(executed)} (executed yesterday) was the **{seen}**.")

    def _give_spy_info(self, pid: str, healthy: bool) -> None:
        snapshot = self._grimoire_snapshot(perturb=not healthy)
        lines = [
            f"#{r['seat']} {r['name']}: {r['role']}"
            + (f" ({', '.join(r['notes'])})" if r["notes"] else "")
            + (" [dead]" if not r["alive"] else "")
            for r in snapshot
        ]
        self._add_briefing(pid, "**Spy Grimoire:**\n" + "\n".join(lines))

    # ------------------------------------------------------------------
    # Dawn transition
    # ------------------------------------------------------------------

    def ready_for_dawn(self, pid: str, *, force: bool = False) -> None:
        if self.phase != "night_results":
            raise ValueError("Not currently in night results phase.")
        if not force:
            if pid not in self.players:
                raise ValueError("Unknown player.")
            if pid not in self.night_ready:
                self.night_ready.append(pid)
            required = set(self.alive) | set(self.pending_night_deaths)
            if not required.issubset(set(self.night_ready)):
                return
        self._start_day()

    def _start_day(self) -> None:
        self.day += 1
        self.phase = "day_discussion"
        self.executed_today = None
        self.executed_and_died_today = None
        self.nominators = []
        self.nominated = []
        self.vote_on = None
        self.vote_nominator = None
        self.vote_choices = {}
        self.block = None
        self.block_votes = 0
        self.end_day_ready = []

        if self.night == 1:
            self._add_public(f"Dawn of Day {self.day}. Discuss and nominate when ready!", kind="phase")
        elif self.pending_night_deaths:
            names = ", ".join(self.label(p) for p in self.pending_night_deaths)
            self._add_public(
                f"Dawn of Day {self.day}. Last night, **{names}** died (role stays secret). "
                f"They keep 1 ghost vote for the rest of the game.",
                kind="death",
            )
        else:
            self._add_public(f"Dawn of Day {self.day}. **Nobody died last night!**", kind="phase")

        self.pending_night_deaths = []

    # ------------------------------------------------------------------
    # Day actions: Slayer, Nominate, Vote, End Day
    # ------------------------------------------------------------------

    def claim_slayer(self, shooter_id: str, target_id: str) -> None:
        if self.phase != "day_discussion":
            raise ValueError("Slayer can only shoot during day discussion.")
        if shooter_id not in self.alive:
            raise ValueError("Only living players can claim Slayer.")
        if target_id not in self.players:
            raise ValueError("Invalid target.")
        if shooter_id in self.slayer_claims_used:
            raise ValueError("You already used your Slayer claim this game.")

        self.slayer_claims_used.append(shooter_id)
        self._add_public(
            f"**{self.label(shooter_id)}** publicly claims **Slayer** and shoots **{self.label(target_id)}**!",
            kind="ability",
        )

        hit = (
            self.roles[shooter_id] == "Slayer"
            and self.ability_works(shooter_id)
            and target_id in self.alive
            and self._registers_as_demon(target_id, for_slayer=True)
        )
        if hit:
            alive_before = len(self.alive)
            was_demon = self.roles[target_id] in DEMONS
            was_poisoner = self.roles[target_id] == "Poisoner"
            self.alive.remove(target_id)
            if was_poisoner:
                self.poisoned_id = None
            self._add_public(f"**{self.label(target_id)}** drops dead!", kind="death")
            if was_demon:
                self._check_scarlet_woman_takeover(alive_before)
            self._check_win_conditions()
        else:
            self._add_public("Nothing happens.", kind="info")

    def nominate(self, nominator_id: str, nominee_id: str) -> None:
        if self.phase != "day_discussion":
            raise ValueError("Nominations are only open during day discussion.")
        if nominator_id not in self.alive:
            raise ValueError("Only living players can nominate.")
        if nominator_id in self.nominators:
            raise ValueError("You have already nominated today.")
        if nominee_id not in self.players:
            raise ValueError("Invalid nominee.")
        if nominee_id in self.nominated:
            raise ValueError("That player has already been nominated today.")

        self.nominators.append(nominator_id)
        self.nominated.append(nominee_id)
        self.end_day_ready = []

        # Check Virgin ability (first time the Virgin is nominated)
        if self.roles[nominee_id] == "Virgin" and not self.virgin_used and nominee_id in self.alive:
            self.virgin_used = True
            if self.ability_works(nominee_id) and self._registers_as_townsfolk(nominator_id):
                self._add_public(
                    f"**{self.label(nominator_id)}** nominated **{self.label(nominee_id)}** — "
                    f"the **Virgin's** power triggers! **{self.label(nominator_id)}** is executed immediately!",
                    kind="death",
                )
                self._execute_player(nominator_id, skip_saint_check=False)
                if self.phase != "game_over":
                    self._start_night()
                return
            else:
                self._note(
                    f"Virgin ({self.label(nominee_id)}) nominated for 1st time by {self.label(nominator_id)} — did not trigger."
                )

        self.phase = "day_vote"
        self.vote_on = nominee_id
        self.vote_nominator = nominator_id
        self.vote_choices = {}
        self._add_public(
            f"**{self.label(nominator_id)}** nominated **{self.label(nominee_id)}**! "
            f"Needs {max(self.votes_needed(), self.block_votes + 1)} vote(s) to go on the block.",
            kind="vote",
        )

    def cast_vote(self, pid: str, choice: str) -> None:
        """choice is 'yes' (hand up) or 'no' (hand down / pass)."""
        if self.phase != "day_vote" or self.vote_on is None:
            raise ValueError("No vote is open right now.")
        if choice not in ("yes", "no"):
            raise ValueError("Vote must be 'yes' or 'no'.")
        if not self.can_vote(pid):
            raise ValueError("You are dead and have already spent your ghost vote.")

        # Enforce Butler restriction (only if Butler is alive and has a master)
        if choice == "yes" and self.roles[pid] == "Butler" and pid in self.alive and self.butler_master_id:
            if self.vote_choices.get(self.butler_master_id) != "yes":
                raise ValueError(
                    f"As the Butler, you may only vote YES while your master ({self.label(self.butler_master_id)}) has their hand up."
                )

        self.vote_choices[pid] = choice

        # If Butler's master lowered their hand, auto-lower Butler's hand
        if choice == "no" and pid == self.butler_master_id:
            for bp in self.alive:
                if self.roles[bp] == "Butler" and self.vote_choices.get(bp) == "yes":
                    self.vote_choices[bp] = "no"

    def close_vote(self) -> None:
        if self.phase != "day_vote" or self.vote_on is None:
            raise ValueError("No vote is open right now.")

        nominee = self.vote_on
        yes_voters = [p for p in self.players if self.vote_choices.get(p) == "yes"]
        votes = len(yes_voters)

        # Spend ghost votes for dead voters who voted YES
        for p in yes_voters:
            if p not in self.alive and p not in self.dead_vote_used:
                self.dead_vote_used.append(p)

        needed = self.votes_needed()
        if votes < needed or votes < self.block_votes:
            result = f"Not enough votes ({votes}/{needed})."
        elif votes == self.block_votes:
            self.block = None
            result = f"Tied at {votes} votes — **nobody** is on the block now."
        else:
            self.block = nominee
            self.block_votes = votes
            result = f"**{self.label(nominee)}** is now on the block with {votes} votes."

        voter_names = ", ".join(self.names[p] for p in yes_voters) or "nobody"
        self._add_public(
            f"Vote on **{self.label(nominee)}** closed: {votes} vote(s) ({voter_names}). {result}",
            kind="vote",
        )
        self.vote_on = None
        self.vote_nominator = None
        self.vote_choices = {}
        self.phase = "day_discussion"

    def toggle_end_day_ready(self, pid: str, *, force: bool = False) -> None:
        if self.phase != "day_discussion":
            raise ValueError("Can only end the day during day discussion.")
        if not force:
            if pid not in self.alive:
                raise ValueError("Only living players vote to end the day.")
            if pid in self.end_day_ready:
                self.end_day_ready.remove(pid)
                return
            self.end_day_ready.append(pid)
            # Trigger once a strict majority of living players are ready
            if len(self.end_day_ready) < (len(self.alive) // 2 + 1):
                return
        self._end_day()

    def _end_day(self) -> None:
        target = self.block
        self.block = None
        self.block_votes = 0
        self.end_day_ready = []

        if target is None:
            self._add_public(f"Day {self.day} ends with **no execution**.", kind="phase")
            # Mayor 3-alive win condition
            if len(self.alive) == 3:
                for p in self.alive:
                    if self.roles[p] == "Mayor" and self.ability_works(p):
                        self._finish("Good", f"3 players live, no execution occurred, and the Mayor ({self.label(p)}) is sober and healthy!")
                        return
            self._start_night()
            return

        self._execute_player(target)
        if self.phase != "game_over":
            self._start_night()

    def _execute_player(self, target: str, *, skip_saint_check: bool = False) -> None:
        self.executed_today = target
        if target not in self.alive:
            self._add_public(f"**{self.label(target)}** is executed, though they were already dead.", kind="info")
            return

        # Check Saint BEFORE removing from alive (ability works while alive & healthy)
        if not skip_saint_check and self.roles[target] == "Saint" and self.ability_works(target):
            self.alive.remove(target)
            self.executed_and_died_today = target
            self._add_public(f"**{self.label(target)}** is executed — they were the **Saint**!", kind="death")
            self._finish("Evil", f"The Saint ({self.label(target)}) was executed!")
            return

        alive_before = len(self.alive)
        was_demon = self.roles[target] in DEMONS
        was_poisoner = self.roles[target] == "Poisoner"

        self.alive.remove(target)
        self.executed_and_died_today = target
        if was_poisoner:
            self.poisoned_id = None

        self._add_public(
            f"**{self.label(target)}** is executed (role stays secret). They keep 1 ghost vote.",
            kind="death",
        )

        if was_demon:
            self._check_scarlet_woman_takeover(alive_before)

        self._check_win_conditions()

    # ------------------------------------------------------------------
    # Scarlet Woman & Win Condition Checks
    # ------------------------------------------------------------------

    def _check_scarlet_woman_takeover(self, alive_before_death: int) -> None:
        if alive_before_death < 5:
            return
        # If another Demon is somehow already alive, no takeover needed
        if any(self.roles[p] in DEMONS for p in self.alive):
            return
        for p in self.alive:
            if self.roles[p] == "Scarlet Woman" and self.ability_works(p):
                self.roles[p] = "Imp"
                self._note(
                    f"Scarlet Woman ({self.label(p)}) became the Imp ({alive_before_death} players were alive)."
                )
                self._add_private(
                    p,
                    "The Demon died with 5+ players alive! As the **Scarlet Woman**, you are now the **Imp**!",
                    kind="role",
                )
                return

    def _check_win_conditions(self) -> bool:
        if self.phase == "game_over":
            return True

        alive_demons = [p for p in self.alive if self.roles[p] in DEMONS]
        if not alive_demons:
            self._finish("Good", "The Demon is dead!")
            return True

        if len(self.alive) <= 2:
            self._finish("Evil", "Only 2 players remain alive!")
            return True

        return False

    def _finish(self, winner: str, reason: str) -> None:
        self.winner = winner
        self.win_reason = reason
        self.phase = "game_over"
        self._add_public(f"**{winner} wins!** {reason}", kind="gameover")

    # ------------------------------------------------------------------
    # State Views (STRICT ZERO-SPOILER SEPARATION)
    # ------------------------------------------------------------------

    def public_state(self) -> dict[str, Any]:
        """Publicly safe state for TV display and shared player chrome."""
        players_pub = []
        for pid in self.players:
            row: dict[str, Any] = {
                "id": pid,
                "seat": self.seat(pid),
                "name": self.names[pid],
                "alive": pid in self.alive,
                "has_ghost_vote": pid not in self.alive and pid not in self.dead_vote_used,
                "nominated_today": pid in self.nominated,
                "has_nominated_today": pid in self.nominators,
            }
            if self.phase == "game_over":
                row["role"] = self.roles[pid]
                row["initial_role"] = self.initial_roles[pid]
                row["team"] = team_of_role(self.roles[pid])
                row["category"] = role_category(self.roles[pid])
                row["is_drunk"] = self.initial_roles[pid] == "Drunk"
                row["is_red_herring"] = pid == self.red_herring_id
            players_pub.append(row)

        vote_info = None
        if self.phase == "day_vote" and self.vote_on is not None:
            eligible = [p for p in self.players if self.can_vote(p)]
            yes_ids = [p for p in self.players if self.vote_choices.get(p) == "yes"]
            responded_ids = [p for p in eligible if p in self.vote_choices]
            vote_info = {
                "nominee_id": self.vote_on,
                "nominee_label": self.label(self.vote_on),
                "nominator_id": self.vote_nominator,
                "nominator_label": self.label(self.vote_nominator) if self.vote_nominator else "",
                "yes_ids": yes_ids,
                "yes_count": len(yes_ids),
                "needed": max(self.votes_needed(), self.block_votes + 1),
                "responded_count": len(responded_ids),
                "eligible_count": len(eligible),
            }

        progress = None
        if self.phase == "night_actions":
            req = self._required_night_submitters()
            progress = {"done": len(self.night_submissions), "total": len(req), "label": "Night actions"}
        elif self.phase == "night_ravenkeeper":
            progress = {"done": 0, "total": 1, "label": "Finalizing night"}
        elif self.phase == "night_results":
            req = set(self.alive) | set(self.pending_night_deaths)
            done = len([p for p in req if p in self.night_ready])
            progress = {"done": done, "total": len(req), "label": "Ready for Dawn"}
        elif self.phase == "day_discussion":
            needed = len(self.alive) // 2 + 1
            progress = {"done": len(self.end_day_ready), "total": needed, "label": "End Day votes"}

        state: dict[str, Any] = {
            "game_type": self.game_type,
            "phase": self.phase,
            "night": self.night,
            "day": self.day,
            "alive_count": len(self.alive),
            "votes_needed": self.votes_needed(),
            "block_id": self.block,
            "block_label": self.label(self.block) if self.block else None,
            "block_votes": self.block_votes,
            "vote": vote_info,
            "progress": progress,
            "players": players_pub,
            "public_log": self.public_log[-40:],
            "winner": self.winner,
            "win_reason": self.win_reason,
        }

        if self.phase == "game_over":
            state["reveal"] = {
                "drunk_shown_as": self.drunk_shown_as,
                "bluffs": self.bluffs,
                "red_herring_label": self.label(self.red_herring_id) if self.red_herring_id else None,
                "storyteller_notes": self.storyteller_notes,
            }

        return state

    def player_state(self, pid: str) -> dict[str, Any]:
        """Private view for a single player (never leaks other players' roles)."""
        if pid not in self.players:
            raise ValueError("Unknown player.")

        shown = self.shown_role(pid)
        action: dict[str, Any] | None = None

        if self.phase == "night_actions":
            if pid in self.night_submissions:
                action = {"type": "submitted", "title": f"Night {self.night}", "prompt": "Choice locked in. Waiting for other players..."}
            else:
                action = self._night_prompt_for(pid)
        elif self.phase == "night_ravenkeeper":
            if pid == self.ravenkeeper_id:
                action = {
                    "type": "pick_players",
                    "picks": 1,
                    "allowed": list(self.players),
                    "title": f"Night {self.night} — Ravenkeeper!",
                    "prompt": "You died tonight! Choose 1 player to learn their exact character.",
                }
            else:
                action = {"type": "wait", "title": f"Night {self.night}", "prompt": "Finalizing night events..."}
        elif self.phase == "night_results":
            action = {
                "type": "night_results",
                "title": f"Night {self.night} Report",
                "messages": list(self.night_briefings.get(pid, [])),
                "ready": pid in self.night_ready,
            }
        elif self.phase == "day_discussion":
            action = {
                "type": "day_discussion",
                "can_nominate": pid in self.alive and pid not in self.nominators,
                "nominatable": [p for p in self.players if p not in self.nominated],
                "can_claim_slayer": pid in self.alive and pid not in self.slayer_claims_used,
                "end_day_ready": pid in self.end_day_ready,
                "is_alive": pid in self.alive,
            }
        elif self.phase == "day_vote":
            butler_blocked = (
                self.roles[pid] == "Butler"
                and pid in self.alive
                and self.butler_master_id is not None
                and self.vote_choices.get(self.butler_master_id) != "yes"
            )
            action = {
                "type": "day_vote",
                "can_vote": self.can_vote(pid),
                "is_ghost_vote": pid not in self.alive and pid not in self.dead_vote_used,
                "my_choice": self.vote_choices.get(pid),
                "butler_blocked": butler_blocked,
                "butler_master_label": self.label(self.butler_master_id) if (self.roles[pid] == "Butler" and self.butler_master_id) else None,
            }

        return {
            "me": {
                "id": pid,
                "seat": self.seat(pid),
                "name": self.names[pid],
                "alive": pid in self.alive,
                "shown_role": shown,
                "category": role_category(shown),
                "team": team_of_role(shown),
                "ability": ROLE_DESCRIPTIONS[shown],
                "has_ghost_vote": pid not in self.alive and pid not in self.dead_vote_used,
            },
            "action": action,
            "private_log": self.private_logs.get(pid, []),
        }

    # ------------------------------------------------------------------
    # Host / Gamemaster Total Control Overrides
    # ------------------------------------------------------------------

    def gm_state(self) -> dict[str, Any]:
        """Full secret Grimoire + live submission status for the local Host Console only."""
        rows = []
        for pid in self.players:
            role = self.roles[pid]
            flags = []
            if role == "Drunk" and self.drunk_shown_as:
                flags.append(f"thinks {self.drunk_shown_as}")
            if pid == self.poisoned_id:
                flags.append("Poisoned")
            if pid == self.monk_protected_id:
                flags.append("Monk Protected")
            if pid == self.red_herring_id:
                flags.append("Red Herring")
            if pid == self.butler_master_id:
                flags.append("Butler's Master")
            if self.initial_roles.get(pid) != role:
                flags.append(f"was {self.initial_roles[pid]}")

            pending = False
            if self.phase == "night_actions" and pid in self.alive and pid not in self.night_submissions:
                pending = True
            elif self.phase == "night_ravenkeeper" and pid == self.ravenkeeper_id:
                pending = True
            elif self.phase == "night_results" and pid in (set(self.alive) | set(self.pending_night_deaths)) and pid not in self.night_ready:
                pending = True
            elif self.phase == "day_vote" and self.can_vote(pid) and pid not in self.vote_choices:
                pending = True

            rows.append({
                "id": pid,
                "seat": self.seat(pid),
                "name": self.names[pid],
                "alive": pid in self.alive,
                "role": role,
                "shown_role": self.shown_role(pid),
                "team": team_of_role(role),
                "category": role_category(role),
                "flags": flags,
                "pending": pending,
            })

        return {
            "players": rows,
            "drunk_shown_as": self.drunk_shown_as,
            "bluffs": list(self.bluffs),
            "red_herring_label": self.label(self.red_herring_id) if self.red_herring_id else None,
            "poisoned_label": self.label(self.poisoned_id) if self.poisoned_id else None,
            "storyteller_notes": list(self.storyteller_notes[-30:]),
        }

    def gm_force_resolve_night(self) -> None:
        if self.phase == "night_ravenkeeper":
            self.ravenkeeper_id = None
            self._resolve_night_stage_two()
            return
        if self.phase != "night_actions":
            raise ValueError("Not currently in night actions phase.")
        for pid in list(self.alive):
            if pid not in self.night_submissions:
                self.night_submissions[pid] = {"type": "skipped_by_host", "targets": []}
        self._resolve_night_stage_one()

    def gm_kill(self, pid: str) -> None:
        if pid not in self.alive:
            raise ValueError("Player is not alive.")
        alive_before = len(self.alive)
        was_demon = self.roles[pid] in DEMONS
        was_poisoner = self.roles[pid] == "Poisoner"
        self.alive.remove(pid)
        if was_poisoner:
            self.poisoned_id = None
        self._add_public(f"**{self.label(pid)}** has died (GM). They keep 1 ghost vote.", kind="death")
        if was_demon:
            self._check_scarlet_woman_takeover(alive_before)
        self._check_win_conditions()

    def gm_revive(self, pid: str) -> None:
        if pid not in self.players:
            raise ValueError("Unknown player.")
        if pid in self.alive:
            raise ValueError("Player is already alive.")
        self.alive.append(pid)
        # Keep alive ordered by seat
        self.alive.sort(key=lambda p: self.players.index(p))
        if pid in self.dead_vote_used:
            self.dead_vote_used.remove(pid)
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
        if winner not in ("Good", "Evil"):
            raise ValueError("Winner must be 'Good' or 'Evil'.")
        self._finish(winner, reason or "Declared by the Game Master.")

    # ------------------------------------------------------------------
    # Serialization (JSON crash-recovery)
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "game_type": self.game_type,
            "small_game_evil_info": self.small_game_evil_info,
            "misregister_prob": self.misregister_prob,
            "players": self.players,
            "names": self.names,
            "roles": self.roles,
            "initial_roles": self.initial_roles,
            "drunk_shown_as": self.drunk_shown_as,
            "bluffs": self.bluffs,
            "red_herring_id": self.red_herring_id,
            "alive": self.alive,
            "dead_vote_used": self.dead_vote_used,
            "night": self.night,
            "day": self.day,
            "phase": self.phase,
            "poisoned_id": self.poisoned_id,
            "monk_protected_id": self.monk_protected_id,
            "butler_master_id": self.butler_master_id,
            "virgin_used": self.virgin_used,
            "slayer_claims_used": self.slayer_claims_used,
            "night_submissions": self.night_submissions,
            "night_ready": self.night_ready,
            "pending_night_deaths": self.pending_night_deaths,
            "ravenkeeper_id": self.ravenkeeper_id,
            "pending_ft_picks": self.pending_ft_picks,
            "last_night_summary": self.last_night_summary,
            "executed_today": self.executed_today,
            "executed_and_died_today": self.executed_and_died_today,
            "nominators": self.nominators,
            "nominated": self.nominated,
            "vote_on": self.vote_on,
            "vote_nominator": self.vote_nominator,
            "vote_choices": self.vote_choices,
            "block": self.block,
            "block_votes": self.block_votes,
            "end_day_ready": self.end_day_ready,
            "public_log": self.public_log,
            "private_logs": self.private_logs,
            "night_briefings": self.night_briefings,
            "storyteller_notes": self.storyteller_notes,
            "winner": self.winner,
            "win_reason": self.win_reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], rng: random.Random | None = None) -> "BotcEngine":
        eng = cls.__new__(cls)
        eng.rng = rng or random.Random()
        for k, v in data.items():
            if k != "game_type":
                setattr(eng, k, v)
        return eng
