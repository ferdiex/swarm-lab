"""
replay3d.py - 3D replays of the goals of a game, like a TV replay.

  swarm replay3d team_a team_b --seed 4 [--swap] [--goals 1] [--rules rules.json]

The game is played once (as in the tournament) and recorded: the pose and
LEDs of every robot at every step. A goal is a robot entering its U and
staying there. For each goal chosen, a second, visual-only PyBullet scene
(the detailed e-puck twins, hats, LED rings, the U and the walls) is posed
from the record and filmed with a camera that follows the robot, in slow
motion, with its path drawn on the floor. Nothing is simulated again: the
physics of the game is untouched.

Slow to draw (the 3D renderer runs on the CPU): meant for a few goals of the
final, the night before showing them. Needs ffmpeg and OpenCV (opencv-python).
"""
import json
import math
import os
import shutil
import subprocess
import sys
import time

import numpy as np

W, H = 960, 540
FPS = 30
SLOW = 0.5                  # game seconds per video second
BEFORE, AFTER = 5.0, 2.0    # s of game before and after the goal
TRAIL = 4.0                 # s of path drawn behind the robot
STAY = 2.0                  # s a robot must stay in its U for its entry to be a goal
SHADOW = 1
LIFT = 0.0005               # m above the floor, as the robots rest in the game
HAT_RGBA = {"blue": (0.12, 0.47, 0.71, 1), "orange": (1.0, 0.5, 0.05, 1)}
HAT_BGR = {"blue": (180, 119, 31), "orange": (14, 127, 255)}


# --- record ------------------------------------------------------------------------------
def record(fa, fb, rules, seed, swap):
    """Play the game and keep what the replays need."""
    from . import _pb                                              # noqa: F401  (pybullet, quietly)
    from .compete import team_name
    from .match import Match, Team
    a, b = Team(fa, team_name(fa)), Team(fb, team_name(fb))
    m = Match(a, b, robots=rules["robots"], arena=rules["arena"], duration=rules["duration"],
              seed=seed, swap=swap, target=rules["target"])
    rec = {"half": m.half, "walls": m.wall_rects, "food": m.food_rects, "black": [rf < 0.3 for rf in m.u_refl],
           "boxes": m.boxes, "own_u": m.own_u, "team_of": list(m.team_of), "n": m.n,
           "teams": [{"name": t.name, "hat": t.hat} for t in m.teams], "seed": seed, "swap": swap,
           "duration": m.duration, "t": [0.0], "poses": [[m.pose(i) for i in range(m.n)]],
           "led": [[None] * m.n], "in_u": [[False] * m.n]}
    while m.t < m.duration - 1e-9:
        m.step()
        rec["t"].append(m.t)
        rec["poses"].append([m.pose(i) for i in range(m.n)])
        rec["led"].append([m.handles[i]["led"] for i in range(m.n)])
        rec["in_u"].append([m.in_u(i, m.own_u[m.team_of[i]]) for i in range(m.n)])
    rec["summary"] = {k: v for k, v in m.summary().items() if not isinstance(v, (list, dict))}
    m.close()
    return rec


def find_goals(rec):
    """Goals: (step, robot) where a robot enters its U and stays STAY s, in time order,
    with the score of its team right after."""
    dt = rec["t"][1] - rec["t"][0]
    stay = int(round(STAY / dt))
    goals = []
    for i in range(rec["n"]):
        inside = [row[i] for row in rec["in_u"]]
        for s in range(1, len(inside)):
            if inside[s] and not inside[s - 1] and all(inside[s:s + stay]):
                goals.append((s, i))
    goals.sort()
    out, score = [], [0, 0]
    for s, i in goals:
        k = rec["team_of"][i]
        score[k] += 1
        out.append({"step": s, "t": rec["t"][s], "robot": i, "team": k, "score": list(score)})
    return out


