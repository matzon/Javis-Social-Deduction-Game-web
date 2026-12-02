"""Exhaustive tests for the Autonomous Blood on the Clocktower (Trouble Brewing) engine."""

import random

import pytest

from javis.features.botc.web_engine import BotcEngine


def make_players(n: int) -> list[tuple[str, str]]:
    return [(f"p{i}", f"Player{i}") for i in range(1, n + 1)]


def submit_all_night(eng: BotcEngine, overrides: dict[str, list[str]] | None = None) -> None:
    """Helper to submit valid night actions for every living player."""
    overrides = overrides or {}
    for pid in list(eng.alive):
        if pid in eng.night_submissions:
            continue
        prompt = eng._night_prompt_for(pid)
        if pid in overrides:
            eng.submit_night_action(pid, overrides[pid])
        elif prompt["type"] == "decoy":
            eng.submit_night_action(pid, [])
        else:
            picks = prompt["picks"]
            eng.submit_night_action(pid, prompt["allowed"][:picks])


def advance_dawn(eng: BotcEngine) -> None:
    if eng.phase == "night_results":
        eng.ready_for_dawn("p1", force=True)


# ------------------------------------------------------------------
# Core Night 1 Info Roles (Washerwoman, Librarian, Investigator, Chef, Empath, FT, Spy)
# ------------------------------------------------------------------

def test_night1_info_roles_healthy_deterministic():
    players = make_players(8)
    setup = {
        "roles": {
            "p1": "Washerwoman",
            "p2": "Librarian",
            "p3": "Investigator",
            "p4": "Chef",
            "p5": "Empath",
            "p6": "Fortune Teller",
            "p7": "Poisoner",
            "p8": "Imp",
        },
        "drunk_shown_as": None,
        "bluffs": ["Monk", "Soldier", "Mayor"],
        "red_herring_id": "p1",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(42), preset_setup=setup)
    assert eng.phase == "night_actions"
    assert eng.night == 1

    # Poisoner poisons p1 (Washerwoman), FT checks p7 & p8 (p8 is Imp -> YES)
    submit_all_night(eng, overrides={"p7": ["p2"], "p6": ["p7", "p8"]})
    assert eng.phase == "night_results"

    # p4 Chef: p7 (Poisoner) and p8 (Imp) sit next to each other -> 1 pair!
    assert any("1" in m and "pair" in m for m in eng.night_briefings["p4"])
    # p5 Empath: neighbours are p4 (Chef, good) and p6 (FT, good) -> 0 evil!
    assert any("**0**" in m for m in eng.night_briefings["p5"])
    # p6 FT: checked p7 & p8 -> YES!
    assert any("YES" in m for m in eng.night_briefings["p6"])
    # p7 Poisoner & p8 Imp (8 players >= 7) both received Evil Info
    assert any("Minion Info" in m and "Player8" in m for m in eng.night_briefings["p7"])
    assert any("Demon Info" in m and "Player7" in m and "Monk" in m for m in eng.night_briefings["p8"])
    # p1 Washerwoman (healthy): must point to one real Townsfolk (p2..p6)
    assert any("Washerwoman" in m for m in eng.night_briefings["p1"])
    # p3 Investigator (healthy): must point to p7 as Poisoner
    assert any("Poisoner" in m and "Player7" in m for m in eng.night_briefings["p3"])


