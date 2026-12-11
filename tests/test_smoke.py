"""Smoke tests: python tests/test_smoke.py (about 30 s)."""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from swarm import params as P                              # noqa: E402
from swarm.cli import complete_regions, parse_seeds            # noqa: E402
from swarm.match import Match, Team, check_action, sparring_folder   # noqa: E402

TEMPLATE = os.path.join(ROOT, "swarm", "template")


def test_template_matches_registry():
    prm, problems = P.load_team(os.path.join(TEMPLATE, "team.json"))
    assert problems == [], problems
    assert prm == P.defaults(), "template team.json differs from the defaults in params.py"


def test_sparring_is_the_template():
    a = open(os.path.join(TEMPLATE, "agent.py")).read()
    b = open(os.path.join(sparring_folder(), "agent.py")).read()
    assert a == b, "swarm/sparring/agent.py must be a copy of swarm/template/agent.py"
    assert open(os.path.join(TEMPLATE, "team.json")).read() == \
        open(os.path.join(sparring_folder(), "team.json")).read()


def test_four_complete_sections():
    assert sorted(complete_regions(open(os.path.join(TEMPLATE, "agent.py")).read())) == [1, 2, 3, 4]


def test_action_clipping():
    a = check_action({"left": 3, "right": -2, "led": "red", "sound": 1})
    assert a == {"left": 1.0, "right": -1.0, "led": "red", "sound": True}
    try:
        check_action({"left": 0, "right": 0, "led": 2})
        raise AssertionError("a bad led must raise")
    except ValueError:
        pass


def test_old_team_json():
    import tempfile
    d = tempfile.mkdtemp()
    open(os.path.join(d, "team.json"), "w").write('{"color": "blue", "signals": {"beacon_timeout": 30}}')
    _, problems = P.load_team(os.path.join(d, "team.json"))
    assert any("relay_timeout" in pr for pr in problems), problems
    assert any("hat" in pr for pr in problems), problems


def test_hats():
    for swap, hats in ((False, ("blue", "orange")), (True, ("orange", "blue"))):
        a, b = Team(TEMPLATE, "template"), Team(sparring_folder(), "sparring")
        m = Match(a, b, robots=2, arena=1.5, duration=0.5, seed=1, swap=swap)
        assert (a.hat, b.hat) == hats
        pc = m.make_percepts(0, m.sensors[0].read(m.handles[0]))
        assert pc["hat"] == hats[0]
        m.close()


def test_template_version_and_names():
    from swarm.cli import team_name_ok, template_version
    assert template_version(os.path.join(TEMPLATE, "agent.py")) is not None
    assert team_name_ok("my_team") and team_name_ok("/x/Lobos_2")
    assert not team_name_ok("way_too_long_name") and not team_name_ok("mi-equipo")


def test_seeds():
    assert parse_seeds("1-3,7") == [1, 2, 3, 7]


def test_match_runs_and_repeats():
    out = []
    for _ in range(2):
        a, b = Team(TEMPLATE, "template"), Team(sparring_folder(), "sparring")
        m = Match(a, b, robots=4, arena=1.5, duration=10.0, seed=3)
        t0 = time.time()
        out.append({k: v for k, v in m.run().items() if not k.endswith("_agent_s")})   # timing varies
        print(f"  4 vs 4, 10 s: {time.time() - t0:.1f} s")
        assert m.failed == [None, None], m.failed
        poses = [tuple(round(v, 6) for v in m.pose(i)) for i in range(m.n)]
        out.append(poses)
        m.close()
    assert out[0] == out[2] and out[1] == out[3], "the same seed must give the same run"


def test_fitness_template():
    from swarm.optimize import load_fitness
    f = load_fitness(TEMPLATE)
    run = {"in_u": 6, "in_rival_u": 0, "stopped_outside": 1, "first_s": 5.0, "time_to_5": 75.0,
           "signal_outside_s": 0.0, "robots": 10, "duration": 150.0}
    assert abs(f(run, []) - 6.5) < 1e-9
    assert f(dict(run, time_to_5=None), []) == 6


def test_optimize_rewrites_team_json():
    import random
    from swarm import optimize as O
    original = open(os.path.join(TEMPLATE, "team.json")).read()
    prm, _ = P.load_team(os.path.join(TEMPLATE, "team.json"))
    start = {k: prm[k] for k in O.NUMERIC + O.SWITCHES}
    rnd = random.Random(0)
    path = os.path.join(ROOT, "tests", "_tmp_team.json")
    try:
        for _ in range(50):
            g = O.random_genome(start, rnd, O.NUMERIC, O.SWITCHES)
            text = O.team_text(original, g)
            assert text.count("//") == original.count("//"), "comments must be kept"
            open(path, "w").write(text)
            got, problems = P.load_team(path)
            assert problems == [] and all(got[k] == g[k] for k in g)
    finally:
        if os.path.exists(path):
            os.remove(path)


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f()
            print("ok", name)


