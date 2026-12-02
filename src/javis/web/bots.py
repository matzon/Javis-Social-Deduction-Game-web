"""
Smart solo-testing bots for Demo Mode (--demo).

Allows a single human player to test Blood on the Clocktower (Trouble Brewing)
and Town of Javis end-to-end with a pre-populated table of bots.
"""

from __future__ import annotations

import random
from typing import Any

from ..features.town_of_javis.game import team_of
from ..features.botc.web_engine import BotcEngine, is_evil_role
from ..features.town_of_javis.web_engine import JavisEngine

BOT_NAMES = [
    "Bot Alice",
    "Bot Ben",
    "Bot Clara",
    "Bot Dan",
    "Bot Eva",
    "Bot Felix",
    "Bot Grace",
    "Bot Hugo",
    "Bot Iris",
    "Bot Jack",
    "Bot Kira",
    "Bot Leo",
    "Bot Mia",
    "Bot Noah",
]


def next_bot_name(existing_names: set[str]) -> str:
    lower = {n.lower() for n in existing_names}
    for name in BOT_NAMES:
        if name.lower() not in lower:
            return name
    i = 1
    while f"Bot #{i}".lower() in lower:
        i += 1
    return f"Bot #{i}"


def run_bot_turns(engine: BotcEngine | JavisEngine, bot_ids: set[str], rng: random.Random | None = None) -> bool:
    """
    Advance any automatic bot decisions for the current phase.
    Returns True if any bot performed an action.
    Never blocks waiting for dead humans; pauses gracefully on day discussion
    so the human player stays in control of the pace.
    """
    if not bot_ids or engine.phase == "game_over":
        return False

    rng = rng or random.Random()
    changed = False

    # Loop a few times in case a bot action advances to another bot-only sub-phase
    # (e.g. night_actions -> night_ravenkeeper -> night_results).
    for _ in range(8):
        step_changed = False
        if isinstance(engine, BotcEngine):
            step_changed = _step_botc_bots(engine, bot_ids, rng)
        elif isinstance(engine, JavisEngine):
            step_changed = _step_javis_bots(engine, bot_ids, rng)
        if not step_changed:
            break
        changed = True
        if engine.phase == "game_over":
            break

    return changed


