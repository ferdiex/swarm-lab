"""
compete.py - matches between two teams, played as in the tournament.

  swarm match my_team rival_team [--rules rules.json] [--jobs 4]

A match is several games: every seed of the rules is played twice, once on
each side (the hats swap), so with 3 seeds a match is 6 games. The winner is
the team with more robots in its U, added over all the games. A tie goes to
the team that reached 5 robots sooner, adding its times over the games (a
game where it never reached 5 counts as the whole duration). If that also
ties, the match is a draw.

The conditions (robots, arena, duration, seeds) come from the rules file,
never from the teams' team.json.
"""
import csv
import json
import os
import sys
import time

from .cli import parse_seeds

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_RULES = os.path.join(HERE, "data", "rules.json")


def load_rules(path=None):
    """The rules file (see swarm/data/rules.json); keys starting with _ are comments."""
    with open(path or DEFAULT_RULES) as f:
        rules = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
    for key in ("robots", "arena", "duration", "target", "seeds"):
        if key not in rules:
            sys.exit(f"the rules file has no '{key}'")
    return rules


def team_folder(name):
    from .match import sparring_folder
    return sparring_folder() if name == "sparring" else os.path.abspath(name)


def team_name(folder):
    return os.path.basename(os.path.abspath(folder).rstrip("/\\"))


def play_game(args):
    """Worker: one game. Returns its summary (team a and b as given, whatever the side)."""
    fa, fb, rules, seed, swap = args
    from .match import Match, Team
    a, b = Team(fa, team_name(fa)), Team(fb, team_name(fb))
    m = Match(a, b, robots=rules["robots"], arena=rules["arena"], duration=rules["duration"],
              seed=seed, swap=swap, target=rules["target"])
    t0 = time.time()
    res = m.run()
    res["wall_s"] = round(time.time() - t0, 1)
    res["a_hat"], res["b_hat"] = a.hat, b.hat
    res["a_error_full"] = m.failed[0] or ""
    res["b_error_full"] = m.failed[1] or ""
    from .highlights import find_events
    res["events"] = find_events(m.history, [a.name, b.name], rules["target"], rules["duration"])
    m.close()
    return res


def games_of(fa, fb, rules, seeds):
    return [(fa, fb, rules, sd, swap) for sd in seeds for swap in (False, True)]


def run_games(jobs_list, jobs, report=None):
    """Play the games, in parallel if jobs > 1; report(result) after each one."""
    out = []
    if jobs > 1 and len(jobs_list) > 1:
        from concurrent.futures import ProcessPoolExecutor, as_completed
        with ProcessPoolExecutor(jobs) as ex:
            futs = [ex.submit(play_game, j) for j in jobs_list]
            for f in as_completed(futs):
                r = f.result()
                out.append(r)
                if report:
                    report(r)
    else:
        for j in jobs_list:
            r = play_game(j)
            out.append(r)
            if report:
                report(r)
    out.sort(key=lambda r: (r["seed"], r["swap"]))
    return out


def decide(games, rules):
    """Totals and winner of a match from its games."""
    dur, target = rules["duration"], rules["target"]
    tot = {}
    for tag in ("a", "b"):
        tot[tag] = {
            "team": games[0][f"{tag}_team"],
            "in_u": sum(g[f"{tag}_in_u"] for g in games),
            "time_to_target": round(sum(dur if g[f"{tag}_time_to_{target}"] is None
                                        else g[f"{tag}_time_to_{target}"] for g in games), 1),
            "games_won": sum(g[f"{tag}_in_u"] > g[f"{'b' if tag == 'a' else 'a'}_in_u"] for g in games),
            "errors": sorted({g[f"{tag}_error"] for g in games if g[f"{tag}_error"]}),
        }
    a, b = tot["a"], tot["b"]
    if a["in_u"] != b["in_u"]:
        winner, how = ("a" if a["in_u"] > b["in_u"] else "b"), "robots in its U"
    elif a["time_to_target"] != b["time_to_target"]:
        winner, how = ("a" if a["time_to_target"] < b["time_to_target"] else "b"), f"tie-break: sooner to {target}"
    else:
        winner, how = None, "draw"
    return {"a": a, "b": b, "winner": None if winner is None else tot[winner]["team"], "decided_by": how}


