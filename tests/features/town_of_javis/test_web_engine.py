"""Exhaustive tests for the Autonomous Town of Javis (25 roles) engine."""

import random

import pytest

from javis.features.town_of_javis.web_engine import JavisEngine


def make_players(n: int) -> list[tuple[str, str]]:
    return [(f"p{i}", f"Player{i}") for i in range(1, n + 1)]


def submit_all_skip(eng: JavisEngine, overrides: dict[str, dict] | None = None) -> None:
    """Submit custom actions for specified players and skip/decoy for everyone else."""
    overrides = overrides or {}
    for pid in list(eng.alive):
        if pid in eng.night_submissions:
            continue
        if pid in overrides:
            ov = overrides[pid]
            eng.submit_night_action(
                pid,
                ov.get("targets"),
                mode=ov.get("mode"),
                skip=ov.get("skip", False),
            )
        else:
            prompt = eng._night_prompt_for(pid)
            if prompt["type"] == "pick_players" and not prompt.get("allow_skip", True):
                eng.submit_night_action(pid, prompt["allowed"][: prompt["picks"]])
            else:
                eng.submit_night_action(pid, [], skip=True)


# ------------------------------------------------------------------
# Core Mafia, Protection, Info & Framing Interactions
# ------------------------------------------------------------------

def test_doctor_heal_sheriff_seer_spy_tracker_consig_framer():
    players = make_players(8)
    roles = {
        "p1": "Doctor",
        "p2": "Sheriff",
        "p3": "Seer",
        "p4": "Spy",
        "p5": "Tracker",
        "p6": "Godfather",
        "p7": "Mafioso",
        "p8": "Framer",
    }
    eng = JavisEngine(players, rng=random.Random(1), preset_roles=roles)
    # Night 1:
    # - Godfather orders hit on p2 -> Mafioso visits p2!
    # - Doctor heals p2 -> p2 survives!
    # - Framer frames p1 (Doctor) -> Sheriff & Seer see p1 as Suspicious/Mafia!
    # - Tracker follows p7 (Mafioso) -> sees p7 visited p2!
    # - Spy sees Mafia visited p1 & p2!
    submit_all_skip(
        eng,
        overrides={
            "p1": {"targets": ["p2"]},
            "p2": {"targets": ["p1"]},
            "p3": {"targets": ["p1"]},
            "p5": {"targets": ["p7"]},
            "p6": {"targets": ["p2"]},
            "p7": {"targets": ["p3"]},  # Overridden by Godfather!
            "p8": {"targets": ["p1"]},
        },
    )
    assert eng.phase == "night_results"
    assert "p2" in eng.alive  # Saved by Doctor!
    assert "p3" in eng.alive  # Godfather overrode Mafioso!
    assert any("saved" in m.lower() for m in eng.night_briefings["p1"])
    assert any("SUSPICIOUS" in m for m in eng.night_briefings["p2"])  # Framed!
    assert any("Mafia" in m for m in eng.night_briefings["p3"])       # Framed!
    assert any("Player2" in m for m in eng.night_briefings["p5"])     # Tracker saw Mafioso visit p2!
    assert any("Player1" in m and "Player2" in m for m in eng.night_briefings["p4"])  # Spy!


def test_godfather_not_suspicious_to_sheriff_and_consigliere_exact_role():
    players = make_players(6)
    roles = {
        "p1": "Sheriff",
        "p2": "Doctor",
        "p3": "Seer",
        "p4": "Godfather",
        "p5": "Consigliere",
        "p6": "Survivor",
    }
    eng = JavisEngine(players, rng=random.Random(1), preset_roles=roles)
    submit_all_skip(
        eng,
        overrides={
            "p1": {"targets": ["p4"]},  # Check Godfather -> NOT suspicious
            "p5": {"targets": ["p2"]},  # Consigliere checks Doctor -> exact role "Doctor"
        },
    )
    assert any("NOT suspicious" in m for m in eng.night_briefings["p1"])
    assert any("Doctor" in m for m in eng.night_briefings["p5"])


# ------------------------------------------------------------------
# Cupid Lovebirds, Poisoner + Cure, Blackmailer
# ------------------------------------------------------------------

