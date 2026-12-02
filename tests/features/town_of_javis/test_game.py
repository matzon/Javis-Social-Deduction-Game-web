import pytest

from javis.features.town_of_javis.game import ROLE_SLOTS, check_winner, generate_roles


# check_winner: no randomness, so we can check exact answers.

def test_town_wins_when_no_killers_left():
    assert check_winner(["Sheriff", "Doctor"]) == "Town"


def test_mafia_wins_at_half_the_table():
    assert check_winner(["Mafioso", "Sheriff"]) == "Mafia"


def test_nobody_wins_yet():
    assert check_winner(["Mafioso", "Sheriff", "Doctor"]) is None


# generate_roles is random, so we check rules that must ALWAYS hold,
# for every player count, many times.

@pytest.mark.parametrize("players", sorted(ROLE_SLOTS))
def test_one_role_per_player(players):
    for _ in range(200):
        assert len(generate_roles(players)) == players


def test_killing_neutral_wins_alone_with_one_player():
    assert check_winner(["Serial Killer", "Sheriff"]) == "Serial Killer"
