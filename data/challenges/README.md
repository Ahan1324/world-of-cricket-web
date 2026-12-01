# Challenges

A challenge is a real match taken up at a chosen moment. The player captains one side (or either) from there
(engine/challenge.py runs it; webapp/challenges.py lists challenges, picks today's and keeps the player's history).
Each file here is one challenge and ships with the game. Downloaded challenges go in the user's own folder,
`saves/challenges/` (packaged app: `%LOCALAPPDATA%\CricketManager\saves\challenges\`). A file there with the same
`id` and a higher `version` replaces the one shipped.

## Making one

Design it around a moment: the full match where the whole match is the story (the Gabba 2021), the turn of the
match where one passage is (Headingley's last wicket, 30 off 30), and as one side unless the moment was even
(`playable`; the 2019 World Cup final is both).

1. From Cricsheet's ball-by-ball data: `python tools/challenge_from_cricsheet.py <match id> <innings>:<overs>
   data/challenges/<file>.json` writes the XIs in batting order, keepers (`--keeper team=id` where it guesses
   wrong), ground, week, toss and the innings so far, cut at the end of an over (`1:0`: the first ball). Tests:
   `--clock` (balls of the match gone, 540 a day) and `--new-day`. A match Cricsheet lacks (or one being played):
   write the state by hand.
2. Write the hand part (below): title, situation, intro, real result, goals, stars, lines, `playable`, `as_of`,
   `names` for anyone shown by initials (rerun step 1 after, so the cards use them).
3. `python tools/make_challenge.py data/challenges/<file>.json` fills in `players` (each player's ratings snapshot,
   profile and bowler tier), `pitch` (the ground's profile), `rules` and `made`. Rerun it after changing an XI or
   after the ratings change. It rewrites the file and keeps the hand part.

## The hand part

| Key | What |
|---|---|
| `id`, `version` | Unique id; raise `version` when an updated file should replace an older one. |
| `daily` | `YYYY-MM-DD`: the day it is the daily challenge. On a day with none, one is picked from all of them by the date. |
| `closes` | Optional, with `daily`: a fixed closing instant with its UTC offset, e.g. `2026-12-02T00:00:00+05:30` (the end of 1 December in IST). It opens on its `daily` date on the player's clock as usual, but closes at this one moment everywhere, not at each player's midnight; until then it stays playable (and is today's challenge on a day with no dated one). Use it for a match being played, to keep the challenge open until the real match ends. |
| `title`, `subtitle`, `hub_title` | Names on the launcher, the share card and the match centre. |
| `situation` | Where the match stands, shown before the first ball. |
| `intro`, `real`, `notes`, `sources` | The story so far, what really happened, what the data lacked, links. |
| `format_name` | `Test`, `ODI` or `T20` (`rules_key` to pick another rules set). |
| `teams`, `team_names` | The two sides (home first) and their shown names. |
| `country`, `ground`, `ground_name`, `week` | Where it is played (`ground`: a ground id from the start world), the week of the year for the weather. |
| `rain` | Multi-day only: set rain in place of the climate's from the start on, `{overs, from, until}`: about `overs` lost (0.8-1.2x, one or two spells, drawn per attempt) between balls `from` (default the start) and `until` of the match (540 a day, 180 a session; 2160 = the start of day 5, 2520 = its last session). |
| `sky` | `{cloud_max, humidity_max}` caps the weather from the start on (cloud 0.35 and humidity 60 give the new ball no help from the air). |
| `pitch_set` | Pitch values set by hand over the ground's (e.g. `new_ball_pace` 0.95: the new ball helps the quicks 5% less); `make_challenge.py` keeps them. |
| `names` | Player id -> shown name, where the game's name is not the usual one. |
| `tiers` | Player id -> bowler tier (`front`, `secondary`, `part`, `none`), for a bowler the record does not know. |
| `playable` | The sides the player may captain (default both). |
| `as_of` | `"start"` (the starting world's ratings) or a season, e.g. `2019` (see Ratings). |
| `bios` | Player id -> `bat_hand`, `bowl_style`, for a player built from the model whose bio is missing. |
| `sides.<team>` | `xi` in batting order, `keeper`, `goal`, `stars` by outcome (`win`, `tie`, `draw`, `loss`), `lines` by outcome. |
| `extra_players` | Players on the cards who are no longer in either XI (a concussion substitute's man). |
| `state` | `toss` (`[team, "bat"/"bowl"]` or null), `clock` (balls of a multi-day match gone: 540 a day), `follow_on`, `done` (cards of the innings finished) and `current` (the innings in progress: its `card`, `striker`, `non`, `ball_age` in balls since the new ball, `new_day` if play starts a day). |

Cards are the engine's: `team`, `runs`, `wkts`, `balls`, `extras`, `declared`, `batting` (`id`, `runs`, `balls`,
`fours`, `sixes`, `out`, `how`), `bowling` (`id`, `balls`, `runs`, `wkts`, `maidens`), `fow` (`runs`, `wkts`,
`balls`, `id`). In finished innings a figure the sources lack can be left out and shows blank; the innings in
progress needs every figure, so estimate what is missing and say so in `notes`.

## Ratings

`as_of: "start"` takes the ratings of the game's starting world, which suits a match being played now. A season
takes each player as he was then: his starting rating moved by the ratings model's change from that season to now
(`player_attributes` `ratings_by_year` against `ratings`), so the game's scale and the hand-set ratings hold. A player
the starting world does not have (he retired before it) is built from the model's season alone, put on the game's
scale by the median gap between the game's values and the model's; his shown profile has no career line.

## Sharing

`config.json` `share`: the game's name, tagline and `download_url`, printed on the share image.

## Daily challenges and testing

A challenge with a `daily` date can be played on that day only (before it, it is hidden: the launcher shows only the
next one's date; after it, it is listed as played or missed); one without a date can be played any day, and is today's on a day with no daily one.
To test them all, set environment variables before starting the game:

    set CRICKET_UNLOCK_CHALLENGES=1         (Windows cmd; PowerShell: $env:CRICKET_UNLOCK_CHALLENGES = "1")
    set CRICKET_TODAY=2026-12-03            (optional: the day the game takes as today)
    python webapp/app.py                    (or python desktop.py, or the packaged CricketManager.exe)

The launcher then shows a "Test mode" line and every challenge can be played.