# --- the visual scene --------------------------------------------------------------------
class Scene:
    def __init__(self, rec):
        import pybullet as p
        from .sim import world as Wd
        self.p, self.rec = p, rec
        self.cid = p.connect(p.DIRECT)
        box = self.box
        h = rec["half"]
        box((0, 0, -0.005), (h + 0.3, h + 0.3, 0.005), (0.68, 0.68, 0.66, 1))           # floor
        for x, y, z, sx, sy in ((h + 0.01, 0, 0.05, 0.01, h + 0.02), (-h - 0.01, 0, 0.05, 0.01, h + 0.02),
                                (0, h + 0.01, 0.05, h, 0.01), (0, -h - 0.01, 0.05, h, 0.01)):
            box((x, y, z), (sx, sy, 0.05), (0.69, 0.16, 0.22, 1))                         # arena walls
        for (x0, x1, y0, y1), black in zip(rec["food"], rec["black"]):
            g = 0.13 if black else 0.56
            box(((x0 + x1) / 2, (y0 + y1) / 2, 0.00015), (abs(x1 - x0) / 2, (y1 - y0) / 2, 0.00015), (g, g, g, 1))
        for x, y, wd, ht in rec["walls"]:
            box((x + wd / 2, y + ht / 2, 0.05), (wd / 2, ht / 2, 0.05), (0.33, 0.33, 0.33, 1))   # U walls
        urdf = os.path.join(os.path.dirname(os.path.abspath(Wd.__file__)), "..", "robots", "epuck.urdf")
        self.robots, self.hats, self.rings, self.leds = [], [], [], []
        for i in range(rec["n"]):
            body = p.loadURDF(urdf, [0, 0, 0], useFixedBase=True)
            # PyBullet places a body by its center of mass, not by the frame of the model:
            # without this the robots sat 1.5 cm into the floor
            self.com_z = p.getDynamicsInfo(body, -1)[3][2]
            links = Wd._link_index_by_name(body)
            Wd._apply_epuck_colors(body, links)
            self.robots.append(body)
            self.leds.append(links.get("body_led"))
            hat = rec["teams"][rec["team_of"][i]]["hat"]
            self.hats.append(self.disc(0.026, 0.006, HAT_RGBA[hat]))
            self.rings.append(self.disc(0.039, 0.004, (0.95, 0.08, 0.06, 1)))
        self.led_state = [None] * rec["n"]
        sys.path.insert(0, os.path.dirname(urdf))
        from make_epuck_urdf import BODY_LED_ON_COLOR, COLORS
        self.led_colors = BODY_LED_ON_COLOR, COLORS

    def box(self, pos, half, rgba):
        p = self.p
        v = p.createVisualShape(p.GEOM_BOX, halfExtents=half, rgbaColor=rgba)
        return p.createMultiBody(0, -1, v, pos)

    def disc(self, r, h, rgba):
        p = self.p
        v = p.createVisualShape(p.GEOM_CYLINDER, radius=r, length=h, rgbaColor=rgba)
        return p.createMultiBody(0, -1, v, [0, 0, -1])

    def pose(self, poses, leds):
        p = self.p
        BODY_LED_ON_COLOR, COLORS = self.led_colors
        for i, (x, y, yaw) in enumerate(poses):
            q = p.getQuaternionFromEuler([0, 0, yaw])
            p.resetBasePositionAndOrientation(self.robots[i], [x, y, LIFT + self.com_z], q)
            p.resetBasePositionAndOrientation(self.hats[i], [x, y, 0.054 + LIFT], q)
            ring_z = 0.048 + LIFT if leds[i] == "red" else -1
            p.resetBasePositionAndOrientation(self.rings[i], [x, y, ring_z], q)
            if leds[i] != self.led_state[i] and self.leds[i] is not None:
                col = BODY_LED_ON_COLOR if leds[i] == "green" else COLORS["body_led"]
                p.changeVisualShape(self.robots[i], self.leds[i], rgbaColor=list(col))
                self.led_state[i] = leds[i]

    def shot(self, eye, target):
        p = self.p
        view = p.computeViewMatrix(eye, target, [0, 0, 1])
        proj = p.computeProjectionMatrixFOV(42, W / H, 0.05, 4.0)
        img = p.getCameraImage(W, H, view, proj, renderer=p.ER_TINY_RENDERER, lightDirection=[-0.15, 0.2, 1.0],
                               shadow=SHADOW, lightAmbientCoeff=0.6, lightDiffuseCoeff=0.55, lightSpecularCoeff=0.1)
        rgb = np.reshape(np.asarray(img[2], dtype=np.uint8), (H, W, 4))[:, :, :3]
        return np.ascontiguousarray(rgb[:, :, ::-1]), np.array(view).reshape(4, 4).T, np.array(proj).reshape(4, 4).T

    def close(self):
        self.p.disconnect(self.cid)


