"""swarm optimize - train the parameters of team.json with a search algorithm.

How it works (the same for every algorithm):
  - start point: the values in your team.json;
  - every step uses NEW training seeds, drawn at random from 1000-9999, so training cannot
    memorize a few scenes; the teams being compared play the same seeds (a fair comparison);
  - every few minutes the current team is measured on the seeds of team.json (validation,
    1-10 by default); the BEST team is the one with the best validation score;
  - at the end the start point and the best team play the same unseen seeds (2001-2020 by
    default): the report says whether the difference is real or could be luck.
Your fitness.py decides what "better" means. Your team.json is never changed: the best
parameters are written to results/<team>/optimize/best_team.json, to copy if you agree.
The state is saved after every step: run the same command again to resume.

Algorithms:
  hill    hill climbing: change a few parameters a little; keep the change if not worse
  sa      simulated annealing: like hill, but sometimes keeps a worse change, less and less
          often as time runs out (it can leave a local maximum)
  ga      genetic algorithm: a small population; the best survive, the rest are children of
          good parents (crossover) with small changes (mutation)
  random  random search: brand-new random parameters every step; keep the best (a baseline:
          a good algorithm should not lose to it)
"""
import csv
import importlib.util
import json
import math
import os
import random
import re
import shutil
import sys
import time
import signal
from multiprocessing import Pool

from . import params as P

HERE = os.path.dirname(os.path.abspath(__file__))
SWITCHES = ["signals.light_on_food", "signals.sound_on_food", "signals.follow_light", "signals.follow_sound",
            "signals.relays", "signals.join_relays", "signals.make_room"]
NUMERIC = [k for k, e in P.P.items() if k.split(".")[0] in ("signals", "behavior") and e["range"]]
ALGOS = ("hill", "sa", "ga", "random")
POOL = (1000, 9999)


# --- the parameters being trained ---------------------------------------------------------
def trainable(fixed):
    return [k for k in NUMERIC if k not in fixed], [k for k in SWITCHES if k not in fixed]


def fix(g):
    if g.get("behavior.wander_max", 0) < g.get("behavior.wander_min", 0):
        g["behavior.wander_max"] = g["behavior.wander_min"]
    return g


def mutate(g, rnd, num, sw, sigma, p_num=0.25, p_switch=0.05):
    c = dict(g)
    for _ in range(1000):
        changed = False
        for k in num:
            if rnd.random() < p_num:
                lo, hi = P.P[k]["range"]
                v = min(hi, max(lo, c[k] + rnd.gauss(0, sigma * (hi - lo))))
                c[k] = int(round(v)) if isinstance(P.P[k]["default"], int) else round(v, 4)
                changed = True
        for k in sw:
            if rnd.random() < p_switch:
                c[k] = not c[k]
                changed = True
        if changed:
            break
    return fix(c)


def random_genome(g, rnd, num, sw):
    c = dict(g)
    for k in num:
        lo, hi = P.P[k]["range"]
        c[k] = round(rnd.uniform(lo, hi), 4)
    for k in sw:
        c[k] = rnd.random() < 0.5
    return fix(c)


def crossover(a, b, rnd):
    return fix({k: (a[k] if rnd.random() < 0.5 else b[k]) for k in a})


# --- team folders -----------------------------------------------------------------------
def team_text(original, g):
    """The team.json text with the values of g, keeping every comment of the original."""
    text = original
    for key, v in g.items():
        name = key.split(".", 1)[1]
        val = json.dumps(v)
        pat = re.compile(r'("' + re.escape(name) + r'"\s*:\s*)([^,\n}/]+?)(\s*(,|\n|}|//))')
        text, n = pat.subn(lambda m: m.group(1) + val + m.group(3), text, count=1)
        if n == 0:                                     # not in the file: add it to its section
            sec = key.split(".")[0]
            text = re.sub(r'("' + sec + r'"\s*:\s*\{)', r'\1\n    "' + name + '": ' + val + ',', text, count=1)
    return text


