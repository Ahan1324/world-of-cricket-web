"""
Commentary for the ball-by-ball feed, from what the match engine logged about each ball: the delivery (pace,
length, variation, movement, how well it was bowled), the field and the plan it implies, the batter's aggression
and the shot he played, the moment that left the score alone, how he got out, and the state of play (free hit,
new ball, a tiring bowler, his safe ball after a boundary, a field change, milestones).

A ball becomes a set of tags, `namespace:value` (VOCAB lists every one with its meaning). The lines are a plain
text bank (data/commentary/lines.txt) of blocks:

    @play r:4 shot:loft field:ring        a header: the slot, then tags the ball must have (!tag: must not have)
    {batter} goes over the top of the ring and it runs away for FOUR.
    clears the infield with ease, FOUR.

A block matches a ball when the ball has all its tags; the blocks with the highest weight win and their lines are
pooled. A tag weighs 1, a moment or a way out 4 and a milestone 5 (WEIGHT), so what happened always outranks the
circumstances. The ball's own line reads as on a scorecard site, after the feed's "Bumrah to Head, FOUR,":

    the delivery   built here from the ball (delivery()): a length and a line, sometimes the speed, the variation,
                   the movement ("back of a length outside off at 142kph, nips back in"); not every part every ball
    play           the stroke and what came of it, in the active voice ("{batter} rocks back and {hits} it {thru}")
    line           a whole line on its own (no delivery): wides, no-balls, byes, run outs

Every ball has a line (off, wide, stumps, pads) and a zone (yorker, full, length, short, bouncer) as tags, drawn
from what the ball did (bowled and lbw are on the stumps, edges outside off, the field's plan otherwise), and a
stroke that fits them, its kind (soft, ground, air) set by the shot and the result (stroke()): {hits} is its verb,
{stroke} its noun, and {to} {thru} {deep} {over} {pos} {dpos} {at} where it went, so a play line says the shot and
where it went without knowing which shot it was.

Everything else is a side comment, its own entry in the feed between balls (feed()):

    before the field changing, the chase's equation at the start of an over, the hat-trick ball, a new spell
    after  milestones, a plan that worked, a tiring bowler, streaks, partnerships

A note block without a chance is a must (milestones, the big moments) and always shows. One with a chance (%40) is
an aside: it rolls its chance, comes at least NOTE_GAP balls after the last aside, and the same block not within
REPEAT_GAP balls, so side comments stay occasional. A header may end with -lead or -after: its lines take no
delivery in front / no after-note (they already say everything), and with a chance (%5) a play or line block is a
rare line that turns up only now and then. The best of play and line wins (ties pooled). The placeholders are listed
in PLACEHOLDERS; a line that needs a value the ball lacks is skipped.

The match situation comes from the balls before (annotate(): the chase and its last over and ball, the winning hit,
a tie, a defended total, partnerships, team hundreds, the over's runs, maidens, streaks of boundaries, sixes, dots
and wickets, hat-tricks, a new spell, collapses, the lower order, an early rescue, a milestone's pace, the nineties),
as tags in the sit, over and streak namespaces and more milestones, so bespoke lines can be written for them.
The pick is seeded by the ball, so a ball keeps its line across reloads. More lines are added through
tools/commentary_lab.py (gaps, prompt, add), which keeps the bank token-cheap to grow with an AI model.
"""
from __future__ import annotations

import random
import re
import zlib
from functools import lru_cache

from engine.paths import DATA  # noqa: E402  (the bundle's data when packaged)

BANK = DATA / "commentary" / "lines.txt"
SLOTS = ("play", "line", "before", "after")
WEIGHT = {"m": 4, "out": 4, "ms": 5, "var": 2, "sit": 2, "over": 3, "streak": 2,   # a block's weight is its tags' (others 1)
          "bowl:pace": 0, "bowl:spin": 0, "bowl:finger": 0, "bowl:wrist": 0,    # these only pick the words
          # the rare and decisive outrank everything else about the ball
          "sit:win": 6, "sit:tie": 6, "sit:defended": 6, "ms:hattrick": 8, "over:sixsixes": 10, "ms:triple": 6,
          # side stories rank below a batter's or bowler's own milestone
          "ms:teamhundred": 3, "ms:stand50": 3, "ms:stand100": 3, "ms:hatball": 3, "ms:nineties": 3,
          "sit:lastball": 5}
END = {"sit:win", "sit:tie", "sit:defended"}
FLAGS = ("-lead", "-after")                # a play block's lines take no delivery / no after-note (they say it all)
NOTE_GAP, REPEAT_GAP = 6, 36               # legal balls: between asides, and before one block's aside comes again