def test_robots_share_no_variables(tmp_path):
    """Each robot has its own agent.py and params: a global counter only counts its own calls."""
    import shutil
    folder = tmp_path / "cheat"
    shutil.copytree(TEMPLATE, folder)
    with open(folder / "agent.py", "a") as f:
        f.write("\nSHARED = {'n': 0}\n_act = act\n\n"
                "def act(percepts, memory, params):\n"
                "    SHARED['n'] += 1\n"
                "    params['n'] = params.get('n', 0) + 1\n"
                "    memory['shared'], memory['params'] = SHARED['n'], params['n']\n"
                "    return _act(percepts, memory, params)\n")
    m = Match(Team(str(folder)), None, robots=3, arena=1.5, duration=2.0, seed=1)
    m.run()
    steps = len(m.history)
    assert all(mm["shared"] == steps and mm["params"] == steps for mm in m.memory)
    m.close()


def test_match_decision():
    from swarm.compete import decide
    rules = {"duration": 300, "target": 5}

    def g(a_in, b_in, a_t=None, b_t=None):
        return {"a_team": "A", "b_team": "B", "a_in_u": a_in, "b_in_u": b_in,
                "a_time_to_5": a_t, "b_time_to_5": b_t, "a_error": "", "b_error": ""}
    assert decide([g(6, 4), g(3, 4)], rules)["winner"] == "A"                    # 9 to 8
    r = decide([g(5, 5, 100, 120), g(5, 5, None, 200)], rules)                     # 400 s vs 320 s
    assert r["winner"] == "B" and r["decided_by"].startswith("tie-break")
    assert decide([g(5, 5, 100, 100)], rules)["winner"] is None


def test_tournament_table_and_review(tmp_path):
    from swarm.compete import table, ties, review_agent
    rules = {"points": {"win": 3, "draw": 1, "loss": 0}}

    def m(a, b, ia, ib, winner):
        return {"result": {"a": {"team": a, "in_u": ia, "time_to_target": 100.0},
                           "b": {"team": b, "in_u": ib, "time_to_target": 100.0}, "winner": winner}}
    rows = table(["X", "Y", "Z"], [m("X", "Y", 9, 5, "X"), m("X", "Z", 6, 6, None), m("Y", "Z", 7, 3, "Y")], rules)
    assert [r["team"] for r in rows] == ["X", "Y", "Z"] and [r["points"] for r in rows] == [4, 3, 1]
    assert ties(rows) == []
    agent = tmp_path / "agent.py"
    agent.write_text("import math\nimport numpy as np\nfrom swarm.helpers import forward\nimport pybullet\n"
                     "import gc\nx = open('f')\n")
    notes = review_agent(str(agent))
    assert notes == ["line 4: imports pybullet", "line 5: imports gc", "line 6: uses open()"]
    assert review_agent(TEMPLATE + "/agent.py") == []


def test_highlight_moments():
    from swarm.highlights import find_events, windows
    hist = [(t / 10, 0, 0) for t in range(0, 100)]
    hist += [(10 + t / 10, 1, 0) for t in range(0, 100)]          # A first in at 10 s, leads
    hist += [(20 + t / 10, 1, 3) for t in range(0, 100)]          # B takes the lead at 20 s
    hist += [(30 + t / 10, 5, 3) for t in range(0, 100)]          # A reaches 5 and leads again at 30 s
    ev = find_events(hist, ["A", "B"], 5, 40.0)
    kinds = [(e["t"], e["kind"]) for e in ev]
    assert kinds == [(10.0, "first"), (20.0, "first"), (20.0, "lead"), (30.0, "target"), (30.0, "lead"),
                     (40.0, "end")]
    assert [(w[0], w[1]) for w in windows(ev, 40.0)] == [(4.0, 40.0)]       # 6 s before, 3 after: they touch
    assert [(w[0], w[1]) for w in windows(ev[:1] + ev[-1:], 40.0)] == [(4.0, 13.0), (34.0, 40.0)]


def test_pack(tmp_path):
    import shutil
    import zipfile
    from swarm.cli import main
    folder = tmp_path / "neurodivergentes"                     # 16 characters: a valid name
    shutil.copytree(TEMPLATE, folder, ignore=shutil.ignore_patterns("__pycache__"))
    (folder / "notes.txt").write_text("not delivered")
    out = tmp_path / "out.zip"
    assert main(["pack", str(folder), "--out", str(out)]) == 0
    names = sorted(zipfile.ZipFile(out).namelist())
    assert names == ["neurodivergentes/agent.py", "neurodivergentes/fitness.py", "neurodivergentes/team.json"]