def project(pts, view, proj):
    """World points (N x 3) to pixels, for drawing the path over the image."""
    P = np.c_[pts, np.ones(len(pts))] @ (proj @ view).T
    ok = P[:, 3] > 1e-6
    ndc = P[:, :3] / P[:, 3:4]
    px = np.c_[(ndc[:, 0] + 1) / 2 * W, (1 - ndc[:, 1]) / 2 * H]
    return px, ok


GAP = 0.03                  # m between footprints along the path
RING = np.array([[math.cos(a), math.sin(a)] for a in np.linspace(0, 2 * math.pi, 14, endpoint=False)])


def footprints(img, rec, i, s, t, view, proj, color):
    """The path of robot i in the last TRAIL s as footprints on the floor: a flat disc
    every GAP m travelled, seen in perspective; the older, the smaller and fainter.
    None under the robot itself."""
    import cv2
    dt = rec["t"][1] - rec["t"][0]
    first = max(0, s - int(TRAIL / dt))
    x_now, y_now = rec["poses"][s][i][:2]
    levels, last = {}, None                                           # opacity level -> polygons
    for k in range(s, first - 1, -1):                                 # from now back in time
        x, y = rec["poses"][k][i][:2]
        if math.hypot(x - x_now, y - y_now) < 0.045:                  # under the robot
            continue
        if last is not None and math.hypot(x - last[0], y - last[1]) < GAP:
            continue
        last = (x, y)
        age = (t - rec["t"][k]) / TRAIL                               # 0 new .. 1 old
        r = 0.009 - 0.004 * min(1.0, age)
        ring = np.c_[x + r * RING[:, 0], y + r * RING[:, 1], np.full(len(RING), 0.002)]
        px, ok = project(ring, view, proj)
        if not ok.all():
            continue
        level = min(3, int(age * 4))                                  # 4 levels of fading
        levels.setdefault(level, []).append(px.round().astype(np.int32))
    for level, polys in levels.items():
        over = img.copy()
        cv2.fillPoly(over, polys, color, cv2.LINE_AA)
        alpha = (0.95, 0.75, 0.5, 0.3)[level]
        img = cv2.addWeighted(over, alpha, img, 1 - alpha, 0)
    return img


def lerp_pose(a, b, u):
    d = (b[2] - a[2] + math.pi) % (2 * math.pi) - math.pi
    return (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, a[2] + d * u)