# Every tag a ball can carry: namespace -> {value: meaning}. The glossary an AI writer gets (commentary_lab prompt).
VOCAB = {
    "r": {"0": "dot ball", "1": "single", "2": "two", "3": "three", "4": "four", "5": "five (overthrows)", "6": "six",
          "out": "wicket", "wide": "wide", "nb": "no-ball", "bye": "byes / leg byes"},
    "out": {"bowled": "bowled", "lbw": "lbw", "caught": "any catch", "behind": "caught keeper or slips",
            "keeper": "caught by the keeper", "slip": "caught in the cordon", "ring": "caught in the ring",
            "deep": "caught in the deep", "cab": "caught and bowled", "stumped": "stumped", "runout": "run out",
            "hitwicket": "hit wicket"},
    "m": {"beaten": "played and missed", "mistimed": "off the toe / inside half", "edge": "edged, safe",
          "pads": "struck on the pad, shout turned down", "nomans": "in the air, falls safe",
          "dropped": "catch put down", "missedst": "stumping missed", "notgiven": "plumb lbw not given",
          "missedro": "run-out chance missed"},
    "bowl": {"pace": "seamer", "spin": "spinner", "finger": "finger spinner", "wrist": "wrist spinner",
             "express": "145+ km/h", "medium": "under 128 km/h", "tired": "bowler tiring", "longspell": "deep into a long spell"},
    "len": {"yorker": "yorker", "full": "full", "good": "good length", "short": "short", "bouncer": "bouncer",
            "fulltoss": "full toss", "longhop": "long hop", "halfvolley": "half volley", "wideoff": "wide outside off",
            "onpads": "on the pads"},
    "zone": {"yorker": "yorker", "full": "full, half volley or full toss: front foot", "length": "good length",
             "short": "short of a length or long hop: back foot", "bouncer": "bouncer (pace)"},
    "line": {"off": "outside off / off stump", "wide": "wide outside off", "stumps": "at the stumps (or the body if short)",
             "pads": "on the pads / leg side"},
    "var": {"slower": "slower ball", "quicker": "spinner's quicker one", "googly": "googly / wrong'un",
            "flipper": "flipper", "armball": "arm ball", "carrom": "carrom ball", "reverse": "reverse swing",
            "yorker": "yorker as a variation", "bouncer": "bouncer as a variation"},
    "mv": {"swing": "swung", "bigswing": "swung a long way", "seam": "seamed off the pitch", "bounce": "extra bounce",
           "skid": "kept low / skidded", "turn": "turned sharply", "drift": "drifted in the air", "straight": "did nothing"},
    "q": {"peach": "superbly bowled", "tidy": "well bowled", "par": "ordinary execution", "poor": "off target",
          "loose": "a loose ball", "threat": "a real wicket-taking ball"},
    "field": {"balanced": "standard field", "spread": "field spread, boundary riders", "ring": "ring in to save one",
              "close": "catchers round the bat", "off": "off side stacked", "leg": "leg side packed",
              "pp": "powerplay, two out", "new": "the field has just changed"},
    "plan": {"on": "ball fits the field's plan", "off": "ball wrong for the field"},
    "fit": {"good": "field suits this bowler", "par": "field neither suits nor hurts him", "poor": "field does not suit him"},
    "shot": {"defend": "defensive shot", "work": "worked into gaps", "drive": "along the ground, attacking",
             "loft": "in the air"},
    "aggr": {"dig": "digging in (levels 1-3)", "steady": "normal tempo (4-6)", "attack": "attacking (7-8)",
             "slog": "all-out slog (9-10)"},
    "bat": {"new": "just in", "set": "well set", "tired": "batter tiring"},
    "ctx": {"freehit": "free hit", "newball": "brand-new ball", "oldball": "old, soft ball", "pp": "powerplay",
            "death": "death overs", "safe": "bowler's safe ball after a boundary this over",
            "shake": "a field change still unsettling them"},
    "ms": {"offmark": "off the mark", "fifty": "reaches 50", "hundred": "reaches 100", "big": "reaches 150 / 200",
           "duck": "out for 0", "golden": "out first ball", "three": "bowler's 3rd wicket", "fivefor": "bowler's 5th wicket",
           "triple": "reaches 300", "fast": "milestone reached at a blistering rate", "slow": "milestone after a long grind",
           "nineties": "in the nineties, not yet 100", "outnear": "out on 45-49 or 95-99",
           "fourfor": "bowler's 4th wicket", "twointwo": "bowler's 2nd wicket in 2 balls", "hatball": "on a hat-trick (any result)",
           "hattrick": "HAT-TRICK", "stand50": "partnership reaches 50", "stand100": "partnership reaches 100, 150, ...",
           "teamhundred": "team reaches 100, 200, ..."},
    "sit": {"setting": "batting first", "chase": "chasing a target", "fourth": "Test fourth-innings chase",
            "close": "chase finely poised late on", "easy": "chase all but won", "steep": "chase slipping away",
            "lastover": "last over of the innings", "lastball": "last ball of the innings", "need4": "4 or 5 needed off the last ball",
            "need6": "6 needed off the last ball", "win": "this ball wins the chase", "tie": "this ball ties the match",
            "defended": "this ball ends the chase short: bowling side wins", "rescue": "team was in early trouble (4 down cheaply)",
            "tail": "lower order batting (7+ down)", "lastpair": "last pair (9 down)", "collapse": "3rd+ wicket in 18 balls",
            "allout": "10th wicket", "firstball": "first ball of the innings", "newspell": "bowler's first ball of a new spell"},
    "over": {"first": "first ball of an over", "maiden": "completes a maiden", "wmaiden": "completes a wicket maiden", "big": "over passes 20 runs",
             "huge": "over passes 30 runs", "two": "2nd wicket of the over", "three": "3rd wicket of the over",
             "sixsixes": "six sixes in the over"},
    "streak": {"b2": "2nd boundary in a row", "b3": "3rd+ boundary in a row", "s3": "3rd+ six in a row",
               "dots": "12+ dot balls in a row", "wkts2": "wickets off consecutive balls (any bowler)"},
}
PLACEHOLDERS = {"bowler": "bowler's surname", "batter": "striker's surname", "non": "non-striker's surname",
                "fielder": "catcher / thrower (wickets)", "speed": "km/h (pace only)", "ball": "the delivery in words",
                "hits": "the stroke's verb, fits the ball: drives / pulls / sweeps / flicks ...",
                "stroke": "the stroke as a noun: the drive / the pull ...", "to": "along the ground to a fielder: to cover",
                "thru": "past the field: through the covers", "deep": "to a boundary fielder: to deep cover",
                "over": "in the air: over extra cover", "pos": "the ring fielder: cover", "dpos": "the deep fielder: deep cover",
                "at": "where a catch was taken: at cover / at long-on",
                "plan": "the field in words, a clause", "score": "batter's score after the ball", "balls": "balls he has faced",
                "wkts": "bowler's wickets in the innings", "total": "team score after the ball, as 143/4",
                "need": "runs needed after the ball (chase)", "left": "balls left after the ball", "rate": "required rate (chase)",
                "target": "the target", "mark": "team milestone reached (100, 200 ...)", "stand": "partnership runs",
                "standballs": "partnership balls", "overruns": "runs off the over so far",
                "needb": "runs needed before the ball (leads)", "leftb": "balls left before the ball (leads)"}

