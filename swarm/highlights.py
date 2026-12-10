"""
highlights.py - a short video of the key moments of a game.

  swarm highlights my_team rival_team --seed 1 [--swap] [--rules rules.json]
  swarm highlights --from results/tournament [--stage final]

A game is deterministic on the same machine: the same teams, seed and side
give the same game. The key moments (first robot of each team in its U, a
change of leader, each team reaching 5, the end) are found in the game's
record (or in a first, quick pass), then the game is played again and only
a few seconds around each moment are drawn. The clips go into one .mp4 with
a title, a caption per moment and the final score (ffmpeg is needed).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

BEFORE, AFTER = 6.0, 3.0          # s of game drawn before and after each moment
FPS = 20                          # frames per second of the video (a game step is 0.1 s: 2x speed)
HOLD_TITLE, HOLD_END = 2.5, 4.0   # s the title and the final score stay on screen
MAX_MOMENTS = 8
LEAD_HOLD = 2.0                   # s a new leader must keep the lead to count as a change


def find_events(history, names, target, duration):
    """Key moments of a game from its history [(t, in U team a, in U team b), ...]:
    a list of {"t", "kind", "text"}, in time order."""
    ev = []
    first, reached = [False, False], [False, False]
    for t, *c in history:
        for k in (0, 1):
            if c[k] > 0 and not first[k]:
                first[k] = True
                ev.append({"t": t, "kind": "first", "text": f"{names[k]}: first robot in its U"})
            if c[k] >= target and not reached[k]:
                reached[k] = True
                ev.append({"t": t, "kind": "target", "text": f"{names[k]} reaches {target} robots in its U"})
    leader, steps_hold = None, None
    for i, (t, a, b) in enumerate(history):
        lead = None if a == b else (0 if a > b else 1)
        if lead is None or lead == leader:
            continue
        # the new leader must hold the lead (not a robot going in and out at the mouth)
        end_t = t + LEAD_HOLD
        held = all((r[1] > r[2]) == (lead == 0) and r[1] != r[2] for r in history[i:] if r[0] <= end_t)
        if not held:
            continue
        if leader is not None:
            ev.append({"t": t, "kind": "lead", "text": f"{names[lead]} takes the lead, {a} to {b}"
                       if lead == 0 else f"{names[lead]} takes the lead, {b} to {a}"})
        leader = lead
    ev.append({"t": duration, "kind": "end", "text": "the end"})
    ev.sort(key=lambda e: e["t"])
    if len(ev) > MAX_MOMENTS:                  # keep the end, first arrivals and targets; then the latest leads
        keep = [e for e in ev if e["kind"] != "lead"]
        leads = [e for e in ev if e["kind"] == "lead"]
        ev = sorted(keep + leads[-max(0, MAX_MOMENTS - len(keep)):], key=lambda e: e["t"])
    return [dict(e, t=round(e["t"], 1)) for e in ev]


def windows(events, duration):
    """Time windows to draw, merged when they overlap: [(t0, t1, [events])]."""
    out = []
    for e in events:
        t0, t1 = max(0.0, e["t"] - BEFORE), min(duration, e["t"] + AFTER)
        if out and t0 <= out[-1][1] + 1.0:
            out[-1] = (out[-1][0], max(out[-1][1], t1), out[-1][2] + [e])
        else:
            out.append((t0, t1, [e]))
    return out


def caption(win_events, t):
    """The caption at time t inside a window: the next moment (or the last one passed)."""
    for e in win_events:
        if t <= e["t"] + AFTER:
            return e
    return win_events[-1]


def render(fa, fb, rules, seed, swap, path, events=None, quiet=False):
    """Play the game again and write the video. Returns the path written (.mp4, or a
    folder of frames without ffmpeg)."""
    import matplotlib
    matplotlib.use("Agg")
    from .compete import team_name
    from .match import Match, Team
    from .view import MatchView

    def new_match():
        a, b = Team(fa, team_name(fa)), Team(fb, team_name(fb))
        return Match(a, b, robots=rules["robots"], arena=rules["arena"], duration=rules["duration"],
                     seed=seed, swap=swap, target=rules["target"])
    names = [team_name(fa), team_name(fb)]
    if events is None:                                     # first pass: find the moments
        if not quiet:
            print("  first pass: finding the key moments ...", flush=True)
        m = new_match()
        m.run()
        events = find_events(m.history, names, rules["target"], rules["duration"])
        m.close()
    wins = windows(events, rules["duration"])
    frames = tempfile.mkdtemp(prefix="swarm_frames_")
    m = new_match()
    view = MatchView(m, figsize=(12.8, 7.2))
    fig = view.fig
    n = 0

    def save():
        nonlocal n
        fig.savefig(os.path.join(frames, f"{n:05d}.png"), dpi=100)
        n += 1

    # title
    hats = {k: m.teams[k].hat for k in (0, 1)}
    view.draw()
    title = fig.text(0.29, 0.5, f"{names[0]} ({hats[0]})  vs  {names[1]} ({hats[1]})\nseed {seed}",
                     ha="center", va="center", fontsize=26, fontweight="bold",
                     bbox=dict(facecolor="white", alpha=0.9, edgecolor="#b02a37", lw=2))
    for _ in range(int(HOLD_TITLE * FPS)):
        save()
    title.remove()
    cap = fig.text(0.29, 0.975, "", ha="center", va="top", fontsize=17, fontweight="bold",
                   bbox=dict(facecolor="#fff3cd", edgecolor="#b02a37", lw=1.5))
    t_start = time.time()
    wi = 0
    while m.t < m.duration - 1e-9:
        m.step()
        while wi < len(wins) and m.t > wins[wi][1] + 1e-9:
            wi += 1
        if wi < len(wins) and wins[wi][0] - 1e-9 <= m.t:
            e = caption(wins[wi][2], m.t)
            when = "now" if abs(e["t"] - m.t) < 0.05 else (f"in {e['t'] - m.t:.0f} s" if e["t"] > m.t else "")
            cap.set_text(f"{e['text']}   ({e['t']:.0f} s{', ' + when if when else ''})"
                         if e["kind"] != "end" else f"the end, {m.duration:.0f} s")
            view.draw()
            save()
    cap.set_text("final score")
    view.draw()
    for _ in range(int(HOLD_END * FPS)):
        save()
    import matplotlib.pyplot as plt
    plt.close(fig)
    result = m.summary()
    m.close()
    if not quiet:
        print(f"  {n} frames in {time.time() - t_start:.0f} s", flush=True)
    if shutil.which("ffmpeg") is None:
        print(f"  ffmpeg not found: the frames are in {frames} (install ffmpeg to get the .mp4)")
        return frames
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", os.path.join(frames, "%05d.png"),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", path]
    subprocess.run(cmd, check=True)
    shutil.rmtree(frames, ignore_errors=True)
    if not quiet:
        print(f"  final: {result['a_team']} {result['a_in_u']}, {result['b_team']} {result['b_in_u']}")
    return path


def video_name(g, stage=None):
    side = "swap" if g["swap"] else "home"
    pre = f"{stage}_" if stage else ""
    return f"{pre}{g['a_team']}_vs_{g['b_team']}_seed{g['seed']}_{side}.mp4"


def cmd_highlights(a):
    from .compete import load_rules, team_folder, team_name
    from . import _pb                                     # noqa: F401  (pybullet, quietly)
    if a.source:                                          # every game of a match or a tournament
        src = a.source
        if os.path.isfile(os.path.join(src, "games.jsonl")):
            games = [json.loads(line) for line in open(os.path.join(src, "games.jsonl")) if line.strip()]
            rules = json.load(open(os.path.join(src, "state.json")))["rules"]
            teams_root = a.teams
            if not teams_root:
                sys.exit("--from a tournament needs --teams, the folder with the team folders")
            folders = {team_name(f): f for f in (os.path.join(teams_root, d) for d in os.listdir(teams_root))}
        elif os.path.isfile(os.path.join(src, "match.json")):
            data = json.load(open(os.path.join(src, "match.json")))
            games, rules = data["games"], data["rules"]
            if not a.teams_a or not a.teams_b:
                sys.exit("--from a match needs the two team folders: swarm highlights A B --from FOLDER")
            folders = {team_name(f): f for f in (team_folder(a.teams_a), team_folder(a.teams_b))}
        else:
            sys.exit(f"{src} has no games.jsonl (tournament) or match.json (match)")
        if a.stage:
            games = [g for g in games if g.get("stage") == a.stage]
        out = a.out or os.path.join(src, "highlights")
        print(f"{len(games)} games -> {out}")
        for g in games:
            path = os.path.join(out, video_name(g, g.get("stage")))
            if os.path.exists(path) and not a.again:
                print(f"  {os.path.basename(path)}: already there")
                continue
            print(f"  {os.path.basename(path)}", flush=True)
            render(folders[g["a_team"]], folders[g["b_team"]], rules, g["seed"], g["swap"], path,
                   events=g.get("events"))
        return 0
    if not a.teams_a or not a.teams_b or a.seed is None:
        sys.exit("give two teams and --seed (or --from a match or tournament folder)")
    rules = load_rules(a.rules)
    for k in ("robots", "arena", "duration"):
        v = getattr(a, k)
        if v is not None:
            rules[k] = v
    fa, fb = team_folder(a.teams_a), team_folder(a.teams_b)
    g = {"a_team": team_name(fa), "b_team": team_name(fb), "seed": a.seed, "swap": a.swap}
    path = a.out or os.path.join("results", "highlights", video_name(g))
    print(f"{g['a_team']} vs {g['b_team']}, seed {a.seed}{', swapped' if a.swap else ''} -> {path}")
    render(fa, fb, rules, a.seed, a.swap, path)
    print(f"video: {path}")
    return 0


def add_parser(sub):
    p = sub.add_parser("highlights", help="a short video of the key moments of a game (needs ffmpeg)")
    p.add_argument("teams_a", nargs="?", help="a team folder")
    p.add_argument("teams_b", nargs="?", help="the rival team folder, or 'sparring'")
    p.add_argument("--seed", type=int, default=None, help="the seed of the game")
    p.add_argument("--swap", action="store_true", help="the game with the sides exchanged")
    p.add_argument("--rules", default=None, help="rules file (default: the example rules)")
    p.add_argument("--from", dest="source", default=None,
                   help="a match or tournament results folder: one video per game")
    p.add_argument("--teams", default=None, help="with --from a tournament: the folder of the team folders")
    p.add_argument("--stage", choices=("league", "final"), default=None, help="with --from a tournament")
    p.add_argument("--again", action="store_true", help="redo the videos already made")
    p.add_argument("--robots", type=int, default=None, help="for tests only: robots per team")
    p.add_argument("--arena", type=float, default=None, help="for tests only: arena side in m")
    p.add_argument("--duration", type=float, default=None, help="for tests only: seconds per game")
    p.add_argument("--out", default=None, help="the .mp4 (one game) or the output folder (--from)")
    p.set_defaults(func=cmd_highlights)