def render_goal(rec, goal, path, quiet=False):
    import cv2
    rec_t = rec["t"]
    dt = rec_t[1] - rec_t[0]
    i, k = goal["robot"], goal["team"]
    team = rec["teams"][k]
    x0, x1, y0, y1 = rec["boxes"][rec["own_u"][k]]
    u_center = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
    out_dir = -np.sign(u_center[0]) or 1.0                     # from the U toward the middle of the arena
    scene = Scene(rec)
    t0, t1 = max(0.0, goal["t"] - BEFORE), min(rec["duration"], goal["t"] + AFTER)
    n_frames = int((t1 - t0) / SLOW * FPS)
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "21", "-pix_fmt", "yuv420p", path], stdin=subprocess.PIPE)
    cam = None
    start = time.time()
    name = team["name"]
    for f in range(n_frames):
        t = t0 + f * SLOW / FPS
        s = min(int(t / dt), len(rec_t) - 2)
        u = (t - rec_t[s]) / dt
        poses = [lerp_pose(a, b, u) for a, b in zip(rec["poses"][s], rec["poses"][s + 1])]
        leds = rec["led"][s + 1] if u > 0.5 else rec["led"][s]
        scene.pose(poses, leds)
        rx, ry, _ = poses[i]
        # the camera: low, on the arena side of the U, looking at the robot and the U behind it
        target = np.array([0.6 * rx + 0.4 * u_center[0], 0.7 * ry + 0.3 * u_center[1], 0.02])
        want = np.array([rx + out_dir * 0.50, ry - 0.30, 0.36])
        cam = want if cam is None else cam + 0.08 * (want - cam)
        img, view, proj = scene.shot(cam.tolist(), target.tolist())
        img = footprints(img, rec, i, s, t, view, proj, HAT_BGR[team["hat"]])
        # the captions
        score = rec["in_u"][s]
        sc = [sum(score[j] for j in range(rec["n"]) if rec["team_of"][j] == kk) for kk in (0, 1)]
        board = (f"{rec['teams'][0]['name']} {sc[0]}  -  {sc[1]} {rec['teams'][1]['name']}"
                 f"     {t:5.1f} s     seed {rec['seed']}")
        cv2.rectangle(img, (0, 0), (W, 40), (255, 255, 255), -1)
        cv2.putText(img, board, (16, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (30, 30, 30), 2, cv2.LINE_AA)
        cv2.putText(img, "REPLAY  x" + f"{SLOW:g}", (W - 190, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (55, 42, 176),
                    2, cv2.LINE_AA)
        if t >= goal["t"]:
            msg = f"GOAL!  {name}, robot {i}: {goal['score'][k]} in its U"
            (tw, th), _ = cv2.getTextSize(msg, cv2.FONT_HERSHEY_SIMPLEX, 1.1, 3)
            cv2.rectangle(img, ((W - tw) // 2 - 14, H - 70), ((W + tw) // 2 + 14, H - 22), (205, 243, 255), -1)
            cv2.putText(img, msg, ((W - tw) // 2, H - 34), cv2.FONT_HERSHEY_SIMPLEX, 1.1,
                        HAT_BGR[team["hat"]], 3, cv2.LINE_AA)
        ff.stdin.write(img.tobytes())
        if not quiet and f % 30 == 0:
            el = time.time() - start
            print(f"\r  frame {f + 1}/{n_frames}, about {el / (f + 1) * (n_frames - f - 1) / 60:.0f} min left ",
                  end="", flush=True)
    ff.stdin.close()
    ff.wait()
    scene.close()
    if not quiet:
        print(f"\r  {n_frames} frames in {time.time() - start:.0f} s -> {path}            ")
    return path


def pick(goals, which):
    """Which goals to film: 'all', a number n (the first n), or 'last'."""
    if which == "all":
        return goals
    if which == "last":
        return goals[-1:]
    return goals[:int(which)]


def cmd_replay3d(a):
    from .compete import load_rules, team_folder
    if shutil.which("ffmpeg") is None:
        sys.exit("swarm replay3d needs ffmpeg")
    try:
        import cv2  # noqa: F401
    except ImportError:
        sys.exit("swarm replay3d needs OpenCV: pip install opencv-python")
    rules = load_rules(a.rules)
    for k in ("robots", "arena", "duration"):
        v = getattr(a, k)
        if v is not None:
            rules[k] = v
    fa, fb = team_folder(a.team_a), team_folder(a.team_b)
    print("playing the game (as in the tournament) ...", flush=True)
    t0 = time.time()
    rec = record(fa, fb, rules, a.seed, a.swap)
    goals = find_goals(rec)
    s = rec["summary"]
    print(f"  {s['a_team']} {s['a_in_u']}, {s['b_team']} {s['b_in_u']} in their U  "
          f"({len(goals)} goals, {time.time() - t0:.0f} s)")
    if not goals:
        print("no goals in this game")
        return 0
    for g in goals:
        print(f"  goal {goals.index(g) + 1}: {rec['teams'][g['team']]['name']}, robot {g['robot']}, {g['t']:.0f} s")
    out = a.out or os.path.join("results", "replay3d")
    side = "swap" if a.swap else "home"
    for g in pick(goals, a.goals):
        n = goals.index(g) + 1
        path = os.path.join(out, f"{rec['teams'][0]['name']}_vs_{rec['teams'][1]['name']}_seed{a.seed}_{side}"
                                 f"_goal{n}.mp4")
        print(f"goal {n}:", flush=True)
        render_goal(rec, g, path)
    return 0


def add_parser(sub):
    p = sub.add_parser("replay3d", help="3D replays of the goals of a game (slow; ffmpeg and opencv)")
    p.add_argument("team_a", help="a team folder")
    p.add_argument("team_b", help="the rival team folder, or 'sparring'")
    p.add_argument("--seed", type=int, default=1, help="the seed of the game (default 1)")
    p.add_argument("--swap", action="store_true", help="the game with the sides exchanged")
    p.add_argument("--goals", default="1", help="which goals: a number n (the first n), last or all (default 1)")
    p.add_argument("--rules", default=None, help="rules file (default: the example rules)")
    p.add_argument("--robots", type=int, default=None, help="for tests only: robots per team")
    p.add_argument("--arena", type=float, default=None, help="for tests only: arena side in m")
    p.add_argument("--duration", type=float, default=None, help="for tests only: seconds per game")
    p.add_argument("--out", default=None, help="output folder (default results/replay3d)")
    p.set_defaults(func=cmd_replay3d)
