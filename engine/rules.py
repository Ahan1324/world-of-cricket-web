"""
Format rules as data. The match engine reads these; the politics system (later) edits them.
Defaults live in data/rules/formats.json and are copied into each World at creation.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

DEFAULT_RULES_FILE = Path(__file__).resolve().parent.parent / "data" / "rules" / "formats.json"


@dataclass(frozen=True)
class FormatRules:
    name: str
    skill_format: str                 # which skill set players use (t20 / odi / test)
    innings_per_side: int
    balls_per_innings: int | None     # None = unlimited (multi-day)
    balls_per_over: int
    max_balls_per_bowler: int | None
    powerplay_balls: int
    fielders_outside_circle_powerplay: int | None
    fielders_outside_circle: int | None
    bouncers_per_over: int
    days: int                         # scheduled days (1 for limited overs)
    follow_on_lead: int | None
    new_ball_after_overs: int | None

    @classmethod
    def from_dict(cls, d: dict) -> "FormatRules":
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"unknown rule fields: {sorted(unknown)}")
        return cls(**d)

    def to_dict(self) -> dict:
        return asdict(self)


def load_default_rules(path: Path = DEFAULT_RULES_FILE) -> dict[str, dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {k: FormatRules.from_dict(v).to_dict() for k, v in raw.items()}   # validates every format


def get(world, fmt: str) -> FormatRules:
    return FormatRules.from_dict(world.rules[fmt])