def test_cupid_lovebirds_heartbreak_cascade_and_poison_cure():
    players = make_players(6)
    roles = {
        "p1": "Cupid",
        "p2": "Doctor",
        "p3": "Sheriff",
        "p4": "Mafioso",
        "p5": "Poisoner",
        "p6": "Survivor",
    }
    eng = JavisEngine(players, rng=random.Random(1), preset_roles=roles)
    # Night 1: Cupid links p3 & p6; Poisoner poisons p2; Mafioso skips
    submit_all_skip(
        eng,
        overrides={
            "p1": {"targets": ["p3", "p6"]},
            "p5": {"targets": ["p2"]},
        },
    )
    assert eng.lovebirds == ["p3", "p6"]
    assert "p2" in eng.poisoned

    eng.ready_for_day("p1", force=True)
    # Skip Day 1 -> Night 2
    for p in ("p1", "p2", "p3", "p4"):
        eng.nominate(p, "skip")
    assert eng.phase == "night_actions" and eng.night == 2

    # Night 2: Doctor self-heals (cures own poison!), Mafioso kills p3 -> p6 dies of heartbreak too!
    submit_all_skip(
        eng,
        overrides={
            "p2": {"targets": ["p2"]},
            "p4": {"targets": ["p3"]},
        },
    )
    assert "p2" in eng.alive  # Poison cured!
    assert "p2" not in eng.poisoned
    assert "p3" not in eng.alive
    assert "p6" not in eng.alive  # Died of heartbreak!


def test_poison_kills_next_night_if_not_cured_and_blackmailer():
    players = make_players(7)
    roles = {
        "p1": "Sheriff",
        "p2": "Seer",
        "p3": "Tracker",
        "p4": "Survivor",
        "p5": "Mafioso",
        "p6": "Poisoner",
        "p7": "Blackmailer",
    }
    eng = JavisEngine(players, rng=random.Random(1), preset_roles=roles)
    # Night 1: Poisoner poisons p1, Blackmailer silences p2
    submit_all_skip(eng, overrides={"p6": {"targets": ["p1"]}, "p7": {"targets": ["p2"]}})
    assert "p1" in eng.alive  # Doesn't die on Night 1!
    assert "p1" in eng.poisoned

    eng.ready_for_day("p1", force=True)
    assert eng.player_state("p2")["me"]["is_blackmailed"] is True

    # Skip Day 1 -> Night 2 (need 4 votes of 7)
    for p in ("p1", "p2", "p3", "p4"):
        eng.nominate(p, "skip")
    submit_all_skip(eng)
    # p1 dies at end of Night 2 from uncured poison!
    assert "p1" not in eng.alive


# ------------------------------------------------------------------
# Jailor, Serial Killer, Veteran, Hunter, Witch, Arsonist, GA, Amnesiac
# ------------------------------------------------------------------

def test_jailor_sk_stab_and_jailor_execute_and_veteran_alert():
    players = make_players(7)
    roles = {
        "p1": "Jailor",
        "p2": "Veteran",
        "p3": "Sheriff",
        "p4": "Doctor",
        "p5": "Mafioso",
        "p6": "Serial Killer",
        "p7": "Survivor",
    }
    eng = JavisEngine(players, rng=random.Random(1), preset_roles=roles)
    # Night 1: Jailor jails SK (p6) without executing -> SK stabs Jailor (p1), Doctor heals p1!
    # Veteran (p2) goes on alert -> Sheriff (p3) & Mafioso (p5) visit p2 and BOTH die!
    submit_all_skip(
        eng,
        overrides={
            "p1": {"targets": ["p6"], "mode": "jail"},
            "p2": {"mode": "alert"},
            "p3": {"targets": ["p2"]},
            "p4": {"targets": ["p1"]},
            "p5": {"targets": ["p2"]},
            "p6": {"targets": ["p4"]},  # Roleblocked by Jailor!
        },
    )
    assert "p1" in eng.alive      # Healed from SK stab!
    assert "p4" in eng.alive      # SK was jailed!
    assert "p2" in eng.alive      # Veteran survived!
    assert "p3" not in eng.alive  # Shot by Veteran!
    assert "p5" not in eng.alive  # Shot by Veteran!

    # Advance to Night 2 -> Jailor executes SK (pierces SK basic defense!) -> Town wins!
    eng.ready_for_day("p1", force=True)
    for p in ("p1", "p2", "p4"):
        eng.nominate(p, "skip")
    submit_all_skip(
        eng,
        overrides={"p1": {"targets": ["p6"], "mode": "execute"}},
    )
    assert "p6" not in eng.alive
    assert eng.phase == "game_over"
    assert eng.winner == "Town"
    assert any("Survivor" in w for w in eng.secondary_winners)