RUNS = {0: "0", 1: "1", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6"}
LENGTH = {"yorker": "yorker", "full": "full", "good": "good", "short": "short", "bouncer": "bouncer", "full toss": "fulltoss",
          "long hop": "longhop", "half volley": "halfvolley", "wide of off": "wideoff", "on the pads": "onpads"}
VARIATION = {"slower": "slower", "quicker": "quicker", "googly": "googly", "flipper": "flipper", "arm ball": "armball",
             "carrom": "carrom", "reverse": "reverse", "yorker": "yorker", "bouncer": "bouncer"}
MOMENT = {"beaten": "beaten", "mistimed": "mistimed", "edge": "edge", "pads": "pads", "lbw shout": "pads",
          "no man's land": "nomans", "dropped": "dropped", "missed stumping": "missedst", "not given": "notgiven",
          "missed run out": "missedro"}
WHERE = {"bowled": "bowled", "lbw": "lbw", "ring": "ring", "deep": "deep", "cb": "cab", "stumped": "stumped"}
LENGTH_WORDS = {"yorker": "a yorker", "full": "a full ball", "good": "a good-length ball", "short": "a short ball",
                "bouncer": "a bouncer", "full toss": "a full toss", "long hop": "a long hop", "half volley": "a half volley",
                "wide of off": "a wide one outside off", "on the pads": "one on the pads"}
VARIATION_WORDS = {"slower": "the slower ball", "googly": "the googly", "carrom": "the carrom ball", "arm ball": "the arm ball",
                   "flipper": "the flipper", "quicker": "the quicker one", "reverse": "one that reverses"}
PLAN_WORDS = {  # {plan}: the field in words, one phrasing drawn per ball
    ("off", "pace"): ("the off side packed", "seven men on the off side", "an off-side field set for the drive"),
    ("off", "spin"): ("the off side stacked", "the field all on the off side"),
    ("leg", "pace"): ("the leg side packed for the short ball", "two men back for the hook", "a leg-side trap set"),
    ("leg", "spin"): ("the leg side stacked", "men on the leg side for the sweep"),
    ("spread", "pace"): ("the field spread", "boundary riders everywhere", "the field back to save the four"),
    ("spread", "spin"): ("the field back", "men out on the rope"),
    ("ring", "pace"): ("the ring in to save the single", "the infield right up", "every single guarded"),
    ("ring", "spin"): ("the ring in to save the single", "the infield tight", "no easy singles on offer"),
    ("close", "pace"): ("slips and a gully waiting", "three slips and a gully", "the cordon in place"),
    ("close", "spin"): ("men round the bat", "a slip and short leg in", "catchers crowding the bat")}
# a ball's length against the field's plan: the balls each field is set for, and the ones it is wrong for
PLAN_ON = {"off": {"good", "full", "wideoff", "yorker"}, "leg": {"short", "bouncer", "onpads"},
           "spread": {"yorker", "good", "wideoff"}, "ring": {"good", "full", "yorker"}, "close": {"good", "full"}}
PLAN_OFF = {"off": {"onpads", "longhop", "fulltoss"}, "leg": {"wideoff", "halfvolley"},
            "spread": {"halfvolley", "fulltoss", "longhop", "onpads"}, "ring": {"longhop", "fulltoss", "halfvolley"},
            "close": {"short", "longhop", "fulltoss"}}
# thresholds on the logged numbers (delivery.py's scales)
SWING, BIG_SWING, SEAM, TURN, DRIFT = 2.0, 3.5, 1.0, 3.5, 1.3
BOUNCE_PACE, BOUNCE_SPIN, SKID = 10.0, 6.0, -4.0
EXPRESS, MEDIUM = 145.0, 128.0
PEACH, TIDY, POOR, THREAT = 1.2, 0.6, -0.8, 0.35
TIRED, BAT_TIRED = 0.92, 0.1
NEW_BALL, OLD_BALL = 0.9, 0.1

# the ball's zone and line (the engine logs a length; the line is read from what the ball did, else the field)
ZONE = {"yorker": "yorker", "full": "full", "halfvolley": "full", "fulltoss": "full", "good": "length",
        "short": "short", "longhop": "short", "bouncer": "bouncer"}
LINE_ODDS = {"balanced": (("off", 0.5), ("stumps", 0.32), ("pads", 0.1), ("wide", 0.08)),
             "off": (("off", 0.6), ("wide", 0.15), ("stumps", 0.25)), "leg": (("stumps", 0.45), ("pads", 0.35), ("off", 0.2)),
             "close": (("off", 0.6), ("stumps", 0.4)), "loose": (("wide", 0.35), ("pads", 0.35), ("off", 0.15), ("stumps", 0.15))}

# the delivery in words: (pace | spin, length) -> lengths; (zone, line) or line -> lines
LEN_W = {("pace", "yorker"): ("yorker", "full and fast", "in the blockhole"),
         ("pace", "full"): ("full", "pitched up", "fuller", "full"),
         ("pace", "halfvolley"): ("half-volley", "overpitched"), ("pace", "fulltoss"): ("full toss", "low full toss"),
         ("pace", "good"): ("good length", "on a length", "length ball", "good length"),
         ("pace", "short"): ("back of a length", "short of a length", "short", "banged in short"),
         ("pace", "bouncer"): ("bouncer", "short ball", "bumper"), ("pace", "longhop"): ("long hop", "dragged down short"),
         ("spin", "yorker"): ("fired in full", "darted in full"), ("spin", "full"): ("tossed up", "flighted", "full", "loopy and full"),
         ("spin", "halfvolley"): ("overpitched", "too full"), ("spin", "fulltoss"): ("full toss",),
         ("spin", "good"): ("on a length", "good length", "flatter", "on a length"),
         ("spin", "short"): ("short", "dragged down", "back of a length", "shorter"), ("spin", "bouncer"): ("short",),
         ("spin", "longhop"): ("long hop", "dragged down short")}
ZONE_LEN = {"yorker": "yorker", "full": "full", "length": "good", "short": "short", "bouncer": "bouncer"}
LINE_W = {"off": ("outside off", "around off", "just outside off", "in the channel outside off", "on a fourth-stump line"),
          "wide": ("wide outside off", "well wide of off stump", "wide of off"),
          "stumps": ("on middle", "on the stumps", "on middle and off", "at the stumps", "on middle and leg"),
          "pads": ("on the pads", "on leg stump", "drifting down leg", "into the pads"),
          ("yorker", "stumps"): ("on middle stump", "at the base of the stumps", "at the toes"),
          ("yorker", "pads"): ("on the toes", "at leg stump"),
          ("short", "stumps"): ("at the body", "into the ribs", "at the hip"), ("short", "pads"): ("on the hip", "down leg"),
          ("bouncer", "stumps"): ("at the head", "at the body", "at the helmet"), ("bouncer", "off"): ("outside off",),
          ("bouncer", "pads"): ("down leg", "over the leg stump"), ("bouncer", "wide"): ("wide outside off",)}
VAR_W = {"slower": ("slower ball", "off-cutter", "slower one", "knuckle ball", "back-of-the-hand slower ball", "cutter"),
         "googly": ("googly", "wrong'un"), "flipper": ("flipper",), "armball": ("arm ball",), "carrom": ("carrom ball",),
         "quicker": ("quicker one", "flatter and quicker", "darted in quicker")}
# movement: (pace | spin, mv tag) -> phrases, each "in", "away" or "" (no direction)
MOVE_W = {("pace", "bigswing"): (("swings a long way", ""), ("big inswinger", "in"), ("big outswinger", "away")),
          ("pace", "swing"): (("swinging away", "away"), ("shaping back in", "in"), ("swinging late", ""), ("a hint of swing", "")),
          ("pace", "seam"): (("nips back in", "in"), ("seams away", "away"), ("jags back", "in"), ("moves off the seam", "")),
          ("pace", "bounce"): (("climbs on him", ""), ("extra bounce", ""), ("kicks up off the surface", "")),
          ("pace", "skid"): (("keeps low", ""), ("skids through low", "")),
          ("spin", "turn"): (("turns sharply", ""), ("grips and turns", ""), ("spins away", "away"), ("turns back in", "in"), ("rips", "")),
          ("spin", "drift"): (("drifting in", "in"), ("dips and drifts", "")),
          ("spin", "bounce"): (("extra bounce", ""), ("bounces a bit more", "")),
          ("spin", "straight"): (("skids on", ""), ("goes straight on", ""))}
MOVE_ORDER = ("bigswing", "swing", "seam", "turn", "drift", "bounce", "skid", "straight")
REVERSE_W = (("reversing in", "in"), ("reverse swing", ""))
QUAL_W = ("lovely ball", "excellent delivery", "superb ball", "top delivery")

# where a stroke goes: region -> (along the ground to, past the field, to the deep, in the air, ring fielder, deep fielder)
REGION = {"cover": ("to cover", "through the covers", "to deep cover", "over cover", "cover", "deep cover"),
          "extra": ("to extra cover", "through extra cover", "to deep extra cover", "over extra cover", "extra cover", "deep extra cover"),
          "point": ("to point", "past point", "to deep point", "over point", "point", "deep point"),
          "bpoint": ("to backward point", "behind point", "down to third man", "over backward point", "backward point", "third man"),
          "third": ("to short third man", "down to third man", "to third man", "over third man", "short third man", "third man"),
          "midoff": ("to mid-off", "past mid-off", "to long-off", "over long-off", "mid-off", "long-off"),
          "straight": ("back to the bowler", "straight down the ground", "to long-off", "straight back over the bowler", "mid-off", "long-off"),
          "midon": ("to mid-on", "past mid-on", "to long-on", "over long-on", "mid-on", "long-on"),
          "midwicket": ("to midwicket", "through midwicket", "to deep midwicket", "over midwicket", "midwicket", "deep midwicket"),
          "cow": ("to midwicket", "towards cow corner", "to deep midwicket", "over cow corner", "midwicket", "deep midwicket"),
          "square": ("to square leg", "through square leg", "to deep square leg", "over square leg", "square leg", "deep square leg"),
          "fine": ("to short fine leg", "fine down the leg side", "to fine leg", "over fine leg", "short fine leg", "fine leg")}
# strokes: (verb, noun, zones, lines, kinds, regions, bowler: pace | spin | both)
STROKES = (
    ("drives", "the drive", "full", "off stumps", "ground soft", "cover extra midoff", ""),
    ("drives", "the drive", "full", "stumps", "ground soft", "straight midoff midon", ""),
    ("pushes", "the push", "full length", "off stumps", "soft", "cover midoff point midon", ""),
    ("punches", "the punch", "length short", "off stumps", "ground soft", "cover extra point midoff", ""),
    ("lofts", "the loft", "full length", "off stumps", "air", "extra midoff straight cover", ""),
    ("launches", "the big hit", "full", "stumps pads", "air", "straight midon cow", ""),
    ("slogs", "the slog", "full length", "stumps pads off", "air", "cow midwicket midon", ""),
    ("flicks", "the flick", "full length", "pads stumps", "ground soft air", "midwicket square fine", ""),
    ("clips", "the clip", "full length", "pads", "ground soft", "midwicket square fine", ""),
    ("glances", "the glance", "length short", "pads", "ground soft", "fine", ""),
    ("tucks", "the tuck", "length short", "pads stumps", "soft", "square fine midwicket", ""),
    ("works", "the nudge", "length full", "stumps pads", "soft", "midwicket midon square", ""),
    ("dabs", "the dab", "length short", "off", "soft", "third bpoint", ""),
    ("steers", "the steer", "length short", "off wide", "soft ground", "third bpoint point", ""),
    ("cuts", "the cut", "short length", "off wide", "ground soft", "point bpoint cover", ""),
    ("slashes", "the slash", "length full short", "wide", "ground air", "point bpoint third", ""),
    ("upper-cuts", "the upper cut", "short bouncer", "off wide", "air", "third", "pace"),
    ("pulls", "the pull", "short bouncer", "stumps pads off", "ground soft air", "midwicket square cow", ""),
    ("hooks", "the hook", "bouncer short", "stumps pads", "air ground", "fine square", "pace"),
    ("fends", "the fend", "bouncer short", "stumps pads off", "soft", "square fine point", "pace"),
    ("squeezes", "the squeeze", "yorker", "stumps off pads wide", "soft ground", "third fine midon midoff", ""),
    ("jams", "the dig-out", "yorker", "stumps off pads", "soft", "midon midoff straight", ""),
    ("ramps", "the ramp", "length full yorker", "stumps off", "air", "fine third", "pace"),
    ("scoops", "the scoop", "yorker full", "stumps pads", "air", "fine", "pace"),
    ("heaves", "the heave", "full length short", "stumps off pads", "air", "cow midwicket midon", ""),
    ("smashes", "the hit", "full", "stumps off", "ground air", "straight midoff midon", ""),
    ("sweeps", "the sweep", "length full", "stumps pads off", "ground soft", "square fine", "spin"),
    ("slog-sweeps", "the slog-sweep", "length full", "stumps pads off", "air", "cow midwicket square", "spin"),
    ("reverse-sweeps", "the reverse sweep", "length full", "off stumps", "ground soft", "bpoint third point", "spin"),
)


@lru_cache(maxsize=1)
def bank() -> dict:
    """The line bank: slot -> [(required tags, forbidden tags, chance, lines, flags)]."""
    try:
        return parse(BANK.read_text(encoding="utf-8"))
    except OSError:
        return {s: [] for s in SLOTS}


def parse(text: str, errors: list | None = None) -> dict:
    """Blocks of a bank text by slot. errors, if given, collects (line number, problem)."""
    out = {s: [] for s in SLOTS}
    cur = None
    for n, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("@"):
            parts = s[1:].split()
            slot = parts[0] if parts else ""
            if slot not in SLOTS:
                if errors is not None:
                    errors.append((n, f"unknown slot @{slot}"))
                cur = None
                continue
            need, never, chance, flags = [], [], 1.0, set()
            for t in parts[1:]:
                if t.startswith("%"):
                    chance = int(t[1:]) / 100
                elif t in FLAGS:
                    flags.add(t)
                elif t.startswith("!"):
                    never.append(t[1:])
                else:
                    need.append(t)
            cur = (frozenset(need), frozenset(never), chance, [], frozenset(flags))
            out[slot].append(cur)
            continue
        if cur is None:
            if errors is not None:
                errors.append((n, "line outside a block"))
            continue
        cur[3].append(s)
    return out


def short(name: str) -> str:
    """The name a commentator uses: the surname."""
    return name.split()[-1] if name else name


def dismissal(how: str | None) -> tuple[str, str | None]:
    """(kind, fielder) from scorecard text such as 'c Smith b Jones' or 'run out (Smith)'."""
    h = how or ""
    if h.startswith("run out"):
        m = re.search(r"\((.+)\)", h)
        return "runout", m and m.group(1)
    if h.startswith("lbw"):
        return "lbw", None
    if h.startswith("st "):
        return "stumped", h[3:].split(" b ")[0]
    if h.startswith("hit wicket"):
        return "hitwicket", None
    if h.startswith("c & b"):
        return "cab", None
    if h.startswith("c "):
        return "caught", h[2:].split(" b ")[0]
    return "bowled", None


def tags(e: dict, fmt: str | None = None, keepers: frozenset = frozenset()) -> tuple[set, str | None]:
    """(the ball's tags, the fielder in a dismissal) of a logged ball. keepers: the keepers' names."""
    T, fielder = set(), None
    pace = e.get("style") == "pace"
    spin = e.get("style") in ("finger", "wrist")
    limited = fmt in ("t20", "odi") if fmt else (e.get("n_out") or 6) < 6
    # the result
    if e.get("wkt"):
        T.add("r:out")
        kind, fielder = dismissal(e.get("how"))
        if kind == "caught":
            T.add("out:caught")
            where = e.get("where")
            if fielder and fielder in keepers:
                T |= {"out:behind", "out:keeper"}
            elif where == "behind":
                T |= {"out:behind", "out:slip"}
            elif where in ("ring", "deep"):
                T.add("out:" + where)
        elif kind == "stumped":
            T.add("out:stumped")
        else:
            T.add("out:" + kind)
    elif not e.get("legal", True):
        T.add("r:wide" if e.get("how") == "wide" else "r:nb")
    elif e.get("extras") and not e.get("runs"):
        T.add("r:bye")
    else:
        T.add("r:" + RUNS.get(e.get("runs", 0), "1"))
    if e.get("drama") in MOMENT:
        T.add("m:" + MOMENT[e["drama"]])
    # the bowler and the ball
    if pace:
        T.add("bowl:pace")
        sp = e.get("speed") or 0
        if sp >= EXPRESS:
            T.add("bowl:express")
        elif 0 < sp <= MEDIUM:
            T.add("bowl:medium")
    elif spin:
        T |= {"bowl:spin", "bowl:" + e["style"]}
    if e.get("tire") and e["tire"] < TIRED:
        T.add("bowl:tired")
    if e.get("late"):
        T.add("bowl:longspell")
    ln = LENGTH.get(e.get("length"))
    if ln:
        T.add("len:" + ln)
    if e.get("variation") in VARIATION:
        T.add("var:" + VARIATION[e["variation"]])
    sw, se, tu, bo = (e.get(k) or 0.0 for k in ("swing", "seam", "turn", "bounce"))
    if pace:
        if sw > SWING:
            T.add("mv:swing")
        if sw > BIG_SWING:
            T.add("mv:bigswing")
        if se > SEAM:
            T.add("mv:seam")
        if bo > BOUNCE_PACE:
            T.add("mv:bounce")
        elif bo < SKID:
            T.add("mv:skid")
        if sw < 0.6 and se < 0.4:
            T.add("mv:straight")
    elif spin:
        if tu > TURN:
            T.add("mv:turn")
        elif tu < 1.0:
            T.add("mv:straight")
        if sw > DRIFT:
            T.add("mv:drift")
        if bo > BOUNCE_SPIN:
            T.add("mv:bounce")
    if e.get("loose") or (ln in ("fulltoss", "longhop", "halfvolley", "wideoff", "onpads") and "q" not in e):
        T.add("q:loose")
    elif e.get("q") is not None:
        q = e["q"]
        T.add("q:peach" if q >= PEACH else "q:tidy" if q >= TIDY else "q:poor" if q <= POOR else "q:par")
    if (e.get("wq") or 0) >= THREAT:
        T.add("q:threat")
    # the field
    fk = e.get("field")
    if fk:
        T.add("field:" + fk)
        if fk in PLAN_ON and ln:
            if ln in PLAN_OFF[fk] or "q:loose" in T:
                T.add("plan:off")
            elif ln in PLAN_ON[fk]:
                T.add("plan:on")
    if limited and e.get("n_out") is not None and e["n_out"] <= 2:
        T |= {"field:pp", "ctx:pp"}
    if e.get("fit"):
        T.add("fit:good" if e["fit"] >= 0.4 else "fit:poor" if e["fit"] <= -0.4 else "fit:par")
    # the batter
    if e.get("shot"):
        T.add("shot:" + e["shot"])
    lv = e.get("lvl")
    if lv is not None:
        T.add("aggr:" + ("dig" if lv < 3.5 else "steady" if lv < 6.5 else "attack" if lv < 8.5 else "slog"))
    g, bb = e.get("set"), e.get("bb")
    if (g is not None and g < 0.15) or (bb is not None and bb <= 3):
        T.add("bat:new")
    elif g is not None and g >= 0.6:
        T.add("bat:set")
    if (e.get("bf") or 0) >= BAT_TIRED:
        T.add("bat:tired")
    # the state of play
    if e.get("fh"):
        T.add("ctx:freehit")
    h = e.get("h")
    if h is not None:
        if h >= NEW_BALL and pace:
            T.add("ctx:newball")
        elif h <= OLD_BALL:
            T.add("ctx:oldball")
    if limited and e.get("phase") == 2:
        T.add("ctx:death")
    if e.get("safe"):
        T.add("ctx:safe")
    if e.get("shake"):
        T.add("ctx:shake")
    # milestones
    sc, runs = e.get("sc"), e.get("runs") or 0
    if sc is not None:
        before = sc - runs
        if e.get("wkt"):
            if sc == 0:
                T.add("ms:golden" if bb == 1 else "ms:duck")
        elif runs and before == 0:
            T.add("ms:offmark")
        for mark, tag in ((50, "fifty"), (100, "hundred"), (150, "big"), (200, "big")):
            if before < mark <= sc:
                T.add("ms:" + tag)
    if e.get("wkt") and e.get("bwk") in (3, 5) and not (e.get("how") or "").startswith("run out"):
        T.add("ms:three" if e["bwk"] == 3 else "ms:fivefor")
    if e.get("legal", True) or e.get("how") != "wide":
        rng = random.Random(_seed(e) ^ 0x68E31DA4)
        z = ZONE.get(ln) or ("full" if rng.random() < 0.5 else "length")
        T |= {"zone:" + ("short" if z == "bouncer" and not pace else z), "line:" + _line(e, T, fk, rng)}
    return T, fielder


def _seed(e: dict) -> int:
    """The ball's own seed: its lines, line and stroke stay the same across reloads."""
    return zlib.crc32(f"{e.get('inn')}|{e.get('over')}|{e.get('ball')}|{e.get('legal')}|{e.get('runs')}|"
                      f"{e.get('extras')}|{e.get('batter')}".encode())


def _line(e: dict, T: set, fk: str | None, rng) -> str:
    """Where the ball was bowled: what it did decides (bowled and lbw on the stumps, edges outside off), else the
    field's plan."""
    ln = e.get("length")
    if ln == "wide of off":
        return "wide"
    if ln == "on the pads":
        return "pads"
    if T & {"out:bowled", "out:lbw", "m:notgiven"}:
        return "stumps"
    if T & {"out:behind", "m:edge"}:
        return "off" if rng.random() < 0.85 else "wide"
    if "m:pads" in T:
        return "stumps" if rng.random() < 0.7 else "pads"
    if T & {"m:beaten", "out:stumped", "m:missedst"}:
        return "off" if rng.random() < 0.7 else "stumps"
    loose = "q:loose" in T and ln in ("full toss", "long hop", "half volley")
    odds = LINE_ODDS["loose" if loose else fk if fk in LINE_ODDS else "balanced"]
    x = rng.random()
    for line, p in odds:
        x -= p
        if x < 0:
            return line
    return odds[0][0]


def values(e: dict, names: dict, fielder: str | None, rng=None, T: set | None = None) -> dict:
    pace = e.get("style") == "pace"
    fk = e.get("field")
    bat, non = names.get(e.get("batter"), ""), names.get(e.get("non"), "")
    if short(bat) != short(non):               # two batters of one surname keep their full names
        bat, non = short(bat), short(non)
    out = dict(bowler=short(names.get(e.get("bowler"), "")) or None, batter=bat or None, non=non or None,
               fielder=short(fielder) if fielder else None,
               speed=f"{e['speed']:.0f}" if e.get("speed") and pace else None, ball=describe(e),
               plan=_one(PLAN_WORDS.get((fk, "pace" if pace else "spin")), rng),
               score=e.get("sc"), balls=e.get("bb"), wkts=e.get("bwk"))
    if T is not None:
        out.update(stroke(e, T, rng or random.Random(_seed(e))))
    return out


def _tag(T: set, ns: str) -> str | None:
    return next((t[len(ns) + 1:] for t in T if t.startswith(ns + ":")), None)


def stroke(e: dict, T: set, rng) -> dict:
    """The stroke he played and where it went, fitting the ball's zone and line, the shot and the result: the
    placeholders hits, stroke, to, thru, deep, over, pos, dpos, at."""
    zone, line = _tag(T, "zone"), _tag(T, "line")
    if zone is None or line is None:
        return {}
    who, shot = "spin" if "bowl:spin" in T else "pace", e.get("shot")
    kind = "air" if T & {"r:6", "out:deep"} or shot == "loft" else "ground" if shot == "drive" or "r:4" in T else "soft"
    fits = [s for s in STROKES if kind in s[4].split() and s[6] in ("", who)]
    c = ([s for s in fits if zone in s[2].split() and line in s[3].split()]
         or [s for s in fits if zone in s[2].split()] or fits)
    verb, noun, _, _, _, regs, _ = rng.choice(c)
    to, thru, deep, over, pos, dpos = REGION[rng.choice(regs.split())]
    return dict(hits=verb, stroke=noun, to=to, thru=thru, deep=deep, over=over, pos=pos, dpos=dpos,
                at="at " + (dpos if "out:deep" in T else pos))


def delivery(e: dict, T: set, rng) -> str:
    """The ball as a commentator calls it: a length and (mostly) a line, now and then the speed, the variation and
    what it did off the pitch or in the air ("back of a length outside off at 141kph, nips back in")."""
    zone, line = _tag(T, "zone"), _tag(T, "line")
    if zone is None or line is None:
        return ""
    who = "spin" if "bowl:spin" in T else "pace"
    raw = LENGTH.get(e.get("length"))
    if raw in (None, "wideoff", "onpads") or (who, raw) not in LEN_W:
        raw = ZONE_LEN[zone]
    ln = rng.choice(LEN_W[(who, raw)])
    where = rng.choice(LINE_W.get((zone, line)) or LINE_W[line])
    head = f"{ln} {where}" if rng.random() < 0.8 else ln
    v = VARIATION.get(e.get("variation"))
    if v in VAR_W:
        var = rng.choice(("slower through the air", "held back") if v == "slower" and who == "spin" else VAR_W[v])
        head = f"{var} {where}" if rng.random() < 0.5 else f"{var}, {head}"
    sp = e.get("speed")
    if who == "pace" and sp and rng.random() < (0.6 if sp >= EXPRESS or zone in ("yorker", "bouncer") else 0.3):
        head = f"{sp:.0f}kph, {head}" if rng.random() < 0.4 else f"{head} at {sp:.0f}kph"
    parts = [head]
    no = ("away" if T & {"out:bowled", "out:lbw", "m:pads", "m:notgiven"} else
          "in" if T & {"out:behind", "m:edge"} else None)
    moves = [m for m in MOVE_ORDER if "mv:" + m in T and (who, m) in MOVE_W
             and not (m == "bounce" and zone in ("yorker", "full"))]
    opts = REVERSE_W if v == "reverse" else MOVE_W[(who, moves[0])] if moves else ()
    opts = [p for p, d in opts if d != no]
    big = T & {"m:beaten", "m:edge", "out:bowled", "out:lbw", "out:behind", "m:pads"}
    if opts and rng.random() < (0.75 if big else 0.4):
        parts.append(rng.choice(opts))
    if "q:peach" in T and T & {"r:0", "r:out", "m:beaten"} and rng.random() < 0.3:
        parts.insert(0, rng.choice(QUAL_W))
    return ", ".join(parts)


def _one(options, rng):
    return options and (rng.choice(options) if rng is not None else options[0])


def describe(e: dict) -> str:
    """The delivery in a few words."""
    v = e.get("variation")
    if v in VARIATION_WORDS:
        return VARIATION_WORDS[v]
    return LENGTH_WORDS.get(e.get("length") or v, "the delivery")


def _fits(t: str, vals: dict) -> bool:
    return all(vals.get(p) is not None for p in re.findall(r"{(\w+)}", t))


def weight(need) -> int:
    return sum(WEIGHT.get(t, WEIGHT.get(t.split(":", 1)[0], 1)) for t in need)


def matching(slot: str, T: set, vals: dict) -> list:
    """(weight, usable lines) of every block of a slot that matches the ball."""
    out = []
    for need, never, chance, ls, _ in bank()[slot]:
        if need <= T and not never & T:
            ok = [t for t in ls if _fits(t, vals)]
            if ok:
                out.append((weight(need), ok))
    return out


def best(slots, T: set, vals: dict, rng=None, ns: str | None = None) -> tuple[int, list]:
    """(the highest weight of a matching block of these slots, the usable (slot, line, flags) at that weight); rng
    rolls the blocks' chances (without it, blocks with a chance never match); ns: only blocks with a tag of it."""
    B = bank()
    top, pool = -1, []
    for slot in slots:
        for need, never, chance, ls, flags in B[slot]:
            if not need <= T or never & T or (ns and not any(t.startswith(ns + ":") for t in need)):
                continue
            if chance < 1 and (rng is None or rng.random() >= chance):
                continue
            ok = [(slot, t, flags) for t in ls if _fits(t, vals)]
            sc = weight(need)
            if not ok or sc < top:
                continue
            if sc > top:
                top, pool = sc, []
            pool += ok
    return top, pool


def _lower(text: str) -> str:
    """The first word lowered unless it is a name (a placeholder) or a shout (OUT)."""
    if not text.startswith("{") and len(text) > 1 and text[1].islower():
        return text[0].lower() + text[1:]
    return text


QUIET = 0.12                               # share of plain singles and twos called without the delivery


def compose(e: dict, names: dict, keepers: frozenset = frozenset(), fmt: str | None = None,
            extra: tuple | None = None, full: bool = False) -> tuple:
    """(the ball's line, its tags), about the ball only, starting lower case to follow the feed's "Bumrah to Head,
    FOUR, "; full: (line, tags, values, flags, seed) for the notes. extra: (tags, values) of the match situation
    (annotate())."""
    kn = frozenset(names.get(k) for k in keepers)
    T, fielder = tags(e, fmt, kn)
    seed = _seed(e)
    rng = random.Random(seed)
    vals = values(e, names, fielder, rng, T)
    if extra:
        T |= extra[0]
        vals.update(extra[1])
    _, pool = best(("play", "line"), T, vals, random.Random(seed ^ 0x2545F491))     # rare lines roll their chance
    if not pool:
        return ("", T, vals, frozenset(), seed) if full else ("", T)
    slot, text, flags = rng.choice(pool)
    text = _lower(text)
    if slot == "play" and "-lead" not in flags:
        d = delivery(e, T, rng)
        quiet = T & {"r:1", "r:2"} and not any(t.startswith("m:") for t in T) and rng.random() < QUIET
        if d and not quiet:
            text = f"{d}, {text}"
    text = text.format(**vals)
    return (text, T, vals, flags, seed) if full else (text, T)


def _say(text: str, vals: dict) -> str:
    text = text.format(**vals)
    return text[:1].upper() + text[1:]


def _notes(slot: str, T: set, vals: dict, seed: int, budget: dict, legal_no: int, ns: str | None = None) -> list:
    """The side comments of one slot for a ball: a must (a block without a chance) always, else at most one aside
    that rolls its chance and keeps its distance (NOTE_GAP from the last aside, REPEAT_GAP from its own last)."""
    rng = random.Random(seed ^ (0x5F3759DF if slot == "after" else 0x1B873593))
    must, asides = [], []
    for i, (need, never, chance, ls, _) in enumerate(bank()[slot]):
        if not need <= T or never & T or (ns and not any(t.startswith(ns + ":") for t in need)):
            continue
        ok = [t for t in ls if _fits(t, vals)]
        if ok:
            (must if chance >= 1 else asides).append((weight(need), i, chance, ok))
    if must:
        top = max(m[0] for m in must)
        pool = [t for w, _, _, ok in must if w == top for t in ok]
        return [_say(rng.choice(pool), vals)]
    if not asides or legal_no - budget.get("last", -NOTE_GAP) < NOTE_GAP:
        return []
    for w, i, chance, ok in sorted(asides, key=lambda a: -a[0]):
        if legal_no - budget.get((slot, i), -REPEAT_GAP) < REPEAT_GAP or rng.random() >= chance:
            continue
        budget["last"] = budget[(slot, i)] = legal_no
        return [_say(rng.choice(ok), vals)]
    return []


def line(e: dict, names: dict, keeper_ids: frozenset = frozenset(), fmt: str | None = None,
         extra: tuple | None = None) -> str:
    """One commentary line for a logged ball. names: player id -> name; extra: its annotate() entry."""
    return compose(e, names, keeper_ids, fmt, extra)[0]


def feed(balls: list, names: dict, keeper_ids: frozenset = frozenset(), fmt: str | None = None, start: int = 0) -> list:
    """[(side comments before, the ball's line, side comments after)] of a match's balls from `start` on, each read
    in the light of every ball before it. The notes' budget runs over the whole match, so a ball's notes are the
    same however much of the match is asked for."""
    return Reader(names, keeper_ids, fmt).read(balls)[start:]


class Reader:
    """feed() kept between calls: the innings' situation and the notes' budget carry from ball to ball, so a running
    match reads only its new balls. read(balls) -> the feed of every ball so far (balls must only ever grow)."""

    def __init__(self, names: dict, keeper_ids: frozenset = frozenset(), fmt: str | None = None):
        self.names, self.keepers, self.fmt = names, keeper_ids, fmt
        self.inn, self.S, self.budget, self.legal_no, self.out = None, None, {}, 0, []

    def read(self, balls: list) -> list:
        for e in balls[len(self.out):]:
            if e.get("inn") != self.inn:
                self.inn, self.S = e.get("inn"), _innings()
            self.legal_no += bool(e.get("legal", True))
            ann = _situation(e, self.S, self.fmt or "t20")
            text, T, vals, flags, seed = compose(e, self.names, self.keepers, self.fmt, ann, full=True)
            before = _notes("before", T, vals, seed, self.budget, self.legal_no)
            after = ([] if "-after" in flags
                     else _notes("after", T, vals, seed, self.budget, self.legal_no, "ms" if T & END else None))
            self.out.append((before, text, after))
        return self.out


def lines(balls: list, names: dict, keeper_ids: frozenset = frozenset(), fmt: str | None = None, start: int = 0) -> list:
    """The ball lines alone (feed() without the side comments)."""
    return [t for _, t, _ in feed(balls, names, keeper_ids, fmt, start)]


# ── the match situation: what a ball means given the balls before it ────────────────────────────

RESCUE = {"t20": 50, "odi": 100, "test": 120}       # 4 down for this many or fewer: in trouble
FAST = {"t20": 200, "odi": 130, "test": 90}         # a milestone's strike rate: blistering at or above
SLOW = {"t20": 100, "odi": 65, "test": 35}          # ... a grind below
COLLAPSE_BALLS, DOT_RUN = 18, 12


def _innings() -> dict:
    return dict(runs=0, wkts=0, legal=0, stand=0, sballs=0, over=None, o_runs=0, o_wk=0, o_legal=0, o_all6=True,
                b_run=0, s_run=0, dots=0, wk_at=[], fourth=None, bw_last={}, bw_seq={}, last_wkt=None, field=None)


def annotate(balls: list, fmt: str | None = None) -> list:
    """(situation tags, values) per ball of a match in order: the chase, the over, streaks, partnerships, team
    milestones, hat-tricks, spells, the lower order, collapses. Each innings starts afresh, so one list may hold
    several matches."""
    out, inn_no, S = [], None, None
    f = fmt or "t20"
    for e in balls:
        if e.get("inn") != inn_no:
            inn_no, S = e.get("inn"), _innings()
        out.append(_situation(e, S, f))
    return out


def _situation(e: dict, S: dict, f: str) -> tuple:
    """(situation tags, values) of one ball, moving S (its innings so far, _innings()) on past it."""
    T, V = set(), {}
    legal, wkt = e.get("legal", True), bool(e.get("wkt"))
    runs, extras = e.get("runs") or 0, e.get("extras") or 0
    total = runs + extras
    b_runs, b_wkts, b_legal = S["runs"], S["wkts"], S["legal"]
    tgt, lim, bw = e.get("tgt"), e.get("lim"), e.get("bowler")
    # the over, and the bowler's spell
    if e.get("field"):
        if S["field"] is not None and e["field"] != S["field"]:
            T.add("field:new")
        S["field"] = e["field"]
    if e.get("over") != S["over"]:
        T.add("over:first")
        S.update(over=e.get("over"), o_runs=0, o_wk=0, o_legal=0, o_all6=True, b_run=0, s_run=0)
        last = S["bw_last"].get(bw)
        if last is None or last < (e.get("over") or 0) - 2:
            T.add("sit:newspell")
        S["bw_last"][bw] = e.get("over") or 0
    if b_legal == 0 and legal and not S["o_legal"]:
        T.add("sit:firstball")
    # the team after the ball
    a_runs = e["tr"] if e.get("tr") is not None else b_runs + total
    a_wkts = e["tw"] if e.get("tw") is not None else b_wkts + wkt
    a_legal = b_legal + bool(legal)
    S.update(runs=a_runs, wkts=a_wkts, legal=a_legal)
    V["total"] = f"{a_runs}/{a_wkts}"
    for k in range(100, 1001, 100):
        if b_runs < k <= a_runs:
            T.add("ms:teamhundred")
            V["mark"] = k
    # the end of the innings, and the chase
    if lim:
        V["left"] = max(0, lim - a_legal)
        if lim - b_legal <= 6:
            T.add("sit:lastover")
        if lim - b_legal == 1 and legal:
            T.add("sit:lastball")
    ends = a_wkts >= 10 or bool(lim and a_legal >= lim)
    if tgt is not None:
        T.add("sit:chase" if lim else "sit:fourth")
        need_b, need_a = tgt - b_runs, tgt - a_runs
        V.update(target=tgt, need=max(0, need_a), needb=need_b)
        if lim and lim - b_legal > 0:
            left_b = lim - b_legal
            V["leftb"] = left_b
            if a_legal < lim:
                V["rate"] = f"{6 * max(0, need_a) / (lim - a_legal):.1f}"
            r = need_b / left_b
            if left_b <= 30 and need_b > 0:
                T.add("sit:close" if 0.8 <= r <= 2.0 else "sit:easy" if r < 0.8 else "sit:steep")
            if left_b == 1 and legal:
                if need_b in (4, 5):
                    T.add("sit:need4")
                elif need_b == 6:
                    T.add("sit:need6")
        if need_a <= 0 < need_b:
            T.add("sit:win")
        elif ends and need_a == 1:
            T.add("sit:tie")
        elif ends and need_a > 1:
            T.add("sit:defended")
    elif lim or e.get("inn") == 1:
        T.add("sit:setting")
    # the lower order, early trouble
    if b_wkts >= 9:
        T.add("sit:lastpair")
    elif b_wkts >= 7:
        T.add("sit:tail")
    if S["fourth"] is not None and S["fourth"] <= RESCUE.get(f, 50) and b_wkts <= 7:
        T.add("sit:rescue")
    # the partnership
    sb = S["stand"]
    S["stand"] += total
    S["sballs"] += bool(legal)
    V.update(stand=S["stand"], standballs=S["sballs"])
    if sb < 50 <= S["stand"]:
        T.add("ms:stand50")
    if any(sb < k <= S["stand"] for k in range(100, 1001, 50)):
        T.add("ms:stand100")
    # the over and its streaks
    o_b = S["o_runs"]
    S["o_runs"] += runs + (0 if legal else extras)
    V["overruns"] = S["o_runs"]
    if o_b < 20 <= S["o_runs"]:
        T.add("over:big")
    if o_b < 30 <= S["o_runs"]:
        T.add("over:huge")
    if legal:
        S["o_legal"] += 1
        if not wkt and runs >= 4:
            S["b_run"] += 1
            S["s_run"] = S["s_run"] + 1 if runs == 6 else 0
            if S["b_run"] == 2:
                T.add("streak:b2")
            elif S["b_run"] >= 3:
                T.add("streak:b3")
            if S["s_run"] >= 3:
                T.add("streak:s3")
        else:
            S["b_run"] = S["s_run"] = 0
        S["o_all6"] = S["o_all6"] and runs == 6 and not wkt
        S["dots"] = S["dots"] + 1 if total == 0 and not wkt else 0
        if S["dots"] >= DOT_RUN:
            T.add("streak:dots")
    # wickets: the over, the innings, the bowler's run
    bowler_wkt = wkt and not (e.get("how") or "").startswith("run out")
    seq = S["bw_seq"].get(bw, 0)
    if legal and seq == 2:
        T.add("ms:hatball")
    if wkt:
        S["o_wk"] += 1
        if S["o_wk"] == 2:
            T.add("over:two")
        elif S["o_wk"] >= 3:
            T.add("over:three")
        S["wk_at"].append(a_legal)
        if len(S["wk_at"]) >= 3 and a_legal - S["wk_at"][-3] < COLLAPSE_BALLS:
            T.add("sit:collapse")
        if S["last_wkt"] is not None and a_legal - S["last_wkt"] <= 1:
            T.add("streak:wkts2")
        S["last_wkt"] = a_legal
        if a_wkts >= 10:
            T.add("sit:allout")
        if a_wkts == 4 and S["fourth"] is None:
            S["fourth"] = a_runs
        S["stand"] = S["sballs"] = 0
    if legal:
        S["bw_seq"][bw] = seq + 1 if bowler_wkt else 0
        if bowler_wkt and seq + 1 == 2:
            T.add("ms:twointwo")
        elif bowler_wkt and seq + 1 >= 3:
            T.add("ms:hattrick")
    if legal and e.get("ball") == 6 and S["o_legal"] == 6:       # the over's last ball
        if S["o_all6"]:
            T.add("over:sixsixes")
        if S["o_runs"] == 0:
            T.add("over:wmaiden" if S["o_wk"] else "over:maiden")
    # the batter's milestones in context
    sc, bb = e.get("sc"), e.get("bb")
    if sc is not None and not wkt:
        before = sc - runs
        if 90 <= before and sc < 100:
            T.add("ms:nineties")
        if bb and any(before < k <= sc for k in (50, 100, 150, 200, 250, 300)):
            sr = 100 * sc / bb
            if sr >= FAST.get(f, 200):
                T.add("ms:fast")
            elif sr < SLOW.get(f, 100):
                T.add("ms:slow")
        if before < 300 <= sc:
            T.add("ms:triple")
    if wkt and sc is not None and (45 <= sc <= 49 or 95 <= sc <= 99):
        T.add("ms:outnear")
    if bowler_wkt and e.get("bwk") == 4:
        T.add("ms:fourfor")
    return T, V