def test_librarian_zero_outsiders_when_none_in_play():
    players = make_players(5)
    setup = {
        "roles": {"p1": "Librarian", "p2": "Chef", "p3": "Empath", "p4": "Baron", "p5": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Monk", "Soldier", "Mayor"],
        "red_herring_id": "p2",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(1), preset_setup=setup)
    submit_all_night(eng)
    assert any("0 Outsiders" in m for m in eng.night_briefings["p1"])


def test_fortune_teller_red_herring_and_poison():
    players = make_players(5)
    setup = {
        "roles": {"p1": "Fortune Teller", "p2": "Chef", "p3": "Empath", "p4": "Poisoner", "p5": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Monk", "Soldier", "Mayor"],
        "red_herring_id": "p2",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(7), preset_setup=setup)
    # Poisoner poisons p3 (not FT), FT checks p2 (Red Herring!) and p3 -> YES!
    submit_all_night(eng, overrides={"p4": ["p3"], "p1": ["p2", "p3"]})
    assert any("YES" in m for m in eng.night_briefings["p1"])


def test_drunk_thinks_they_are_townsfolk_and_never_triggers_real_ability():
    players = make_players(6)
    setup = {
        "roles": {
            "p1": "Drunk",
            "p2": "Empath",
            "p3": "Chef",
            "p4": "Virgin",
            "p5": "Poisoner",
            "p6": "Imp",
        },
        "drunk_shown_as": "Slayer",
        "bluffs": ["Monk", "Soldier", "Mayor"],
        "red_herring_id": "p2",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(3), preset_setup=setup)
    # Player state hides real role "Drunk" and shows "Slayer"
    pstate = eng.player_state("p1")
    assert pstate["me"]["shown_role"] == "Slayer"
    assert "Drunk" not in str(pstate)

    submit_all_night(eng, overrides={"p5": ["p3"]})
    advance_dawn(eng)

    # Drunk-Slayer shoots the real Imp -> MUST MISS!
    eng.claim_slayer("p1", "p6")
    assert "p6" in eng.alive
    assert eng.phase == "day_discussion"

    # Drunk nominates Virgin -> Drunk is an Outsider, so Virgin MUST NOT trigger!
    eng.nominate("p1", "p4")
    assert "p1" in eng.alive
    assert eng.virgin_used is True
    assert eng.phase == "day_vote"


# ------------------------------------------------------------------
# Night 2+ Roles: Monk, Soldier, Mayor Bounce, Ravenkeeper, Undertaker, Spy
# ------------------------------------------------------------------

def test_monk_protects_and_soldier_immune():
    players = make_players(6)
    setup = {
        "roles": {"p1": "Monk", "p2": "Soldier", "p3": "Chef", "p4": "Empath", "p5": "Baron", "p6": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Virgin", "Slayer", "Mayor"],
        "red_herring_id": "p3",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(10), preset_setup=setup)
    submit_all_night(eng)
    advance_dawn(eng)
    eng.toggle_end_day_ready("p1", force=True)  # End Day 1 with no execution -> Night 2

    # Night 2: Monk protects p3, Imp attacks p3 -> saved!
    submit_all_night(eng, overrides={"p1": ["p3"], "p6": ["p3"]})
    assert "p3" in eng.alive
    assert eng.pending_night_deaths == []

    advance_dawn(eng)
    eng.toggle_end_day_ready("p1", force=True)  # Night 3

    # Night 3: Monk protects p3, Imp attacks Soldier (p2) -> saved!
    submit_all_night(eng, overrides={"p1": ["p3"], "p6": ["p2"]})
    assert "p2" in eng.alive
    assert eng.pending_night_deaths == []


def test_mayor_bounce_onto_ravenkeeper_wakes_ravenkeeper():
    players = make_players(5)
    setup = {
        "roles": {"p1": "Mayor", "p2": "Ravenkeeper", "p3": "Soldier", "p4": "Baron", "p5": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Monk", "Virgin", "Slayer"],
        "red_herring_id": "p1",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(5), preset_setup=setup)
    submit_all_night(eng)
    advance_dawn(eng)
    eng.toggle_end_day_ready("p1", force=True)  # Night 2

    # Imp attacks Mayor (p1); only non-Soldier good bounce target is Ravenkeeper (p2)!
    submit_all_night(eng, overrides={"p5": ["p1"]})
    assert "p1" in eng.alive
    assert "p2" not in eng.alive
    assert eng.phase == "night_ravenkeeper"
    assert eng.ravenkeeper_id == "p2"

    # Ravenkeeper checks p5 (Imp) and learns "Imp"!
    eng.submit_night_action("p2", ["p5"])
    assert eng.phase == "night_results"
    assert any("Imp" in m for m in eng.night_briefings["p2"])


def test_imp_star_pass_no_double_imp_with_two_minions():
    players = make_players(7)
    setup = {
        "roles": {
            "p1": "Chef", "p2": "Empath", "p3": "Monk", "p4": "Undertaker",
            "p5": "Scarlet Woman", "p6": "Baron", "p7": "Imp",
        },
        "drunk_shown_as": None,
        "bluffs": ["Virgin", "Slayer", "Mayor"],
        "red_herring_id": "p1",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(2), preset_setup=setup)
    submit_all_night(eng)
    advance_dawn(eng)
    eng.toggle_end_day_ready("p1", force=True)  # Night 2

    # Imp kills self -> star-pass to Scarlet Woman ONLY (NOT also Baron!)
    submit_all_night(eng, overrides={"p3": ["p1"], "p7": ["p7"]})
    assert "p7" not in eng.alive
    assert eng.roles["p5"] == "Imp"
    assert eng.roles["p6"] == "Baron"  # Must NOT become a second Imp!
    assert sum(1 for p in eng.alive if eng.roles[p] == "Imp") == 1


def test_monk_protects_imp_from_self_kill():
    players = make_players(5)
    setup = {
        "roles": {"p1": "Monk", "p2": "Chef", "p3": "Empath", "p4": "Baron", "p5": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Virgin", "Slayer", "Mayor"],
        "red_herring_id": "p2",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(1), preset_setup=setup)
    submit_all_night(eng)
    advance_dawn(eng)
    eng.toggle_end_day_ready("p1", force=True)  # Night 2

    submit_all_night(eng, overrides={"p1": ["p5"], "p5": ["p5"]})
    assert "p5" in eng.alive
    assert eng.roles["p4"] == "Baron"


def test_undertaker_learns_executed_role():
    players = make_players(6)
    setup = {
        "roles": {"p1": "Undertaker", "p2": "Chef", "p3": "Empath", "p4": "Drunk", "p5": "Baron", "p6": "Imp"},
        "drunk_shown_as": "Monk",
        "bluffs": ["Virgin", "Slayer", "Mayor"],
        "red_herring_id": "p2",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(1), preset_setup=setup)
    submit_all_night(eng)
    advance_dawn(eng)

    # Execute p4 (the Drunk)
    eng.nominate("p1", "p4")
    for p in ("p1", "p2", "p3"):
        eng.cast_vote(p, "yes")
    eng.close_vote()
    assert eng.block == "p4"
    eng.toggle_end_day_ready("p1", force=True)  # Executes p4 -> Night 2

    assert "p4" not in eng.alive
    submit_all_night(eng, overrides={"p6": ["p2"]})
    # Undertaker learns real role "Drunk"!
    assert any("Drunk" in m for m in eng.night_briefings["p1"])


# ------------------------------------------------------------------
# Day Abilities, Voting Rules & All 4 Win Conditions
# ------------------------------------------------------------------

def test_virgin_triggers_on_townsfolk_nominator():
    players = make_players(5)
    setup = {
        "roles": {"p1": "Virgin", "p2": "Chef", "p3": "Empath", "p4": "Baron", "p5": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Monk", "Slayer", "Mayor"],
        "red_herring_id": "p2",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(1), preset_setup=setup)
    submit_all_night(eng)
    advance_dawn(eng)

    eng.nominate("p2", "p1")
    # p2 (Chef, Townsfolk) immediately executed and day jumps to Night 2!
    assert "p2" not in eng.alive
    assert eng.phase == "night_actions"
    assert eng.night == 2


def test_scarlet_woman_at_5_alive_vs_4_alive():
    # Case A: 5 alive when Imp executed -> Scarlet Woman takes over!
    players = make_players(5)
    setup = {
        "roles": {"p1": "Chef", "p2": "Empath", "p3": "Slayer", "p4": "Scarlet Woman", "p5": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Monk", "Virgin", "Mayor"],
        "red_herring_id": "p1",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(1), preset_setup=setup)
    submit_all_night(eng)
    advance_dawn(eng)

    eng.claim_slayer("p3", "p5")  # 5 alive before Slayer kills Imp -> SW becomes Imp!
    assert "p5" not in eng.alive
    assert eng.roles["p4"] == "Imp"
    assert eng.phase == "day_discussion"  # Game continues!

    # Case B: Now only 4 alive -> executing new Imp (p4) -> Good wins!
    eng.nominate("p1", "p4")
    for p in ("p1", "p2", "p3"):
        eng.cast_vote(p, "yes")
    eng.close_vote()
    eng.toggle_end_day_ready("p1", force=True)
    assert eng.phase == "game_over"
    assert eng.winner == "Good"


def test_saint_execution_evil_wins_unless_poisoned():
    # Healthy Saint executed -> Evil wins
    players = make_players(5)
    setup = {
        "roles": {"p1": "Saint", "p2": "Chef", "p3": "Empath", "p4": "Poisoner", "p5": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Monk", "Virgin", "Mayor"],
        "red_herring_id": "p2",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(1), preset_setup=setup)
    submit_all_night(eng, overrides={"p4": ["p2"]})  # Poison p2, NOT Saint
    advance_dawn(eng)

    eng.nominate("p2", "p1")
    for p in ("p2", "p3", "p4"):
        eng.cast_vote(p, "yes")
    eng.close_vote()
    eng.toggle_end_day_ready("p2", force=True)
    assert eng.phase == "game_over"
    assert eng.winner == "Evil"

    # Poisoned Saint executed -> Evil does NOT win!
    eng2 = BotcEngine(players, misregister_prob=0.0, rng=random.Random(1), preset_setup=setup)
    submit_all_night(eng2, overrides={"p4": ["p1"]})  # Poison Saint!
    advance_dawn(eng2)

    eng2.nominate("p2", "p1")
    for p in ("p2", "p3", "p4"):
        eng2.cast_vote(p, "yes")
    eng2.close_vote()
    eng2.toggle_end_day_ready("p2", force=True)
    assert "p1" not in eng2.alive
    assert eng2.phase == "night_actions"  # Game continues!


def test_mayor_3_alive_no_execution_good_wins():
    players = make_players(5)
    setup = {
        "roles": {"p1": "Mayor", "p2": "Chef", "p3": "Empath", "p4": "Baron", "p5": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Monk", "Virgin", "Slayer"],
        "red_herring_id": "p2",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(1), preset_setup=setup)
    submit_all_night(eng)
    advance_dawn(eng)
    # Remove 2 players so exactly 3 remain (Mayor, Chef, Imp)
    eng.alive = ["p1", "p2", "p5"]
    eng.toggle_end_day_ready("p1", force=True)  # No execution with 3 alive & healthy Mayor
    assert eng.phase == "game_over"
    assert eng.winner == "Good"


def test_butler_voting_restriction_and_block_tie_and_ghost_vote():
    players = make_players(5)
    setup = {
        "roles": {"p1": "Butler", "p2": "Chef", "p3": "Empath", "p4": "Baron", "p5": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Monk", "Virgin", "Slayer"],
        "red_herring_id": "p2",
    }
    eng = BotcEngine(players, misregister_prob=0.0, rng=random.Random(1), preset_setup=setup)
    submit_all_night(eng, overrides={"p1": ["p2"]})  # Butler picks p2 as master
    advance_dawn(eng)

    # Make p3 dead (with 1 ghost vote) -> 4 alive, threshold = 2
    eng.alive.remove("p3")
    eng.nominate("p2", "p4")

    # Butler cannot vote YES before master p2 votes YES
    with pytest.raises(ValueError, match="Butler"):
        eng.cast_vote("p1", "yes")

    eng.cast_vote("p2", "yes")
    eng.cast_vote("p1", "yes")  # Now allowed!
    assert eng.vote_choices["p1"] == "yes"

    # If master lowers hand, Butler's hand auto-lowers!
    eng.cast_vote("p2", "no")
    assert eng.vote_choices["p1"] == "no"

    # Raise p2 + dead p3 (ghost vote) -> 2 votes -> p4 on the block!
    eng.cast_vote("p2", "yes")
    eng.cast_vote("p3", "yes")
    eng.close_vote()
    assert eng.block == "p4"
    assert eng.block_votes == 2
    assert "p3" in eng.dead_vote_used

    # Dead p3 tries to vote again in next nomination -> blocked!
    eng.nominate("p1", "p5")
    with pytest.raises(ValueError, match="ghost vote"):
        eng.cast_vote("p3", "yes")

    # Tie at 2 votes -> clears block, keeps block_votes=2!
    eng.cast_vote("p2", "yes")
    eng.cast_vote("p1", "yes")
    eng.close_vote()
    assert eng.block is None
    assert eng.block_votes == 2


def test_recluse_and_spy_misregistration_and_spy_grimoire():
    players = make_players(5)
    setup = {
        "roles": {"p1": "Empath", "p2": "Recluse", "p3": "Chef", "p4": "Spy", "p5": "Imp"},
        "drunk_shown_as": None,
        "bluffs": ["Monk", "Virgin", "Slayer"],
        "red_herring_id": "p3",
    }
    # misregister_prob=1.0 -> Recluse ALWAYS registers evil, Spy ALWAYS registers good
    eng = BotcEngine(players, misregister_prob=1.0, rng=random.Random(1), preset_setup=setup)
    submit_all_night(eng)
    # Empath (p1) neighbours: p5 (Imp -> evil) and p2 (Recluse -> evil) => 2!
    assert any("**2**" in m for m in eng.night_briefings["p1"])
    # Spy gets Grimoire
    assert any("Spy Grimoire" in m and "Imp" in m for m in eng.night_briefings["p4"])


def test_serialization_roundtrip_and_zero_spoilers():
    players = make_players(7)
    eng = BotcEngine(players, rng=random.Random(99))
    pub = eng.public_state()
    # Public state must NEVER contain roles before game_over!
    for p in pub["players"]:
        assert "role" not in p
    assert "reveal" not in pub

    data = eng.to_dict()
    restored = BotcEngine.from_dict(data, rng=random.Random(99))
    assert restored.roles == eng.roles
    assert restored.red_herring_id == eng.red_herring_id
    assert restored.phase == eng.phase


@pytest.mark.parametrize("n_players", range(5, 16))
def test_botc_full_game_fuzz_simulation(n_players):
    """Simulate full autonomous games across every player count 5..15 to verify zero crashes."""
    for seed in range(4):
        rng = random.Random(n_players * 100 + seed)
        eng = BotcEngine(make_players(n_players), rng=rng)
        safety = 0
        while eng.phase != "game_over":
            safety += 1
            assert safety < 200, f"Game stuck at phase {eng.phase}"

            if eng.phase == "night_actions":
                for pid in list(eng.alive):
                    prompt = eng._night_prompt_for(pid)
                    if prompt["type"] == "decoy":
                        eng.submit_night_action(pid, [])
                    else:
                        picks = rng.sample(prompt["allowed"], prompt["picks"])
                        eng.submit_night_action(pid, picks)
            elif eng.phase == "night_ravenkeeper":
                rk = eng.ravenkeeper_id
                eng.submit_night_action(rk, [rng.choice(eng.players)])
            elif eng.phase == "night_results":
                for pid in list(set(eng.alive) | set(eng.pending_night_deaths)):
                    if eng.phase == "night_results":
                        eng.ready_for_dawn(pid)
            elif eng.phase == "day_discussion":
                # Sometimes nominate & vote, sometimes end day
                nom_cands = [p for p in eng.alive if p not in eng.nominators]
                target_cands = [p for p in eng.alive if p not in eng.nominated]
                if nom_cands and target_cands and rng.random() < 0.7:
                    eng.nominate(rng.choice(nom_cands), rng.choice(target_cands))
                else:
                    eng.toggle_end_day_ready(eng.alive[0], force=True)
            elif eng.phase == "day_vote":
                for pid in eng.players:
                    if eng.can_vote(pid):
                        try:
                            eng.cast_vote(pid, rng.choice(["yes", "no"]))
                        except ValueError:
                            eng.cast_vote(pid, "no")
                eng.close_vote()

        assert eng.winner in ("Good", "Evil")
        pub = eng.public_state()
        assert "reveal" in pub
        assert all("role" in p for p in pub["players"])