def write_team(folder, src, g, original):
    os.makedirs(folder, exist_ok=True)
    for name in ("agent.py", "fitness.py"):
        s = os.path.join(src, name)
        if os.path.exists(s):
            shutil.copy(s, os.path.join(folder, name))
    with open(os.path.join(folder, "team.json"), "w") as f:
        f.write(team_text(original, g))


def load_fitness(folder):
    path = os.path.join(folder, "fitness.py")
    spec = importlib.util.spec_from_file_location(f"fitness_{id(path)}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "fitness"):
        raise ValueError(f"{path} has no function fitness(run, robots)")
    return mod.fitness


def run_info(summary, log):
    run = {k: summary.get(f"a_{k}") for k in ("in_u", "in_rival_u", "stopped_outside", "first_s",
                                              "signal_outside_s")}
    run["time_to_5"] = summary.get("a_time_to_5")
    run["robots"], run["duration"] = summary["robots"], summary["duration"]
    robots = [{k: r[k] for k in ("arrived_s", "in_u", "in_rival_u", "stopped_outside", "signal_outside_s")}
              for r in log if r["team"] == 0]
    return run, robots


def mean(x):
    return sum(x) / len(x)


def sd(x):
    m = mean(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / max(1, len(x) - 1))


class Runner:
    """Plays parameter sets on seeds, in parallel, and scores them with fitness.py."""

    def __init__(self, src, original, settings, jobs, work, fit):
        from .cli import one_run
        self.one_run, self.src, self.original = one_run, src, original
        self.s, self.work, self.fit = settings, work, fit
        self.pool = Pool(jobs, initializer=signal.signal, initargs=(signal.SIGINT, signal.SIG_IGN))
        self.runs = 0

    def play(self, genomes, seeds):
        folders = []
        for i, g in enumerate(genomes):
            f = os.path.join(self.work, f"team{i}")
            write_team(f, self.src, g, self.original)
            got, problems = P.load_team(os.path.join(f, "team.json"))
            wrong = [k for k in g if got.get(k) != g[k]]
            if problems or wrong:                   # never train on values that were not written
                raise RuntimeError(f"could not write team.json for training: {problems or wrong}")
            folders.append(f)
        jobs = [(f, self.s["rival"], self.s, sd_, False) for f in folders for sd_ in seeds]
        res = self.pool.map_async(self.one_run, jobs).get(10 ** 7)   # Ctrl+C reaches the main process
        self.runs += len(jobs)
        out = []
        for i in range(len(genomes)):
            rows = res[i * len(seeds):(i + 1) * len(seeds)]
            out.append([(r, float(self.fit(*run_info(r, log)))) for r, log in rows])
        return out

    def score(self, genomes, seeds):
        return [mean([f for _, f in rows]) for rows in self.play(genomes, seeds)]

    def close(self, stop=False):
        if stop:
            self.pool.terminate()                  # paused: do not wait for runs half done
        else:
            self.pool.close()
        self.pool.join()


# --- the command ------------------------------------------------------------------------
def cmd_optimize(a):
    from .cli import settings as team_settings, parse_seeds
    folder = os.path.abspath(a.folder)
    name = os.path.basename(folder.rstrip("/"))
    s = team_settings(a)
    prm, problems = P.load_team(os.path.join(folder, "team.json"))
    original = open(os.path.join(folder, "team.json")).read()
    if not os.path.exists(os.path.join(folder, "fitness.py")):
        shutil.copy(os.path.join(HERE, "template", "fitness.py"), os.path.join(folder, "fitness.py"))
        print(f"{name}/fitness.py did not exist: copied the template one (robots in the U + a bonus "
              "for reaching 5 early). Open it, it explains what you can change.")
    try:
        fit = load_fitness(folder)
    except Exception as e:                                             # a student's file
        sys.exit(f"fitness.py does not load: {e}")

    fixed = set(x.strip() for x in (a.fixed or "").split(",") if x.strip())
    fixed |= set(prm.get("optimize.fixed") or [])
    bad = [k for k in fixed if k not in NUMERIC + SWITCHES]
    if bad:
        sys.exit(f"--fixed: unknown or not trainable: {', '.join(bad)} (use names like behavior.speed)")
    num, sw = trainable(fixed)
    start = {k: prm[k] for k in NUMERIC + SWITCHES}

    out = os.path.abspath(a.out or os.path.join("results", name, "optimize"))
    if a.fresh and os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out, exist_ok=True)
    state_path, hist_path = os.path.join(out, "state.json"), os.path.join(out, "history.csv")
    val = parse_seeds(str(s["seeds"]))
    final = parse_seeds(a.final_seeds)
    rnd = random.Random(a.search_seed)

    st = None
    if os.path.exists(state_path):
        st = json.load(open(state_path))
        why = (f"a run of '{st['algo']}', not '{a.algo}'" if st["algo"] != a.algo else
               "a run that started from other values of team.json" if st["start"] != start else "")
        if why:
            sys.exit(f"{out} holds {why}. Use --fresh to start again (it deletes that run) "
                     "or --out for another folder.")
        r = st["rng"]
        rnd.setstate((r[0], tuple(r[1]), r[2]))
    cores = os.cpu_count() or 1
    if a.jobs == 1 and cores > 1:
        print(f"note: this computer has {cores} cores (logical) and you are using one. Add --jobs N, "
              f"N = its physical cores (often {max(2, cores // 2)}), to go about N times faster.")
    print(f"swarm optimize {name}: {a.algo}, {a.hours} h, {a.jobs} at a time, "
          f"{len(num)} numbers and {len(sw)} switches to train" + (f" (fixed: {', '.join(sorted(fixed))})" if fixed else ""))
    print(f"  {s['robots']} robots, arena {s['arena']} m, {s['duration']} s, rival {s['rival']}; "
          f"validation seeds {s['seeds']}; results in {out}")

    runner = Runner(folder, original, s, a.jobs, os.path.join(out, "work"), fit)
    try:
        if st is None:
            t = time.time()
            v0 = runner.score([start], val)[0]
            st = {"algo": a.algo, "start": start, "current": start, "best": start, "start_val": v0,
                  "best_val": v0, "steps": 0, "accepted": 0, "elapsed_s": 0.0, "last_val_s": 0.0,
                  "runs": runner.runs, "done": False}
            if a.algo == "ga":
                st["pop"] = [start] + [mutate(start, rnd, num, sw, a.sigma) for _ in range(a.pop - 1)]
            with open(hist_path, "w", newline="") as f:
                csv.writer(f).writerow(["step", "minutes", "current_fitness", "accepted", "validation",
                                        "best_validation"])
            per_run = (time.time() - t) / max(1, math.ceil(len(val) / a.jobs))
            per_step = per_run * math.ceil((a.pop * a.k_ga if a.algo == "ga" else 2 * a.k) / a.jobs)
            print(f"start point: validation {v0:.3f}. One step takes about {per_step/60:.1f} min here: "
                  f"about {int(a.hours * 3600 / per_step)} steps in {a.hours} h", flush=True)
        else:
            print(f"resuming after {st['steps']} steps ({st['elapsed_s']/3600:.2f} h)", flush=True)
        runner.runs = st["runs"]
        if not st["done"]:
            st = search(a, st, runner, rnd, num, sw, val, state_path, hist_path)
        report(a, st, runner, name, out, final, original, folder)
    except KeyboardInterrupt:
        runner.close(stop=True)
        print("\npaused: run the same command to resume")
        return
    runner.close()


