import json
from dataclasses import is_dataclass

from javis.features.botc.discord import BotcGame
from javis.features.botc.experimental_roles import Doubter


def test_character_dataclass_uses_role_defaults_and_instance_overrides():
    living = Doubter()
    dead = Doubter(state="dead", deadvote=False)

    assert is_dataclass(living)
    assert (living.name, living.category, living.state, living.deadvote) == (
        "Doubter", "Outsider", "alive", True
    )
    assert (dead.state, dead.deadvote) == ("dead", False)


def test_botc_game_round_trips_json_with_integer_ids():
    game = BotcGame(channel_id=11, host_id=22, host_name="Storyteller")
    game.players = [22, 33]
    game.names = {22: "Storyteller", 33: "Player"}
    game.roles = {33: "Empath"}

    payload = json.loads(json.dumps(game.to_dict()))
    restored = BotcGame.from_dict(payload)

    assert restored == game
    assert all(isinstance(user_id, int) for user_id in restored.names)
    assert all(isinstance(user_id, int) for user_id in restored.roles)