def test_arsonist_douse_ignite_vs_guardian_angel_and_doctor():
    players = make_players(7)
    roles = {
        "p1": "Doctor",
        "p2": "Sheriff",
        "p3": "Guardian Angel",
        "p4": "Godfather",
        "p5": "Framer",
        "p6": "Arsonist",
        "p7": "Survivor",
    }
    eng = JavisEngine(players, rng=random.Random(1), preset_roles=roles, preset_targets={"p3": "p2"})

    # Night 1: Arsonist douses p2 (GA's target)
    submit_all_skip(eng, overrides={"p6": {"targets": ["p2"], "mode": "douse"}})
    assert "p2" in eng.doused
    eng.ready_for_day("p1", force=True)
    for p in ("p1", "p2", "p3", "p4"):
        eng.nominate(p, "skip")

    # Night 2: Arsonist douses p4 (Godfather)
    submit_all_skip(eng, overrides={"p6": {"targets": ["p4"], "mode": "douse"}})
    assert set(eng.doused) == {"p2", "p4"}
    eng.ready_for_day("p1", force=True)
    for p in ("p1", "p2", "p3", "p4"):
        eng.nominate(p, "skip")

    # Night 3: Arsonist ignites! Doctor heals p4 (does NOT stop ignite!), GA protects p2 (SAVES p2!)
    submit_all_skip(
        eng,
        overrides={
            "p1": {"targets": ["p4"]},
            "p3": {"mode": "protect"},
            "p6": {"mode": "ignite"},
        },
    )
    assert "p2" in eng.alive      # GA stopped unstoppable ignite!
    assert "p4" not in eng.alive  # Godfather burned through basic defense + Doctor heal!


def test_witch_redirect_and_amnesiac_remember_and_hunter():
    players = make_players(7)
    roles = {
        "p1": "Hunter",
        "p2": "Sheriff",
        "p3": "Priest",
        "p4": "Mafioso",
        "p5": "Witch",
        "p6": "Amnesiac",
        "p7": "Survivor",
    }
    eng = JavisEngine(players, rng=random.Random(1), preset_roles=roles)
    # Night 1: Witch forces Mafioso (who clicked skip!) to kill p2 (Sheriff)!
    submit_all_skip(eng, overrides={"p5": {"targets": ["p4", "p2"]}})
    assert "p2" not in eng.alive
    assert any("Mafioso" in m for m in eng.night_briefings["p5"])  # Witch learned role!

    eng.ready_for_day("p1", force=True)
    for p in ("p1", "p3", "p4", "p5"):
        eng.nominate(p, "skip")

    # Night 2: Amnesiac remembers dead p2 (Sheriff); Hunter shoots p4 (Mafioso) -> Town wins!
    submit_all_skip(
        eng,
        overrides={
            "p1": {"targets": ["p4"]},
            "p6": {"targets": ["p2"]},
        },
    )
    assert eng.roles["p6"] == "Sheriff"
    assert "p4" not in eng.alive
    assert eng.phase == "game_over"
    assert eng.winner == "Town"


# ------------------------------------------------------------------
# Day Voting, Mayor Weighted Vote, Jester, Executioner, Mafia Chat
# ------------------------------------------------------------------

def test_mayor_reveal_weighted_vote_jester_and_executioner():
    players = make_players(6)
    roles = {
        "p1": "Mayor",
        "p2": "Sheriff",
        "p3": "Doctor",
        "p4": "Mafioso",
        "p5": "Jester",
        "p6": "Executioner",
    }
    eng = JavisEngine(players, rng=random.Random(1), preset_roles=roles, preset_targets={"p6": "p2"})
    submit_all_skip(eng)
    eng.ready_for_day("p1", force=True)

    # Mafia chat works for Mafioso, blocked for Mayor
    eng.send_mafia_chat("p4", "Let's push p2")
    assert len(eng.mafia_chat) == 1
    with pytest.raises(ValueError, match="Mafia"):
        eng.send_mafia_chat("p1", "hello")

    # Mayor reveals (6 players -> vote weight = 2)
    eng.reveal_mayor("p1")
    assert eng.vote_weight("p1") == 2

    # Need 4 votes (6//2 + 1). Mayor (2) + p4 (1) + p6 (1) = 4 -> puts p2 on trial!
    eng.nominate("p1", "p2")
    eng.nominate("p4", "p2")
    eng.nominate("p6", "p2")
    assert eng.phase == "day_trial"
    assert eng.on_trial == "p2"

    # Trial: Mayor (2 guilty) vs p3 (1 inno), p4 (1 inno), p5 (abstain), p6 (1 guilty) -> 3 guilty vs 2 inno -> GUILTY!
    eng.cast_trial_vote("p1", "guilty")
    eng.cast_trial_vote("p3", "innocent")
    eng.cast_trial_vote("p4", "innocent")
    eng.cast_trial_vote("p5", "abstain")
    eng.cast_trial_vote("p6", "guilty")

    # p2 lynched -> Executioner wins (secondary), game continues to Night 2!
    assert "p2" not in eng.alive
    assert any("Executioner" in w for w in eng.secondary_winners)
    assert eng.phase == "night_actions" and eng.night == 2