def save(st, rnd, path):
    s_rng = rnd.getstate()
    st["rng"] = [s_rng[0], list(s_rng[1]), s_rng[2]]
    with open(path + ".tmp", "w") as f:
        json.dump(st, f, indent=1)
    os.replace(path + ".tmp", path)


def search(a, st, runner, rnd, num, sw, val, state_path, hist_path):
    budget = a.hours * 3600
    t0 = time.time() - st["elapsed_s"]
    while time.time() - t0 < budget:
        acc = ""
        if a.algo == "ga":
            seeds = rnd.sample(range(POOL[0], POOL[1] + 1), a.k_ga)
            fits = runner.score(st["pop"], seeds)
            order = sorted(range(len(fits)), key=lambda i: -fits[i])
            ranked = [st["pop"][i] for i in order]
            st["current"], cur = ranked[0], fits[order[0]]

            def tourney():
                i, j = rnd.randrange(len(fits)), rnd.randrange(len(fits))
                return st["pop"][i] if fits[i] >= fits[j] else st["pop"][j]
            new = ranked[:a.elite]
            while len(new) < a.pop:
                child = crossover(tourney(), tourney(), rnd) if rnd.random() < 0.7 else dict(tourney())
                new.append(mutate(child, rnd, num, sw, a.sigma))
            st["pop"] = new
        else:
            seeds = rnd.sample(range(POOL[0], POOL[1] + 1), a.k)
            if a.algo == "random":
                cand = random_genome(st["current"], rnd, num, sw)
            else:
                cand = mutate(st["current"], rnd, num, sw, a.sigma)
            f_cur, f_cand = runner.score([st["current"], cand], seeds)
            delta = f_cand - f_cur
            ok = delta >= 0
            if a.algo == "sa" and not ok:
                temp = a.t0 * max(0.0, 1.0 - (time.time() - t0) / budget)
                ok = temp > 1e-9 and rnd.random() < math.exp(delta / temp)
            if ok:
                st["current"] = cand
                st["accepted"] += 1
            acc, cur = int(ok), (f_cand if ok else f_cur)
        st["steps"] += 1
        el = time.time() - t0
        v = ""
        if el - st["last_val_s"] >= a.val_every * 60:
            v = runner.score([st["current"]], val)[0]
            st["last_val_s"] = el = time.time() - t0
            if v > st["best_val"]:
                st["best"], st["best_val"] = dict(st["current"]), v
        st["elapsed_s"], st["runs"] = el, runner.runs
        with open(hist_path, "a", newline="") as f:
            csv.writer(f).writerow([st["steps"], round(el / 60, 1), round(cur, 3), acc,
                                    "" if v == "" else round(v, 3), round(st["best_val"], 3)])
        save(st, rnd, state_path)
        print(f"  step {st['steps']:4d}  {el/60:6.1f} min  current {cur:.3f}"
              + ("  accepted" if acc == 1 else "")
              + (f"  validation {v:.3f} (best {st['best_val']:.3f})" if v != "" else ""), flush=True)
    st["done"] = True
    save(st, rnd, state_path)
    return st


