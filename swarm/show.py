"""
show.py - a game shown live and smooth, for the final in class.

  swarm show team_a team_b --seed 4 [--swap] [--rules rules.json]

One process simulates (PyBullet, the same game as in the tournament) and
sends the state of every step; this process draws it with pygame at 60
frames per second, moving the robots smoothly between steps. It plays at
real time (x1). The simulation of 30 robots runs about at real time, so x2
only works if the computer keeps up; when it does not, the drawing waits.

Keys: space pause / resume, + and - speed, f full screen, q quit.
Needs pygame (pip install pygame-ce, or pygame), only on the computer that shows the final.
"""
import math
import os
import sys
import time

HAT = {"blue": (31, 119, 180), "orange": (255, 127, 14)}
GREEN, RED, GRAY, DARK = (34, 196, 15), (224, 32, 27), (217, 217, 217), (51, 51, 51)
WALL, ARENA = (138, 138, 138), (176, 42, 55)
U_COLOR = {True: (34, 34, 34), False: (143, 143, 143)}     # black U, gray U
BG, TEXT = (255, 255, 255), (20, 20, 20)
W, H = 1280, 720
BUFFER = 4000                                                # states the simulation may run ahead (a whole game)
PREROLL = 15.0                                               # s of game simulated before the show starts


# --- the simulation process --------------------------------------------------------------
def simulate(fa, fb, rules, seed, swap, q):
    """Plays the game and puts on q: first the static scene, then one state per step."""
    from . import _pb                                        # noqa: F401  (pybullet, quietly)
    from .compete import team_name
    from .match import Match, Team
    a, b = Team(fa, team_name(fa)), Team(fb, team_name(fb))
    m = Match(a, b, robots=rules["robots"], arena=rules["arena"], duration=rules["duration"],
              seed=seed, swap=swap, target=rules["target"])
    q.put({"kind": "scene", "half": m.half, "walls": m.wall_rects, "food": m.food_rects,
           "black": [rf < 0.3 for rf in m.u_refl], "boxes": m.boxes, "own_u": m.own_u,
           "teams": [{"name": t.name, "hat": t.hat} for t in m.teams], "team_of": list(m.team_of),
           "n": m.n, "per_team": m.robots_per_team, "duration": m.duration, "seed": seed})
    stopped = [0, 0]
    while m.t < m.duration - 1e-9:
        m.step()
        poses = [m.pose(i) for i in range(m.n)]
        counts = [m.in_u(i, m.own_u[m.team_of[i]]) for i in range(m.n)]
        if int(round(m.t * 10)) % 10 == 0:                   # once a second: robots stopped outside
            stopped = [sum(m.stopped_outside(i) for i in range(m.n) if m.team_of[i] == k) for k in (0, 1)]
        q.put({"kind": "step", "t": m.t, "poses": poses, "counts": counts,
               "led": [m.handles[i]["led"] for i in range(m.n)],
               "sound": [bool(m.handles[i]["sound"]) for i in range(m.n)],
               "in_u": list(m.history[-1][1:]), "stopped": stopped,
               "failed": [bool(f) for f in m.failed]})
    s = m.summary()
    q.put({"kind": "end", "summary": {k: s[k] for k in s if not isinstance(s[k], (list, dict))}})
    m.close()


