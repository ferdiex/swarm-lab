# swarm-lab

Teams of simulated e-puck robots race to their own food. Final project of
the AI course (agents, Russell and Norvig): each team writes the agent of
its robots, fixes a jam, trains its parameters and plays a tournament.

![The arena in the middle of a race: blue robots go to the gray U on the left, orange robots to the black U on the right; beacons glow green, relays wear a red ring](docs/arena.png)

The robots are PyBullet twins of the real e-puck 1, calibrated with
[epuck-remote](https://github.com/ferdiex/epuck-remote): motion, infrared
and ground sensors, control timing and loudness against distance.

## Status

**Part 1 (published):** the simulator, `check`, `run`, `eval`, `man`, the
team template, the jam to fix and the COMPLETE sections of `agent.py`.

**Part 2 (published):** training with a search algorithm (`swarm optimize`
and your own `fitness.py`, see [Training](#training-swarm-optimize)) and the
improvement route. Already have a team? `git pull`, then `swarm check my_team`.

**Tournament tools (published):** `swarm match` to play a match as in the
tournament against any other team folder, and `swarm highlights` for a short
video of a game. `swarm tournament`, `swarm show` and `swarm replay3d` are
the facilitator's tools for the tournament and the final. Before delivering:
if you trained, copy `best_team.json` over `team.json` (the tournament reads
`team.json`; `swarm check` warns you), then make the zip with `swarm pack my_team`.

## Project documents (in Spanish)

The course documents and presentations, also sent by email, are in
[`docs/proyecto/`](docs/proyecto/):

| | document | presentation |
|---|---|---|
| Part 1 | [parte1_documento.pdf](docs/proyecto/parte1_documento.pdf) | [parte1_presentacion.pdf](docs/proyecto/parte1_presentacion.pdf) |
| Part 2 | [parte2_documento.pdf](docs/proyecto/parte2_documento.pdf) | [parte2_presentacion.pdf](docs/proyecto/parte2_presentacion.pdf) |
| Tournament and delivery | [torneo_documento.pdf](docs/proyecto/torneo_documento.pdf) | [torneo_presentacion.pdf](docs/proyecto/torneo_presentacion.pdf) |

## Install

No installation possible? Use the Google Colab notebook (no live view; your
team folder is kept in Google Drive):
[open swarm-lab in Colab](https://colab.research.google.com/github/ferdiex/swarm-lab/blob/main/colab/swarm_lab.ipynb).

With conda (Windows, macOS and Linux; no compiler needed):

```bash
git clone https://github.com/ferdiex/swarm-lab.git
cd swarm-lab
conda env create -f environment.yml
conda activate swarm-lab
pip install -e .
swarm check
```

Updates during the course: `git pull` inside the `swarm-lab` folder.

### Windows

- Type the commands in the **Anaconda Prompt** (or **Miniforge Prompt**),
  not in PowerShell: Windows PowerShell does not accept `&&`, and conda may
  not be set up there. Type the commands one at a time.
- No `git`? Install it with conda, no installer or administrator rights
  needed: `conda install -c conda-forge git`
- Laptops: plug in the charger and switch to the High performance power plan
  before measuring; on battery saving a run can take twice as long:

  ```
  powercfg /setactive SCHEME_MIN
  ```

  When you finish, go back to the Balanced plan:

  ```
  powercfg /setactive SCHEME_BALANCED
  ```

  `powercfg /getactivescheme` shows the plan in use. The same setting is in
  Control Panel, Power Options.

### Slow computer?

- `swarm eval --jobs N` runs N seeds at a time: use the number of physical
  cores (4 on most laptops). More than that gains little.
- The live view is the slowest part: press `+` a few times (x4 or x8) to
  draw fewer frames. To see only the end of a run, use `--snapshot`.
- Do not open `--live` while an `eval` is using every core.
- Still too slow? Measure in the Colab notebook (link above).

## Commands

| command | what for |
|---|---|
| `swarm new my_team` | a team folder from the template |
| `swarm check my_team` | installation, `team.json`, `agent.py` and which COMPLETE sections are done |
| `swarm man [name]` | manual of every parameter; topics: `layers`, `signals`, `jam`, `percepts`, `action`, `memory` |
| `swarm run my_team --live` | one run in a live 2D window (space: pause, + and -: speed, q: quit) |
| `swarm run my_team --snapshot end.png` | one run without a window, picture of the end |
| `swarm eval my_team --seeds 1-10 --jobs 4` | several seeds: `runs.csv`, `robots.csv`, `summary.json`, `eval.png` |
| `swarm optimize my_team --hours 2 --jobs 4` | train the parameters of `team.json` (`--algo hill`, `sa`, `ga` or `random`) |
| `swarm highlights my_team rival_team --seed 1` | a short video (.mp4, needs ffmpeg) of the key moments of a game: arrivals, changes of leader, 5 robots, the end |
| `swarm show team_a team_b --seed 4` | (facilitator) a game live and smooth, for the final in class (needs `pip install pygame-ce`) |
| `swarm replay3d team_a team_b --seed 4` | (facilitator) 3D slow-motion replays of the goals of a game (slow; needs ffmpeg and `pip install opencv-python`) |
| `swarm pack my_team` | the zip to deliver: only `team.json`, `agent.py` and `fitness.py`, after `swarm check` |
| `swarm match my_team rival_team --jobs 4` | a match as in the tournament: 15 against 15, every seed on both sides (`games.csv`, `match.json`) |

The team's name is the name of its folder (`my_team` in these examples):
up to 16 letters, digits or `_`. It appears in the view and in the
tournament; to rename a team, rename its folder.

`run` and `eval` take the settings of the `experiment` section of
`team.json`; `--rival none|sparring|FOLDER`, `--robots`, `--arena`,
`--duration`, `--seeds` and `--swap` override them. `--jobs` runs that
many seeds at a time (one per physical core).

## The arena

A square arena (1.5 m for practice, 2 m in the tournament) with a U-shaped
enclosure at each side, open to the center. The inside of the left U is
gray, the inside of the right U black. Your team's food is the left U
(`--swap`: the right one); a robot only recognizes its own. Start positions
are random and mirrored left to right, so each robot of one team is as far
from its U as its twin of the other team.

## The team folder

- `team.json`: every parameter you can change without programming, one per
  line with a comment (`//` comments are allowed). `swarm man <name>`
  explains each one: what it does, the layer of the agent it acts on, its
  default and range, and what happens when it is larger or smaller.
- `agent.py`: `act(percepts, memory, params)`, called 10 times per simulated
  second for each robot. Returns the wheel speeds (-1..1), the LED
  (off, green, red) and whether the robot sounds. The base agent comes in
  layers (subsumption) with four sections to complete (`# >>> COMPLETE n` ...
  `# <<< COMPLETE n`).

![Subsumption layers of the base agent: 5 food, 4 relay, 3 light, 2 sound, 1 wall, 0 explore; a higher layer that acts suppresses the layers below](docs/subsumption.png)

`swarm man layers` explains when each layer acts and what it does.

- `fitness.py`: `fitness(run, robots)`, how good one run was, for
  `swarm optimize`. The template one counts the robots in their U plus a
  bonus for reaching 5 early. Teams made before Part 2 do not have it:
  `swarm optimize` copies the template one the first time.

Percepts, the only information an agent gets:

| percept | meaning |
|---|---|
| `ir` | 8 proximity values 0..1 (7 cm range) |
| `ground` | 3 floor readings: ~855 floor, ~470 gray U, ~170 black U |
| `on_food` | on its own team's U |
| `sound` | loudness of every robot sounding, both teams together, no direction |
| `hat` | my hat in this match: blue (home, left U) or orange (away, right U) |
| `leds` | robots with an LED on in view (60 cm, +-40 deg): bearing, distance, hat, LED (green or red) |
| `time`, `dt` | seconds since the start, seconds per step (0.1) |

Two roles use the signals, the LEDs of a real e-puck 1: a **beacon** is on
its own food (green body LED, sound) and a **relay** stopped outside the
food, blocked next to a light, to pass the light on (red LED ring, silent).
Sound is shared: nobody can tell which team is sounding.

**Hats.** Teams do not choose a color. Like home and away shirts, the match
puts a hat on every robot: blue for the team whose food is the left U (home)
and orange for the team whose food is the right U (away). In practice your
team plays at home unless you use `--swap`; in the tournament every match is
played on both sides. On real robots the hat would be a colored cover. A
robot knows its own hat (`percepts["hat"]`); never write the color in your
code. The camera reports the hat and the LED of every robot with an LED on
in view; following only your own team, spying on the rival or ignoring it
is up to your agent.

**Only the robots inside their U at the end count.** At the end, the live
view shows the robots that do not count in gray.

`swarm run --live` is for watching, `swarm eval` for measuring.

## What `swarm eval` measures

Per run and team: robots in their U at the end (center inside the U, or
ground sensors on its food), robots stopped outside their U (moved less than
2 cm in the last 10 s), robots in the rival's U, first arrival, time until 5
robots were in the U, seconds spent signaling outside the U, and the error if
the agent failed. Per robot (`robots.csv`): arrival time, where it ended,
whether it was stopped.

## Training (`swarm optimize`)

`swarm optimize my_team --hours 2 --jobs 4` searches for better values of the
parameters of `team.json`, starting from yours, scored by your `fitness.py`.

- **Algorithms:** `--algo hill` (hill climbing, the default), `sa` (simulated
  annealing), `ga` (genetic algorithm) and `random` (random search: a
  baseline that a good algorithm should not lose to).
- **No memorizing:** every step plays NEW seeds (1000-9999), and the teams
  being compared play the same ones. A search on a few fixed seeds learns
  those scenes, not the task.
- **Validation:** every 15 minutes the current team plays the seeds of
  `team.json` (1-10); the best team is the one with the best validation.
- **Final check:** at the end, your start point and the best team play the
  same unseen seeds (2001-2020). The report says whether the difference is
  real or could be luck (more than 2 standard errors away from 0).
- **Your `team.json` is never changed.** The best values go to
  `results/my_team/optimize/best_team.json` (with your comments), next to
  `report.txt`, `history.csv` and `progress.png`. Copy it over your
  `team.json` if you agree, then measure again with `swarm eval`.
- **Pause and resume:** Ctrl+C pauses; the same command resumes. `--fresh`
  starts again; `--out` keeps several runs apart (e.g. one per algorithm).
- **Keep some parameters fixed:** `--fixed signals.relays,behavior.speed`.
- **Slow computer:** `--k 6` plays 6 seeds per step instead of 12 (faster,
  noisier). A step takes about 3 minutes on 6 cores; a night is plenty.

## Rules of the tournament (summary)

15 against 15 in the 2 m arena, 300 s, mirrored starts, hidden seeds. Every
seed is played on both sides, exchanging the U (3 seeds: 6 games). The team
with more robots in its U, added over the games, wins the match; tie: the
team that reached 5 robots sooner, adding its times. Only `team.json`,
`agent.py` and `fitness.py` may change, and the tournament reads `team.json`
(after training, copy `best_team.json` over it). The agent only uses its
percepts. If an agent raises an error, or is too slow (one call to `act()`
over 1 s, or all its calls over 10 % of the simulated time), its robots stop
and the match goes on.

The facilitator runs `swarm tournament`: a league where every team plays
every other team (3 points for a win, 1 for a draw), then a final where the
first 3 teams of the league play each other with new seeds. The final table
gives the podium (+5, +3 and +1).

`swarm match my_team other_team --jobs 4` plays a match with these
conditions (the example rules in `swarm/data/rules.json`, with seeds that are
not the hidden ones; `sparring` is a valid rival). A game takes about 3
minutes on one core.

**Every robot has its own copy of `agent.py`.** Robots of a team do not
share variables, not even through `params`: they only know what they see
and hear, as real robots.

## Provenance

- `swarm/sim/` and `swarm/robots/`: the e-puck 1 twin of epuck-remote, the
  e-puck part of easabrain (measured from the Webots e-puck PROTO files by
  Cyberbotics, which are not redistributed).
- `swarm/data/sound_loudness_2292.csv`: loudness against distance measured
  on the real e-puck 2292 with epuck-remote.
- `swarm/data/braitenberg_avoidance.json`: obstacle-avoidance weights from
  the essim project.
- `swarm/data/jingle_synth.wav`: our own synthesis of Jingle Bells (James
  Lord Pierpont, 1857; public domain).

MIT license.