def report(a, st, runner, name, out, final, original, folder):
    lines = [f"swarm optimize {name}: {st['algo']}, {st['steps']} steps, {st['elapsed_s']/3600:.2f} h, "
             f"{st['runs']} runs",
             f"validation (seeds of team.json): start {st['start_val']:.3f} -> best {st['best_val']:.3f}"]
    if st["best"] == st["start"]:
        lines += ["the search did not find a team better than the start point in validation (yet).",
                  f"Train longer (2 h or more), or try another --algo. No final check needed: best = start."]
        open(os.path.join(out, "report.txt"), "w").write("\n".join(lines) + "\n")
        print("\n".join(lines))
        plot(out, name, st)
        return
    print(f"final check on {len(final)} unseen seeds ({a.final_seeds}) ...", flush=True)
    res = runner.play([st["start"], st["best"]], final)
    lines.append(f"final check on {len(final)} unseen seeds ({a.final_seeds}):")
    for label, rows in (("start", res[0]), ("best", res[1])):
        iu = [r["a_in_u"] for r, _ in rows]
        lines.append(f"  {label:5s}: in its U {mean(iu):.2f} +- {sd(iu):.2f}, stopped outside "
                     f"{mean([r['a_stopped_outside'] for r, _ in rows]):.2f}, fitness {mean([f for _, f in rows]):.3f}")
    d = [r2["a_in_u"] - r1["a_in_u"] for (r1, _), (r2, _) in zip(res[0], res[1])]
    se = sd(d) / math.sqrt(len(d))
    verdict = ("a real improvement" if mean(d) > 2 * se else
               "real, but worse" if mean(d) < -2 * se else "no clear difference: it could be luck")
    lines.append(f"  difference best - start, robots in their U on the same seeds: {mean(d):+.2f} +- {se:.2f} "
                 f"(standard error): {verdict}")
    changed = [f"  {k}: {st['start'][k]} -> {v}" for k, v in st["best"].items() if v != st["start"][k]]
    lines += ["parameters that changed:"] + changed
    best_path = os.path.join(out, "best_team.json")
    with open(best_path, "w") as f:
        f.write(team_text(original, st["best"]))
    lines += ["", f"best parameters: {best_path}",
              f"your {name}/team.json was not changed. To use them: copy best_team.json over it, then",
              f"measure again with swarm eval {name}"]
    open(os.path.join(out, "report.txt"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    plot(out, name, st)


def plot(out, name, st):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        rows = list(csv.DictReader(open(os.path.join(out, "history.csv"))))
        x = [float(r["minutes"]) / 60 for r in rows]
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.plot(x, [float(r["current_fitness"]) for r in rows], ".", alpha=0.35,
                label="current team (new training seeds every step)")
        vx = [xx for xx, r in zip(x, rows) if r["validation"]]
        ax.plot([0] + vx, [st["start_val"]] + [float(r["validation"]) for r in rows if r["validation"]], "o-",
                label="validation (seeds of team.json)")
        ax.plot([0] + x, [st["start_val"]] + [float(r["best_validation"]) for r in rows], "-", label="best validation")
        ax.set_xlabel("hours"); ax.set_ylabel("fitness"); ax.set_title(f"{name}: {st['algo']}")
        ax.legend(fontsize=8)
        fig.tight_layout(); fig.savefig(os.path.join(out, "progress.png"), dpi=120)
        print(f"figure: {os.path.join(out, 'progress.png')}")
    except Exception as e:                                             # the figure is optional
        print("no figure:", e)


def add_parser(sub):
    p = sub.add_parser("optimize", help="train the parameters of team.json (hill, sa, ga, random)",
                       description=__doc__, formatter_class=__import__("argparse").RawDescriptionHelpFormatter)
    p.add_argument("folder")
    p.add_argument("--algo", choices=ALGOS, default="hill")
    p.add_argument("--hours", type=float, default=2.0, help="time to search (default 2)")
    p.add_argument("--jobs", type=int, default=1, help="runs at a time (one per physical core)")
    p.add_argument("--k", type=int, default=12, help="new training seeds per step (hill, sa, random; "
                                                     "fewer is faster but noisier)")
    p.add_argument("--pop", type=int, default=8, help="ga: population size")
    p.add_argument("--k-ga", type=int, default=6, help="ga: new training seeds per generation")
    p.add_argument("--elite", type=int, default=2, help="ga: best kept unchanged")
    p.add_argument("--t0", type=float, default=0.5, help="sa: starting temperature (fitness units)")
    p.add_argument("--sigma", type=float, default=0.15, help="size of a change, fraction of each range")
    p.add_argument("--fixed", help="parameters not to train, e.g. signals.relays,behavior.speed")
    p.add_argument("--val-every", type=float, default=15, help="minutes between validations")
    p.add_argument("--final-seeds", default="2001-2020", help="unseen seeds of the final check")
    p.add_argument("--search-seed", type=int, default=0, help="random seed of the search itself")
    p.add_argument("--rival", help="none, sparring or a team folder (default: team.json)")
    p.add_argument("--robots", type=int)
    p.add_argument("--arena", type=float)
    p.add_argument("--duration", type=float)
    p.add_argument("--fresh", action="store_true", help="delete a previous run and start again")
    p.add_argument("--out", help="folder for the results (default: results/<team>/optimize)")
    return p