# --- drawing -----------------------------------------------------------------------------
class Board:
    def __init__(self, scene, screen, fonts):
        self.s, self.screen, self.f = scene, screen, fonts
        self.size = min(H - 20, int(W * 0.56))
        self.ox, self.oy = 10, (H - self.size) // 2
        self.scale = self.size / (2 * scene["half"] + 0.06)
        self.static = self.draw_static()
        self.history = [(0.0, 0, 0)]

    def px(self, x, y):
        h = self.s["half"] + 0.03
        return (self.ox + (x + h) * self.scale, self.oy + (h - y) * self.scale)

    def rect(self, x, y, w, h):
        import pygame
        x0, y0 = self.px(x, y + h)
        return pygame.Rect(round(x0), round(y0), round(w * self.scale), round(h * self.scale))

    def draw_static(self):
        import pygame
        surf = pygame.Surface((W, H))
        surf.fill(BG)
        s, h = self.s, self.s["half"]
        pygame.draw.rect(surf, ARENA, self.rect(-h, -h, 2 * h, 2 * h), 4)
        for x, y, w, hh in s["walls"]:
            pygame.draw.rect(surf, WALL, self.rect(x, y, w, hh))
        for (x0, x1, y0, y1), black in zip(s["food"], s["black"]):
            pygame.draw.rect(surf, U_COLOR[black], self.rect(min(x0, x1), y0, abs(x1 - x0), y1 - y0))
        for k, t in enumerate(s["teams"]):
            x0, x1, y0, y1 = s["boxes"][s["own_u"][k]]
            lab = self.f["b"].render(t["name"], True, HAT[t["hat"]], BG)
            cx, cy = self.px((x0 + x1) / 2, y1 + 0.05)
            surf.blit(lab, lab.get_rect(center=(cx, cy)))
        return surf

    def frame(self, a, b, alpha, speed, paused, final):
        """Draw the state between steps a and b (alpha 0..1)."""
        import pygame
        scr, s = self.screen, self.s
        scr.blit(self.static, (0, 0))
        r = 0.037 * self.scale
        glow = pygame.Surface((W, H), pygame.SRCALPHA)
        for i in range(s["n"]):
            xa, ya, ta = a["poses"][i]
            xb, yb, tb = b["poses"][i]
            d = (tb - ta + math.pi) % (2 * math.pi) - math.pi
            x, y, yaw = xa + (xb - xa) * alpha, ya + (yb - ya) * alpha, ta + d * alpha
            cx, cy = self.px(x, y)
            if b["sound"][i]:
                for k in range(3):
                    ph = (b["t"] * 0.8 + k / 3) % 1.0
                    rr = (0.045 + 0.18 * ph) * self.scale
                    pygame.draw.circle(glow, (85, 85, 85, int(140 * (1 - ph))), (cx, cy), rr, 2)
            if b["led"][i] == "green":
                pygame.draw.circle(glow, GREEN + (115,), (cx, cy), 0.064 * self.scale)
        scr.blit(glow, (0, 0))
        for i in range(s["n"]):
            xa, ya, ta = a["poses"][i]
            xb, yb, tb = b["poses"][i]
            d = (tb - ta + math.pi) % (2 * math.pi) - math.pi
            x, y, yaw = xa + (xb - xa) * alpha, ya + (yb - ya) * alpha, ta + d * alpha
            cx, cy = self.px(x, y)
            col = HAT[s["teams"][s["team_of"][i]]["hat"]]
            if b["led"][i] == "red":
                pygame.draw.circle(scr, RED, (cx, cy), 0.047 * self.scale + 2, 5)
            body = GRAY if (final and not b["counts"][i]) else col
            pygame.draw.circle(scr, body, (cx, cy), r)
            pygame.draw.circle(scr, col if body == GRAY else DARK, (cx, cy), r, 2)
            pygame.draw.line(scr, (0, 0, 0), (cx, cy), (cx + r * math.cos(yaw), cy - r * math.sin(yaw)), 2)
        self.panel(b, speed, paused, final)

    def panel(self, st, speed, paused, final):
        import pygame
        scr, s, f = self.screen, self.s, self.f
        x0 = self.ox + self.size + 30
        head = f"FINAL   {s['duration']:.0f} s   seed {s['seed']}" if final else \
            f"time {st['t']:5.0f} / {s['duration']:.0f} s   seed {s['seed']}"
        scr.blit(f["h"].render(head, True, ARENA if final else TEXT, BG), (x0, 20))
        for k, t in enumerate(s["teams"]):
            y = 80 + 110 * k
            pygame.draw.rect(scr, HAT[t["hat"]], (x0, y, 14, 70))
            side = "home" if t["hat"] == "blue" else "away"
            scr.blit(f["b"].render(f"{t['name']}  ({t['hat']} hat, {side})", True, TEXT, BG), (x0 + 26, y))
            scr.blit(f["big"].render(f"{st['in_u'][k]}", True, HAT[t["hat"]], BG), (x0 + 26, y + 26))
            scr.blit(f["n"].render(f"/{s['per_team']} in its U    {st['stopped'][k]} stopped outside",
                                   True, TEXT, BG), (x0 + 80, y + 42))
            if st["failed"][k]:
                scr.blit(f["n"].render("ERROR: its robots stopped", True, ARENA, BG), (x0 + 26, y + 72))
        if final:
            scr.blit(f["b"].render("Only the robots inside their U count.", True, ARENA, BG), (x0, 296))
            scr.blit(f["b"].render("Gray robots do not count.", True, ARENA, BG), (x0, 320))
        # the race curve
        gx, gy, gw, gh = x0 + 30, 380, W - x0 - 60, 250
        pygame.draw.line(scr, TEXT, (gx, gy + gh), (gx + gw, gy + gh), 1)
        pygame.draw.line(scr, TEXT, (gx, gy), (gx, gy + gh), 1)
        scr.blit(f["n"].render("robots in their U", True, TEXT, BG), (gx + gw // 2 - 60, gy - 26))
        top = s["per_team"] + 0.5
        for k, t in enumerate(s["teams"]):
            pts = [(gx + gw * h[0] / s["duration"], gy + gh - gh * h[1 + k] / top) for h in self.history]
            if len(pts) > 1:
                pygame.draw.lines(scr, HAT[t["hat"]], False, pts, 3)
        for v in range(0, s["per_team"] + 1, 5):
            yy = gy + gh - gh * v / top
            scr.blit(f["s"].render(str(v), True, TEXT, BG), (gx - 22, yy - 8))
        scr.blit(f["s"].render("time [s]", True, TEXT, BG), (gx + gw - 60, gy + gh + 8))
        keys = f"space: pause   + / -: speed (x{speed:g})   f: full screen   q: quit" + ("   PAUSED" if paused else "")
        scr.blit(f["s"].render(keys, True, (80, 80, 80), BG), (x0, H - 30))
        legend = "green glow: beacon   red ring: relay   gray waves: sound"
        scr.blit(f["s"].render(legend, True, (80, 80, 80), BG), (x0, H - 54))


def show(fa, fb, rules, seed, swap, screenshot=None):
    import multiprocessing as mp
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    try:
        import pygame
    except ImportError:
        sys.exit("swarm show needs pygame: pip install pygame-ce (or pip install pygame)")
    ctx = mp.get_context("spawn")
    q = ctx.Queue(BUFFER)
    proc = ctx.Process(target=simulate, args=(fa, fb, rules, seed, swap, q), daemon=True)
    proc.start()
    pygame.display.init()
    pygame.font.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("swarm-lab: the final")
    fonts = {"h": pygame.font.SysFont("arial", 30, bold=True), "b": pygame.font.SysFont("arial", 20, bold=True),
             "big": pygame.font.SysFont("arial", 48, bold=True), "n": pygame.font.SysFont("arial", 18),
             "s": pygame.font.SysFont("arial", 15)}
    screen.fill(BG)
    screen.blit(fonts["h"].render("preparing the arena ...", True, TEXT, BG), (40, 40))
    pygame.display.flip()
    scene = q.get()
    board = Board(scene, screen, fonts)
    first = q.get()
    states = [dict(first, t=0.0), first] if first["kind"] == "step" else []
    dt = first["t"]                                            # simulation step
    done, summary = False, None
    # a head start: the simulation slows down when many robots touch walls or each other;
    # with some seconds ready the show does not have to wait for it
    while not done and states[-1]["t"] < PREROLL:
        msg = q.get()
        if msg["kind"] == "end":
            done, summary = True, msg["summary"]
        else:
            states.append(msg)
        if len(states) % 10 == 0:
            screen.fill(BG)
            screen.blit(fonts["h"].render(f"preparing the arena ... {states[-1]['t']:.0f} / {PREROLL:.0f} s",
                                          True, TEXT, BG), (40, 40))
            pygame.display.flip()
            pygame.event.pump()
    clock = pygame.time.Clock()
    show_t, speed, paused = 0.0, 1.0, False
    full = False
    frames = 0
    while True:
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT or (ev.type == pygame.KEYDOWN and ev.key in (pygame.K_q, pygame.K_ESCAPE)):
                proc.terminate()
                pygame.quit()
                return summary
            if ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_SPACE:
                    paused = not paused
                elif ev.unicode in ("+", "="):
                    speed = min(8.0, speed * 2)
                elif ev.unicode == "-":
                    speed = max(0.25, speed / 2)
                elif ev.key == pygame.K_f:
                    full = not full
                    screen = pygame.display.set_mode((W, H), pygame.FULLSCREEN | pygame.SCALED if full else 0)
                    board.screen = screen
        while not done and not q.empty():                       # take what the simulation has ready
            msg = q.get()
            if msg["kind"] == "end":
                done, summary = True, msg["summary"]
            else:
                states.append(msg)
        elapsed = clock.tick(60) / 1000.0
        last_t = states[-1]["t"]
        if not paused:
            show_t = min(show_t + elapsed * speed, last_t)           # never ahead of the simulation
        i = min(int(show_t / dt), len(states) - 2)
        a, b = states[i], states[i + 1]
        alpha = 0.0 if b["t"] == a["t"] else min(1.0, max(0.0, (show_t - a["t"]) / (b["t"] - a["t"])))
        while len(board.history) < i + 2 and len(board.history) <= len(states) - 1:
            st = states[len(board.history)]
            board.history.append((st["t"], *st["in_u"]))
        final = done and show_t >= last_t - 1e-9
        board.frame(a, b, alpha, speed, paused, final)
        pygame.display.flip()
        frames += 1
        if screenshot and (final or frames == screenshot[1]):
            pygame.image.save(screen, screenshot[0])
            if final or screenshot[1]:
                proc.terminate()
                pygame.quit()
                return summary


def cmd_show(a):
    from .compete import load_rules, team_folder
    rules = load_rules(a.rules)
    for k in ("robots", "arena", "duration"):
        v = getattr(a, k)
        if v is not None:
            rules[k] = v
    for f in (a.team_a, a.team_b):
        if f != "sparring" and not os.path.isfile(os.path.join(f, "agent.py")):
            sys.exit(f"{f} is not a team folder")
    show(team_folder(a.team_a), team_folder(a.team_b), rules, a.seed, a.swap,
         screenshot=(a.screenshot, a.screenshot_frame) if a.screenshot else None)
    return 0


def add_parser(sub):
    p = sub.add_parser("show", help="a game live and smooth, for the final in class (needs pygame)")
    p.add_argument("team_a", help="a team folder")
    p.add_argument("team_b", help="the rival team folder, or 'sparring'")
    p.add_argument("--seed", type=int, default=1, help="the seed of the game (default 1)")
    p.add_argument("--swap", action="store_true", help="the game with the sides exchanged")
    p.add_argument("--rules", default=None, help="rules file (default: the example rules)")
    p.add_argument("--robots", type=int, default=None, help="for tests only: robots per team")
    p.add_argument("--arena", type=float, default=None, help="for tests only: arena side in m")
    p.add_argument("--duration", type=float, default=None, help="for tests only: seconds per game")
    p.add_argument("--screenshot", default=None, help=argparse_hidden())
    p.add_argument("--screenshot-frame", type=int, default=0, help=argparse_hidden())
    p.set_defaults(func=cmd_show)


def argparse_hidden():
    import argparse
    return argparse.SUPPRESS