def test_executioner_becomes_jester_if_target_dies_at_night():
    players = make_players(6)
    roles = {
        "p1": "Sheriff",
        "p2": "Seer",
        "p3": "Doctor",
        "p4": "Mafioso",
        "p5": "Framer",
        "p6": "Executioner",
    }
    eng = JavisEngine(players, rng=random.Random(1), preset_roles=roles, preset_targets={"p6": "p1"})
    submit_all_skip(eng, overrides={"p4": {"targets": ["p1"]}})
    assert "p1" not in eng.alive
    assert eng.roles["p6"] == "Jester"


def test_mafia_support_promoted_to_mafioso_when_killers_die():
    players = make_players(6)
    roles = {
        "p1": "Veteran",
        "p2": "Sheriff",
        "p3": "Doctor",
        "p4": "Mafioso",
        "p5": "Framer",
        "p6": "Survivor",
    }
    eng = JavisEngine(players, rng=random.Random(1), preset_roles=roles)
    # Mafioso visits Veteran on alert and dies -> Framer promoted to Mafioso!
    submit_all_skip(eng, overrides={"p1": {"mode": "alert"}, "p4": {"targets": ["p1"]}})
    assert "p4" not in eng.alive
    assert eng.roles["p5"] == "Mafioso"


def test_serialization_and_zero_spoilers():
    players = make_players(8)
    eng = JavisEngine(players, rng=random.Random(12))
    pub = eng.public_state()
    for p in pub["players"]:
        assert "role" not in p  # Alive players' roles are hidden!

    data = eng.to_dict()
    restored = JavisEngine.from_dict(data, rng=random.Random(12))
    assert restored.roles == eng.roles
    assert restored.targets == eng.targets


@pytest.mark.parametrize("n_players", range(6, 16))
def test_javis_full_game_fuzz_simulation(n_players):
    """Simulate full autonomous Town of Javis games across 6..15 players."""
    for seed in range(4):
        rng = random.Random(n_players * 1000 + seed)
        eng = JavisEngine(make_players(n_players), rng=rng)
        safety = 0
        while eng.phase != "game_over":
            safety += 1
            assert safety < 250, f"Game stuck at phase {eng.phase}"

            if eng.phase == "night_actions":
                for pid in list(eng.alive):
                    prompt = eng._night_prompt_for(pid)
                    ptype = prompt["type"]
                    if ptype == "decoy":
                        eng.submit_night_action(pid, [], skip=True)
                    elif ptype == "toggle_self":
                        eng.submit_night_action(pid, mode=prompt["action_id"] if rng.random() < 0.5 else "skip", skip=rng.random() < 0.5)
                    elif ptype == "ars_action":
                        modes = [m["id"] for m in prompt["modes"]]
                        m = rng.choice(modes)
                        if m == "ignite":
                            eng.submit_night_action(pid, [], mode="ignite")
                        else:
                            eng.submit_night_action(pid, [rng.choice(prompt["allowed"])], mode="douse")
                    elif ptype == "pick_players":
                        picks = prompt["picks"]
                        allowed = prompt["allowed"]
                        if prompt.get("first_excludes_self"):
                            first_pool = [p for p in allowed if p != pid]
                            t1 = rng.choice(first_pool)
                            t2 = rng.choice(allowed)
                            eng.submit_night_action(pid, [t1, t2])
                        else:
                            chosen = rng.sample(allowed, picks)
                            mode = rng.choice([m["id"] for m in prompt["modes"]]) if "modes" in prompt else None
                            eng.submit_night_action(pid, chosen, mode=mode)
            elif eng.phase == "night_results":
                for pid in list(eng.alive):
                    if eng.phase == "night_results":
                        eng.ready_for_day(pid)
            elif eng.phase == "day_nominations":
                # Pick one random target to nominate with majority so games progress cleanly
                target = rng.choice(eng.alive) if rng.random() < 0.8 else "skip"
                for pid in list(eng.alive):
                    if eng.phase == "day_nominations":
                        eng.nominate(pid, target)
            elif eng.phase == "day_trial":
                for pid in list(eng.alive):
                    if eng.phase == "day_trial" and pid != eng.on_trial:
                        eng.cast_trial_vote(pid, rng.choice(["guilty", "guilty", "innocent"]))

        assert eng.winner is not None
        pub = eng.public_state()
        assert all("role" in p for p in pub["players"])
