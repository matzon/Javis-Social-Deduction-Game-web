"""
The Character class. Every Clocktower role can be a subclass of it.

A subclass only sets the class attributes it needs, for example:

    class Doubter(Character):
        category = "Outsider"
        ability = "..."

Anything it leaves out falls back to the defaults below.
"""

from dataclasses import dataclass
from typing import ClassVar


@dataclass
class Character:
    """Role metadata with subclass defaults and per-instance overrides."""

    # None means "use the subclass default"; __post_init__ applies it.
    name: str | None = None
    category: str | None = None  # "Townsfolk", "Outsider", "Minion" or "Demon"
    ability: str | None = None
    triggers: str | None = None  # when the ability happens, e.g. "Each night"
    state: str | None = None  # "alive" or "dead"
    deadvote: bool | None = None  # dead players get one vote for the rest of the game
    _defaults: ClassVar[dict[str, object]] = {"state": "alive", "deadvote": True}

    def __post_init__(self) -> None:
        # Preserve subclass defaults while allowing explicit False values.
        for field_name in ("name", "category", "ability", "triggers", "state", "deadvote"):
            if getattr(self, field_name) is None:
                value = getattr(type(self), field_name)
                if value is None:
                    value = self._defaults.get(field_name)
                setattr(self, field_name, value)

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        # A subclass without a name gets its class name, e.g. "Doubter"
        if not cls.__dict__.get("name"):
            cls.name = cls.__name__

    def print_info(self) -> None:
        """Print this character's info."""
        print(f"| Name: {self.name} | Category: {self.category} "
              f"| Ability: {self.ability} | Triggers: {self.triggers} "
              f"| State: {self.state} | DeadVote: {self.deadvote} |")