def _step_botc_bots(eng: BotcEngine, bot_ids: set[str], rng: random.Random) -> bool:
    changed = False

    if eng.phase == "night_actions":
        for pid in list(eng.alive):
            if pid not in bot_ids or pid in eng.night_submissions:
                continue
            prompt = eng._night_prompt_for(pid)
            if prompt["type"] == "decoy":
                eng.submit_night_action(pid, [])
            else:
                picks = prompt["picks"]
                allowed = list(prompt["allowed"])
                shown = eng.shown_role(pid)
                # Slightly smarter picks for evil roles so games feel authentic
                if shown == "Imp":
                    good_alive = [p for p in allowed if p in eng.alive and not is_evil_role(eng.roles[p])]
                    pool = good_alive or [p for p in allowed if p in eng.alive and p != pid] or allowed
                    chosen = [rng.choice(pool)]
                elif shown == "Poisoner":
                    good_alive = [p for p in allowed if p in eng.alive and not is_evil_role(eng.roles[p])]
                    pool = good_alive or allowed
                    chosen = [rng.choice(pool)]
                elif shown in ("Monk", "Butler"):
                    alive_allowed = [p for p in allowed if p in eng.alive]
                    pool = alive_allowed or allowed
                    chosen = [rng.choice(pool)]
                else:
                    alive_allowed = [p for p in allowed if p in eng.alive]
                    pool = alive_allowed if len(alive_allowed) >= picks else allowed
                    chosen = rng.sample(pool, picks)
                eng.submit_night_action(pid, chosen)
            changed = True
            if eng.phase != "night_actions":
                break
        return changed

    if eng.phase == "night_ravenkeeper":
        rk = eng.ravenkeeper_id
        if rk and rk in bot_ids:
            others = [p for p in eng.players if p != rk]
            eng.submit_night_action(rk, [rng.choice(others or eng.players)])
            return True
        return False

    if eng.phase == "night_results":
        # Only auto-ready bots; wait if a human needs to read their report (unless human is dead & wasn't killed tonight)
        req = set(eng.alive) | set(eng.pending_night_deaths)
        for pid in list(req):
            if pid in bot_ids and pid not in eng.night_ready:
                eng.ready_for_dawn(pid)
                changed = True
                if eng.phase != "night_results":
                    break
        return changed

    if eng.phase == "day_vote" and eng.vote_on is not None:
        nominee = eng.vote_on
        # Non-Butler bots vote first so Butler bot sees master's choice
        non_butlers = [p for p in eng.players if p in bot_ids and eng.roles[p] != "Butler"]
        butlers = [p for p in eng.players if p in bot_ids and eng.roles[p] == "Butler"]

        for pid in non_butlers + butlers:
            if not eng.can_vote(pid) or pid in eng.vote_choices:
                continue
            # Dead bots save ghost votes ~60% of the time unless late game
            if pid not in eng.alive and len(eng.alive) > 4 and rng.random() < 0.65:
                choice = "no"
            elif is_evil_role(eng.roles[pid]) and is_evil_role(eng.roles[nominee]):
                choice = "no"
            elif pid == nominee:
                choice = "no"
            else:
                choice = "yes" if rng.random() < 0.58 else "no"

            try:
                eng.cast_vote(pid, choice)
            except ValueError:
                eng.cast_vote(pid, "no")
            changed = True
        return changed

    if eng.phase == "day_discussion":
        # If any human has clicked "Ready to End Day", bots agree so the day finishes cleanly
        human_ready = any(p not in bot_ids for p in eng.end_day_ready)
        if human_ready:
            for pid in list(eng.alive):
                if pid in bot_ids and pid not in eng.end_day_ready:
                    eng.toggle_end_day_ready(pid)
                    changed = True
                    if eng.phase != "day_discussion":
                        break
        return changed

    return False