def game_line(r, target):
    def side(tag):
        t = r[f"{tag}_time_to_{target}"]
        when = f"{target} at {t:3.0f} s" if t is not None else f"{target} not reached"
        return f"{r[tag + '_team'] + ' (' + r[tag + '_hat'] + ')':21s} {r[tag + '_in_u']:2d} in its U, {when:14s}"
    return f"  seed {r['seed']:>5}  {side('a')} | {side('b')}"


def print_result(res, target):
    a, b = res["a"], res["b"]
    print(f"\n  {'team':12s} {'in its U':>9s} {'games won':>10s} {'time to ' + str(target):>12s}")
    for t in (a, b):
        print(f"  {t['team']:12s} {t['in_u']:9d} {t['games_won']:10d} {t['time_to_target']:11.0f}s")
    if res["winner"]:
        print(f"\n  winner: {res['winner']} ({res['decided_by']})")
    else:
        print("\n  draw")
    for t in (a, b):
        for e in t["errors"]:
            print(f"  {t['team']}: its robots stopped in some game: {e}")


def write_csv(path, rows):
    if not rows:
        return
    keys = list(rows[0].keys())
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# --- swarm match -------------------------------------------------------------------------
def cmd_match(a):
    rules = load_rules(a.rules)
    for k in ("robots", "arena", "duration"):
        v = getattr(a, k)
        if v is not None:
            rules[k] = v
    seeds = parse_seeds(a.seeds if a.seeds is not None else rules["seeds"])
    fa, fb = team_folder(a.team_a), team_folder(a.team_b)
    for f in (fa, fb):
        if not os.path.isfile(os.path.join(f, "agent.py")) or not os.path.isfile(os.path.join(f, "team.json")):
            sys.exit(f"{f} is not a team folder (it needs team.json and agent.py)")
    na, nb = team_name(fa), team_name(fb)
    if na == nb:
        sys.exit(f"both teams are called '{na}'; a team cannot play itself")
    out = a.out or os.path.join("results", f"match_{na}_vs_{nb}")
    os.makedirs(out, exist_ok=True)
    games = games_of(fa, fb, rules, seeds)
    print(f"{na} vs {nb}: {len(seeds)} seeds x 2 sides = {len(games)} games, {rules['robots']} robots each, "
          f"arena {rules['arena']} m, {rules['duration']:.0f} s, {a.jobs} at a time -> {out}")
    t0 = time.time()
    results = run_games(games, a.jobs, report=lambda r: print(game_line(r, rules["target"]) +
                                                               f"  [{time.time() - t0:.0f} s]", flush=True))
    res = decide(results, rules)
    print_result(res, rules["target"])
    write_csv(os.path.join(out, "games.csv"),
              [{k: v for k, v in r.items() if not k.endswith("_error_full") and k != "events"} for r in results])
    with open(os.path.join(out, "match.json"), "w") as f:
        json.dump({"rules": rules, "seeds": seeds, "result": res, "games": results}, f, indent=2)
    print(f"\ntables: {os.path.join(out, 'games.csv')}, {os.path.join(out, 'match.json')}  "
          f"({time.time() - t0:.0f} s)")
    return 0


def add_parser(sub):
    p = sub.add_parser("match", help="a match as in the tournament: every seed on both sides")
    p.add_argument("team_a", help="a team folder")
    p.add_argument("team_b", help="another team folder, or 'sparring'")
    p.add_argument("--rules", default=None, help="rules file (default: the example in swarm/data/rules.json)")
    p.add_argument("--seeds", default=None, help="seeds, e.g. 1-3 (default: those of the rules)")
    p.add_argument("--jobs", type=int, default=1, help="games at a time (default 1)")
    p.add_argument("--robots", type=int, default=None, help="robots per team (default: the rules)")
    p.add_argument("--arena", type=float, default=None, help="arena side in m (default: the rules)")
    p.add_argument("--duration", type=float, default=None, help="seconds per game (default: the rules)")
    p.add_argument("--out", default=None, help="output folder (default results/match_A_vs_B)")
    p.set_defaults(func=cmd_match)


# --- checking the delivered folders ------------------------------------------------------
REQUIRED = ("team.json", "agent.py", "fitness.py")
SAFE_MODULES = {"math", "random", "numpy", "collections", "itertools", "functools", "statistics",
                "heapq", "copy", "dataclasses", "typing", "enum", "swarm.helpers"}
