import json
from dataclasses import is_dataclass

from javis.features.town_of_javis.discord import Game


def test_game_round_trips_json_with_integer_ids():
    game = Game(channel_id=11, host_id=22, host_name="Narrator")
    game.players = [22, 33]
    game.names = {22: "Narrator", 33: "Player"}
    game.roles = {33: "Sheriff"}
    game.night_actions = {33: [22]}
    game.nominations = {22: 33}
    game.trial_votes = {33: "guilty"}

    payload = json.loads(json.dumps(game.to_dict()))
    restored = Game.from_dict(payload)

    assert is_dataclass(restored)
    assert restored == game
    assert all(isinstance(user_id, int) for user_id in restored.names)
    assert all(isinstance(user_id, int) for user_id in restored.night_actions)
    assert all(isinstance(user_id, int) for user_id in restored.nominations)
    assert all(isinstance(user_id, int) for user_id in restored.trial_votes)