def _step_javis_bots(eng: JavisEngine, bot_ids: set[str], rng: random.Random) -> bool:
    changed = False

    if eng.phase == "night_actions":
        for pid in list(eng.alive):
            if pid not in bot_ids or pid in eng.night_submissions:
                continue
            prompt = eng._night_prompt_for(pid)
            ptype = prompt["type"]
            role = eng.roles[pid]

            if ptype == "decoy":
                eng.submit_night_action(pid, [], skip=True)
            elif ptype == "toggle_self":
                use_it = rng.random() < 0.45
                eng.submit_night_action(
                    pid,
                    mode=prompt["action_id"] if use_it else "skip",
                    skip=not use_it,
                )
            elif ptype == "ars_action":
                doused_alive = [p for p in eng.doused if p in eng.alive]
                if len(doused_alive) >= 2:
                    eng.submit_night_action(pid, [], mode="ignite")
                else:
                    undoused = [p for p in prompt["allowed"] if p not in eng.doused]
                    target = rng.choice(undoused or prompt["allowed"])
                    eng.submit_night_action(pid, [target], mode="douse")
            elif ptype == "pick_players":
                picks = prompt["picks"]
                allowed = list(prompt["allowed"])
                if prompt.get("first_excludes_self"):
                    first_pool = [p for p in allowed if p != pid]
                    t1 = rng.choice(first_pool)
                    t2 = rng.choice(allowed)
                    eng.submit_night_action(pid, [t1, t2])
                else:
                    chosen = rng.sample(allowed, picks)
                    mode = None
                    if "modes" in prompt:
                        mode_ids = [m["id"] for m in prompt["modes"]]
                        # Jailor executes ~35% of the time on Night 2+
                        if "execute" in mode_ids and rng.random() < 0.35:
                            mode = "execute"
                        else:
                            mode = mode_ids[0]
                    eng.submit_night_action(pid, chosen, mode=mode)
                    # Mafia bots occasionally send a flavor message in Mafia chat
                    if team_of(role) == "Mafia" and rng.random() < 0.35 and len(eng.mafia_chat) < 12:
                        try:
                            eng.send_mafia_chat(pid, f"Targeting {eng.label(chosen[0])} tonight.")
                        except ValueError:
                            pass
            changed = True
            if eng.phase != "night_actions":
                break
        return changed

    if eng.phase == "night_results":
        for pid in list(eng.alive):
            if pid in bot_ids and pid not in eng.night_ready:
                eng.ready_for_day(pid)
                changed = True
                if eng.phase != "night_results":
                    break
        return changed

    if eng.phase == "day_nominations":
        # Once any living human votes (either a player or "skip"), bots react so majority can be reached!
        human_votes = {v: t for v, t in eng.nominations.items() if v not in bot_ids and v in eng.alive}
        if human_votes:
            human_choice = next(iter(human_votes.values()))
            for pid in list(eng.alive):
                if pid not in bot_ids or pid in eng.nominations:
                    continue
                if human_choice == "skip":
                    eng.nominate(pid, "skip")
                else:
                    # Bots mostly back the nomination (except the accused or their Mafia teammates)
                    if pid == human_choice:
                        eng.nominate(pid, "skip")
                    elif team_of(eng.roles[pid]) == "Mafia" and team_of(eng.roles[human_choice]) == "Mafia":
                        others = [p for p in eng.alive if p != pid and team_of(eng.roles[p]) != "Mafia"]
                        eng.nominate(pid, rng.choice(others) if others else "skip")
                    else:
                        eng.nominate(pid, human_choice if rng.random() < 0.8 else "skip")
                changed = True
                if eng.phase != "day_nominations":
                    break
        return changed

    if eng.phase == "day_trial" and eng.on_trial is not None:
        accused = eng.on_trial
        human_is_accused = accused not in bot_ids
        human_voters_remaining = [
            p for p in eng.alive
            if p not in bot_ids and p != accused and p not in eng.trial_votes
        ]
        # Wait to cast the final bot vote if the human IS on trial so they can see the trial screen!
        bot_voters = [p for p in eng.alive if p in bot_ids and p != accused and p not in eng.trial_votes]
        if human_is_accused and not human_voters_remaining:
            bot_voters = bot_voters[:-1]  # Leave 1 bot unvoted so human can read & click "Close Trial Now"

        for pid in bot_voters:
            if team_of(eng.roles[pid]) == "Mafia" and team_of(eng.roles[accused]) == "Mafia":
                verdict = "innocent"
            else:
                verdict = rng.choices(["guilty", "innocent", "abstain"], weights=[55, 35, 10])[0]
            eng.cast_trial_vote(pid, verdict)
            changed = True
            if eng.phase != "day_trial":
                break
        return changed

    return False


def trigger_bot_nomination(engine: BotcEngine | JavisEngine, bot_ids: set[str], rng: random.Random | None = None) -> bool:
    """Explicit demo action: let an eligible bot nominate a player (or advance a spectator day)."""
    rng = rng or random.Random()
    if isinstance(engine, BotcEngine) and engine.phase == "day_discussion":
        noms = [p for p in engine.alive if p in bot_ids and p not in engine.nominators]
        targets = [p for p in engine.alive if p not in engine.nominated]
        if not noms or not targets:
            return False
        nom = rng.choice(noms)
        target_pool = [p for p in targets if p != nom] or targets
        engine.nominate(nom, rng.choice(target_pool))
        run_bot_turns(engine, bot_ids, rng)
        return True

    if isinstance(engine, JavisEngine) and engine.phase == "day_nominations":
        bots_alive = [p for p in engine.alive if p in bot_ids]
        if not bots_alive:
            return False
        target = rng.choice(engine.alive)
        for pid in bots_alive:
            if engine.phase == "day_nominations":
                engine.nominate(pid, target if pid != target else "skip")
        run_bot_turns(engine, bot_ids, rng)
        return True

    return False
