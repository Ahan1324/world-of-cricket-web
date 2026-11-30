# Team reviews

Hand-entered rating corrections and new players, one team at a time. Like the other files in `data/manual/`,
these are yours: nothing in the game rewrites them.

Make a team's pack (from `cricket_game/`):

```
python tools/team_template.py --list               # team ids: national, domestic clubs, franchises
python tools/team_template.py india                # data/manual/team_reviews/india_players.csv + india_prospects.csv
python tools/team_template.py mumbai "south africa"
```

An existing file is never overwritten unless you pass `--force`. `_blank_players.csv` and
`_blank_prospects.csv` are the empty sheets.

The game reads every `<team>_players.csv` and `<team>_prospects.csv` here (not the `_blank` ones) when a world is
made or a save loads (`engine/lifecycle/reviews.py`); a change to any file rebuilds the start world. What could not
be applied is listed in the world's `meta["review_problems"]` (prospects) and `meta["manual_rating_problems"]`
(numbers).

- **Players sheets**: each filled `your_*` cell is one rating row, applied once like `data/manual/ratings.csv`, in
  `prior` mode (your number joins what his rating already rests on; `confidence` is its weight). `your_bowl` moves
  Attack and Control together by its gap to `game_bowl`; `your_attack` / `your_control` set them on their own.
  `vs_pace`, `vs_spin` and `new_ball` take a current number only (their potential follows his batting). To change a
  number later, edit the cell: the new value is a new row and applies once.
- **Prospects sheets**: each named row becomes a real player, once. His id is `cricsheet_id`, else
  `ci:<cricinfo_id>`, else `rv:<nationality>-<name>`, so keep the name (or give an id) once he is in the game. His
  numbers are set outright (`set` mode: a record the data never had), with `confidence` as their worth in matches; his
  skills not in the sheet come from the debut prior for his age and role. `team` must be a national side or a
  domestic club (franchises sign players in the game). He joins the club of the stand-in he `replaces` (who
  retires), else the team if it is a club, else the emptiest club of his country, and his national side if `team` is
  one. Formats left out of `formats` count as given up at every level. `role` (pacer / spinner / allrounder) sets his
  bowler tier, `bat_position` where he has batted (10 innings' worth). A row for someone already in the game is
  refused: use the players sheet.

Wrong details of a player already in the game (birth year, batting hand, bowling style) go in `data/manual/players.csv`,
not here.

## The scale

Every number is the 1-99 rating the game shows: a player's percentile among every player rated in that format,
at every level (internationals, franchise leagues and domestic cricket together). 50 is the average of that
pool, 84 about one standard deviation above it, 98 about two. Because domestic players fill most of the pool,
a sound international is usually in the 70s and a world-class one in the 90s.

- **bat**: batting ability now.
- **bat_prime**: his potential, the level he is expected to reach at his peak (for a player past his peak, what
  he was at it).
- **bowl**: bowling ability now (the game's figure is the mean of Attack and Control). Leave it blank for a
  non-bowler.
- **bowl_prime**: bowling potential.

## `<team>_players.csv`: players already in the game

One row per player and format he plays for this team (national sides: T20, ODI, Test; domestic clubs: the
competitions the club plays, first-class = `test`, List A = `odi`).

Read-only columns, from the game:

| Column | What |
|---|---|
| `player_id` | The game's id. Keep it; it is how a row is matched to the player. |
| `age`, `bat_hand`, `bowl_type`, `bowl_style`, `keeper` | As the game has them. |
| `stand_in` | `yes`: a weak temporary player made up to fill the club. A real prospect can replace him (see `replaces` below). |
| `contract` | Central contract grade (national) or last season of his deal (club). |
| `role` | Where he bats in that format: opener / top / middle / lower / tail. |
| `bowl_tier` | How much he bowls: front / secondary / part / none. |
| `career` | His real record in the format before the game. |
| `game_*` | The game's current ratings. |

Your columns (leave a cell blank to keep the game's number):

| Column | What |
|---|---|
| `your_bat`, `your_bat_prime`, `your_bowl`, `your_bowl_prime` | The headline numbers you think are right. |
| `confidence` | `high`, `medium` or `low`: how sure you are. |
| `note` | Why, and anything the columns cannot hold (a wrong bowling style, a role change, "keeps wicket now"). |
| `your_<detail>` | Optional, on the same 1-99 scale, beside the game's figure: |

The detail ratings:

| Detail | What it means |
|---|---|
| `defense` | Survival: how hard he is to get out. |
| `tempo` | Scoring rate. |
| `power` | Boundary hitting. |
| `rotation` | Turning the strike over (few dots). |
| `vs_pace`, `vs_spin` | Batting against pace and against spin. |
| `new_ball` | Batting against the new ball. |
| `attack` | Bowling: taking wickets. |
| `control` | Bowling: keeping the runs down. |

You do not need every row. Delete the rows you have no view on, or leave them untouched.

## `<team>_prospects.csv`: players the game should have

One row per player who is not in the game yet (search the game first: a name in the game is a row in the
players sheet, not here). The first row has the team filled in to start you off.

| Column | What |
|---|---|
| `name` | As you want it shown. |
| `birth_year` | Year of birth. |
| `nationality` | The country he is eligible for. |
| `team` | Team id (from `--list`) he should start at. |
| `bat_hand` | `right` / `left`. |
| `bowl_type` | `pace`, `spin` or blank. |
| `bowl_style` | Cricinfo style, e.g. `Right-arm fast-medium`, `Legbreak googly`, `Slow left-arm orthodox`. |
| `keeper` | `yes` if he keeps wicket. |
| `role` | `batter`, `allrounder`, `pacer`, `spinner` or `keeper`. |
| `formats` | The formats he plays, e.g. `t20 odi` or `t20 odi test`. |
| `bat_position` | Where he bats: 1-2 opener, 3, 4-5, 6-7, 8+. |
| `replaces` | Optional: the `player_id` of a stand-in on that club he should take the place of. |
| `cricinfo_id`, `cricsheet_id` | Optional: ids, so his real record can be joined later. |
| `t20_bat` ... `test_bowl_prime` | The four headline numbers per format he plays. Leave other formats blank. |
| `confidence` | `high`, `medium` or `low`. |
| `evidence` | Short summary of what you based it on: age-group, domestic or league numbers, scouting reports. |
| `source` | Where it came from (links, articles). |
| `note` | Anything else. |

Example row (written out here, not in the sheet):

```
name,birth_year,nationality,team,bat_hand,bowl_type,bowl_style,keeper,role,formats,bat_position,...,t20_bat,t20_bat_prime,t20_bowl,t20_bowl_prime,...
A. Example,2007,India,dom-india-mumbai,left,,,,batter,t20 odi,1,...,48,80,,,...
```

## Pitching the numbers

- Compare with players you know in the same sheet: the `game_*` columns of the team's established players are the
  best ruler.
- A teenager's `bat` should be low (he would struggle against seniors now) and his `bat_prime` carries your view of
  his talent. Few players reach 85+ at their prime.
- A prime is a forecast. The game works it out again from his ability as he plays, so a prime far above what his
  results show will come down over time.
