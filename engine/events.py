"""Everything that happens in the world is an Event; news, fans, history and triggers read the log."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Event:
    kind: str                         # e.g. "season_start", "match_result", "injury"
    season: int
    week: int
    data: dict = field(default_factory=dict)
    actors: list[str] = field(default_factory=list)   # player / team ids involved
    day: int = 1                      # day of the week (stamped by the tick)

    def to_dict(self) -> dict:
        return asdict(self)
