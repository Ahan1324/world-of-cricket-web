# The World of Cricket: daily challenges on the web

This folder is the hosted web version of the game's daily challenges. It is made by `python tools/build_web.py` in
the game's folder, and Render runs it from a GitHub repository. Players open the site, play today's challenge in
their browser, and keep their history and streak in that browser. The full game stays a download on itch.io, and
the site links to it.

## How it runs

- The server is the game's own Flask app in web mode (`CRICKET_WEB=1`, `webapp/wsgi.py`). It answers only the
  challenge screens; it loads no world and keeps no saves.
- Each match in progress lives in the server's memory. The server therefore runs as one process with many threads
  (`render.yaml`), and a redeploy or restart ends any match being played at that moment.
- The daily challenge follows the player's own date, which the page sends. The server only accepts a date that is
  today somewhere on Earth, so changing a computer's clock does not open a challenge early.
- A player holds at most two matches at once. A match nobody has looked at for 40 minutes is closed (10 minutes once
  it is finished), and the server takes at most 300 matches at once (`CRICKET_WEB_MAX_MATCHES` changes that).
- Bug reports from the site go to the server's log as a line starting with `BUG REPORT`.
- A challenge for a future day is hidden until its day: the site shows only the date the next one opens.
- **Global stats and leaderboards.** Every match the server finishes is recorded (`webapp/challenge_board.py`), so
  the numbers come from matches really played. Each browser gets a random player id and can choose a name. A
  challenge's leaderboard ranks each player's best stars, then the fewest attempts to reach them, then who got there
  first, counting only attempts on the challenge's own day; the global leaderboard adds up best stars over all daily
  challenges. The records live in a SQLite file on a small persistent disk (`render.yaml`: 1 GB at `/var/data`,
  `CRICKET_BOARD_DB`), which keeps them through redeploys. Players are anonymous, so someone who clears their browser
  starts as a new player.

## Putting it online the first time

1. **Build the folder.** In `cricket_game`, run `python tools/build_web.py`. It writes `dist/web`.
2. **Make a GitHub repository.** Sign in at github.com and create a new repository (for example
   `world-of-cricket-web`). It can be private. Do not add a README, since the folder already has one.
3. **Push the folder.** In a terminal:

   ```
   cd dist/web
   git init
   git add .
   git commit -m "Web challenges"
   git branch -M main
   git remote add origin https://github.com/<your name>/world-of-cricket-web.git
   git push -u origin main
   ```

   GitHub Desktop works too: choose "Add an existing repository", pick `dist/web`, then publish it.
4. **Create the service on Render.** Sign in at render.com with GitHub. Choose **New > Blueprint**, pick the
   repository, and Render reads `render.yaml`: one web service on the **Starter** plan ($7 a month, always on, so
   there is no wake-up wait) with a 1 GB disk for the leaderboards (about $0.25 a month). Approve it, and the first
   deploy takes a few minutes.
5. **Open the site.** Render shows the address, for example `https://world-of-cricket.onrender.com`. Share cards
   made on the site link to this address, so a friend who sees one can play straight away.
6. **Optional: your own domain.** In the service's Settings, add a custom domain and follow Render's DNS steps.

If the build complains about the Python version, change `PYTHON_VERSION` in `render.yaml` (and `.python-version`)
to a 3.14 release that Render lists, then push again.

## Adding a challenge or changing the game

1. Make or change the challenge in the game's `data/challenges` folder as before (its README explains the format).
2. Run `python tools/build_web.py` again. It replaces everything in `dist/web` except the `.git` folder.
3. Commit and push:

   ```
   cd dist/web
   git add -A
   git commit -m "New challenge"
   git push
   ```

Render redeploys by itself in a few minutes. Since a deploy ends the matches in progress, push at a quiet time
when you can (for example in the early hours for most of your players).

## Looking after it

- **Logs and bug reports:** open the service on Render and choose **Logs**. Search for `BUG REPORT` to find
  reports; each carries the match's seed and the player's calls, so the match can be played again exactly.
- **Memory:** the Starter plan has 512 MB. If the Metrics page shows memory near that limit, move to the next plan
  up in the service's Settings.
- **Testing on the live site:** don't. Setting `CRICKET_UNLOCK_CHALLENGES=1` on Render would open every challenge
  to everyone. Test on your own computer instead (below).

## Running the web version on your own computer

From the game's folder (`cricket_game`):

```
set CRICKET_WEB=1
python webapp/app.py
```

Then open http://127.0.0.1:8070. In PowerShell, use `$env:CRICKET_WEB = "1"` instead of `set`. Add
`CRICKET_UNLOCK_CHALLENGES=1` the same way to open every challenge.
