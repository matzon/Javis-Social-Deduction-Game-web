import pytest

from javis.features.botc.role_generation import generate_roles
from javis.features.botc.roles import OUTSIDERS, SETUP_COUNTS
from javis.features.botc.table import alive_neighbours


@pytest.mark.parametrize("players", range(5, 16))
def test_baron_adds_two_outsiders(players):
    for _ in range(200):
        setup = generate_roles(players)
        outsider_count = sum(role in OUTSIDERS for role in setup["roles"])
        expected = SETUP_COUNTS[players][1] + (2 if "Baron" in setup["roles"] else 0)

        assert outsider_count == expected
        assert len(setup["roles"]) == players
        assert not set(setup["bluffs"]) & set(setup["roles"])


def test_neighbours_skip_dead_players_and_wrap_around():
    players = [
        {"alive": True},   # seat 0
        {"alive": False},  # seat 1 (dead)
        {"alive": True},   # seat 2
        {"alive": True},   # seat 3
    ]

    assert alive_neighbours(players, 0) == (3, 2)