SUSPICIOUS_NAMES = {"open", "eval", "exec", "compile", "__import__", "globals", "vars", "getattr",
                    "setattr", "breakpoint", "input"}


def review_agent(path):
    """Things in agent.py the facilitator should look at by hand: imports beyond the
    usual ones and names that can reach outside the agent's percepts."""
    import ast
    notes = []
    tree = ast.parse(open(path).read(), filename=path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods = [n.name for n in node.names]
        elif isinstance(node, ast.ImportFrom):
            mods = [node.module or ""]
        else:
            mods = []
        for m in mods:
            if m not in SAFE_MODULES and m.split(".")[0] not in SAFE_MODULES - {"swarm.helpers"}:
                notes.append(f"line {node.lineno}: imports {m}")
        if isinstance(node, ast.Name) and node.id in SUSPICIOUS_NAMES:
            notes.append(f"line {node.lineno}: uses {node.id}()")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr != "__name__":
            notes.append(f"line {node.lineno}: uses .{node.attr}")
    return sorted(set(notes), key=lambda s: int(s.split()[1].rstrip(":")))


def review_folder(folder):
    """(ok, notes): ok is False when the folder cannot play."""
    from . import params as P
    from .cli import team_name_ok
    from .match import Team
    notes, ok = [], True
    name = team_name(folder)
    if not team_name_ok(folder):
        notes.append(f"FAIL: '{name}' is not a valid team name (up to 10 letters, digits or _)")
        ok = False
    for f in REQUIRED:
        if not os.path.isfile(os.path.join(folder, f)):
            notes.append(f"{'FAIL' if f != 'fitness.py' else 'warn'}: no {f}")
            ok = ok and f == "fitness.py"
    extra = sorted(set(os.listdir(folder)) - set(REQUIRED) - {"__pycache__", "results", ".DS_Store"})
    if extra:
        notes.append(f"warn: other files (ignored): {', '.join(extra)}")
    if not ok:
        return ok, notes
    try:
        _, problems = P.load_team(os.path.join(folder, "team.json"))
        notes += [f"warn: team.json: {p}" for p in problems]
        Team(folder, name)
    except Exception as e:                                       # a student's folder
        notes.append(f"FAIL: does not load: {type(e).__name__}: {e}")
        return False, notes
    notes += [f"review: agent.py {n}" for n in review_agent(os.path.join(folder, "agent.py"))]
    return True, notes


def find_teams(root):
    if not os.path.isdir(root):
        sys.exit(f"no folder '{root}' here ({os.getcwd()}): give the folder that holds the team folders")
    return sorted(os.path.join(root, d) for d in os.listdir(root)
                  if os.path.isdir(os.path.join(root, d)) and not d.startswith((".", "_"))
                  and d not in ("results", "__pycache__"))


# --- the table ---------------------------------------------------------------------------
def table(names, matches, rules):
    """One row per team, best first: points, then robots in its U, then time to target."""
    pts = rules.get("points", {"win": 3, "draw": 1, "loss": 0})
    rows = {n: {"team": n, "played": 0, "won": 0, "drawn": 0, "lost": 0, "points": 0,
                "in_u": 0, "in_u_against": 0, "time_to_target": 0.0} for n in names}
    for m in matches:
        r = m["result"]
        for me, other in (("a", "b"), ("b", "a")):
            row = rows[r[me]["team"]]
            row["played"] += 1
            row["in_u"] += r[me]["in_u"]
            row["in_u_against"] += r[other]["in_u"]
            row["time_to_target"] = round(row["time_to_target"] + r[me]["time_to_target"], 1)
            if r["winner"] is None:
                row["drawn"] += 1
                row["points"] += pts["draw"]
            elif r["winner"] == r[me]["team"]:
                row["won"] += 1
                row["points"] += pts["win"]
            else:
                row["lost"] += 1
                row["points"] += pts["loss"]
    return sorted(rows.values(), key=lambda t: (-t["points"], -t["in_u"], t["time_to_target"], t["team"]))


def ties(rows):
    """Groups of teams equal in points, robots in their U and time: decided by lot."""
    groups = {}
    for r in rows:
        groups.setdefault((r["points"], r["in_u"], r["time_to_target"]), []).append(r["team"])
    return [g for g in groups.values() if len(g) > 1]


def print_table(rows, title, target):
    print(f"\n{title}")
    print(f"  {'':3s}{'team':12s}{'played':>7s}{'won':>5s}{'drawn':>6s}{'lost':>5s}{'points':>7s}"
          f"{'in its U':>10s}{'against':>9s}{'time to ' + str(target):>12s}")
    for i, t in enumerate(rows, 1):
        print(f"  {i:<3d}{t['team']:12s}{t['played']:7d}{t['won']:5d}{t['drawn']:6d}{t['lost']:5d}"
              f"{t['points']:7d}{t['in_u']:10d}{t['in_u_against']:9d}{t['time_to_target']:11.0f}s")
    for g in ties(rows):
        print(f"  tie between {', '.join(g)}: same points, robots and time; their order is decided by lot")


# --- swarm tournament --------------------------------------------------------------------
def _key(stage, g):
    return f"{stage}|{g['a_team']}|{g['b_team']}|{g['seed']}|{int(g['swap'])}"


def _job_key(stage, job):
    fa, fb, _, seed, swap = job
    return f"{stage}|{team_name(fa)}|{team_name(fb)}|{seed}|{int(swap)}"


def play_stage(stage, folders, seeds, rules, jobs, games_path, done):
    """Every pair of teams, every seed on both sides; games already in `done` are skipped.
    Returns the matches of the stage. Ctrl+C stops (the games played are kept)."""
    import itertools
    import signal
    from multiprocessing import Pool
    pairs = list(itertools.combinations(folders, 2))
    todo = [j for fa, fb in pairs for j in games_of(fa, fb, rules, seeds) if _job_key(stage, j) not in done]
    total = len(pairs) * 2 * len(seeds)
    print(f"\n{stage}: {len(folders)} teams, {len(pairs)} matches, {total} games"
          + (f" ({total - len(todo)} already played)" if len(todo) < total else ""), flush=True)
    if todo:
        t0 = time.time()
        pool = Pool(jobs, initializer=signal.signal, initargs=(signal.SIGINT, signal.SIG_IGN))
        try:
            for n, r in enumerate(pool.imap_unordered(play_game, todo), 1):
                r["stage"] = stage
                done[_key(stage, r)] = r
                with open(games_path, "a") as f:
                    f.write(json.dumps(r) + "\n")
                left = (time.time() - t0) / n * (len(todo) - n)
                print(game_line(r, rules["target"]) + f"  [{n}/{len(todo)}, about {left / 60:.0f} min left]",
                      flush=True)
            pool.close()
        except KeyboardInterrupt:
            pool.terminate()
            pool.join()
            print("\npaused: run the same command to resume (the games played are kept)")
            raise SystemExit(0)
        pool.join()
    matches = []
    for fa, fb in pairs:
        gs = [done[_job_key(stage, j)] for j in games_of(fa, fb, rules, seeds)]
        matches.append({"stage": stage, "a": team_name(fa), "b": team_name(fb), "result": decide(gs, rules)})
    return matches


def cmd_tournament(a):
    rules = load_rules(a.rules)
    for k in ("robots", "arena", "duration"):
        v = getattr(a, k)
        if v is not None:
            rules[k] = v
    out = a.out or os.path.join("results", "tournament")
    os.makedirs(out, exist_ok=True)
    state_path, games_path = os.path.join(out, "state.json"), os.path.join(out, "games.jsonl")
    if a.fresh:
        for p in (state_path, games_path):
            if os.path.exists(p):
                os.remove(p)

    from . import _pb                                            # noqa: F401  (pybullet, quietly)
    # the teams
    print(f"teams in {a.teams}:")
    folders = []
    review = []
    for f in find_teams(a.teams):
        ok, notes = review_folder(f)
        print(f"  {'ok  ' if ok else 'OUT '} {team_name(f)}")
        for n in notes:
            print(f"         {n}")
        review.append({"team": team_name(f), "plays": ok, "notes": notes})
        if ok:
            folders.append(f)
    with open(os.path.join(out, "review.json"), "w") as fh:
        json.dump(review, fh, indent=2)
    if len(folders) < 2:
        sys.exit("fewer than 2 teams can play")
    names = [team_name(f) for f in folders]

    # the same teams and rules as before, or a fresh start
    if os.path.exists(state_path):
        st = json.load(open(state_path))
        if st["teams"] != names or st["rules"] != rules:
            sys.exit(f"{out} holds a tournament with other teams or rules: use --fresh to start again "
                     f"(or --out for another folder)")
    else:
        st = {"teams": names, "rules": rules}
        with open(state_path, "w") as fh:
            json.dump(st, fh, indent=2)
    done = {}
    if os.path.exists(games_path):
        for line in open(games_path):
            if line.strip():
                g = json.loads(line)
                done[_key(g["stage"], g)] = g

    # league: everybody against everybody
    league = play_stage("league", folders, parse_seeds(rules["seeds"]), rules, a.jobs, games_path, done)
    rows = table(names, league, rules)
    print_table(rows, "league table", rules["target"])
    result = {"rules": rules, "league": {"matches": league, "table": rows}}

    # final: the first teams of the league, everybody against everybody with new seeds
    nf = min(rules.get("finalists", 3), len(folders))
    if a.stage == "league" or nf < 2 or "final_seeds" not in rules:
        print("\n(no final)" if a.stage != "league" else "\n(final not played: --stage league)")
        final_rows = None
    else:
        chosen = [r["team"] for r in rows[:nf]]
        cut = [g for g in ties(rows) if any(t in chosen for t in g) and any(t not in chosen for t in g)]
        if a.finalists:
            chosen = [n.strip() for n in a.finalists.split(",")]
            unknown = [n for n in chosen if n not in names]
            if unknown:
                sys.exit(f"--finalists: unknown team(s) {', '.join(unknown)}")
        elif cut:
            print(f"\nthe tie between {', '.join(cut[0])} decides who plays the final: draw lots and "
                  f"run the same command with --finalists A,B,C (the league games are kept)")
            return 0
        finalists = [f for n in chosen for f in folders if team_name(f) == n]
        final = play_stage("final", finalists, parse_seeds(rules["final_seeds"]), rules, a.jobs, games_path, done)
        final_rows = table([team_name(f) for f in finalists], final, rules)
        print_table(final_rows, "final table", rules["target"])
        bonus = rules.get("bonus", [5, 3, 1])
        print("\npodium")
        for i, r in enumerate(final_rows):
            r["bonus"] = bonus[i] if i < len(bonus) else 0
            print(f"  {i + 1}. {r['team']:12s} +{r['bonus']}")
        result["final"] = {"matches": final, "table": final_rows}

    with open(os.path.join(out, "tournament.json"), "w") as fh:
        json.dump(result, fh, indent=2)
    write_csv(os.path.join(out, "league_table.csv"), rows)
    if final_rows:
        write_csv(os.path.join(out, "final_table.csv"), final_rows)
    games = [g for g in done.values()]
    games.sort(key=lambda g: (g["stage"] != "league", g["a_team"], g["b_team"], g["seed"], g["swap"]))
    write_csv(os.path.join(out, "games.csv"), [{k: v for k, v in g.items()
                                               if not k.endswith("_error_full") and k != "events"}
                                               for g in games])
    print(f"\nresults in {out}: tournament.json, league_table.csv"
          + (", final_table.csv" if final_rows else "") + ", games.csv, review.json")
    return 0


def add_tournament_parser(sub):
    p = sub.add_parser("tournament", help="the tournament: league of all teams, then a final of the first ones")
    p.add_argument("teams", help="a folder with one folder per team")
    p.add_argument("--rules", default=None, help="rules file (the facilitator's copy has the hidden seeds)")
    p.add_argument("--jobs", type=int, default=1, help="games at a time (default 1)")
    p.add_argument("--stage", choices=("league", "all"), default="all",
                   help="league: only the league; all: league and final (default)")
    p.add_argument("--fresh", action="store_true", help="forget the games already played and start again")
    p.add_argument("--finalists", default=None, help="A,B,C: the finalists, only after a tie drawn by lot")
    p.add_argument("--robots", type=int, default=None, help="for tests only: robots per team")
    p.add_argument("--arena", type=float, default=None, help="for tests only: arena side in m")
    p.add_argument("--duration", type=float, default=None, help="for tests only: seconds per game")
    p.add_argument("--out", default=None, help="output folder (default results/tournament)")
    p.set_defaults(func=cmd_tournament)
