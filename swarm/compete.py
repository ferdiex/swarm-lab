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
              [{k: v for k, v in r.items() if not k.endswith("_error_full")} for r in results])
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
