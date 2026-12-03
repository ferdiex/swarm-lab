"""fitness.py - how good was one run of your team? Used by swarm optimize to train.

swarm optimize runs your team on many seeds and calls fitness() once per run.
A larger number is better. Training keeps the parameters that score higher on average.

run: one dictionary for the whole run of your team
    in_u              robots in their U at the end (what wins a match)
    in_rival_u        robots inside the rival's U at the end
    stopped_outside   robots stopped outside their U at the end (the jam)
    first_s           seconds until the first robot reached the food (None: nobody)
    time_to_5         seconds until 5 robots were in the U at once (None: never)
    signal_outside_s  robot-seconds with an LED on outside the U (relays)
    robots            robots in your team
    duration          simulated seconds of the run

robots: one dictionary per robot of your team
    arrived_s         seconds when it first reached the food (None: never)
    in_u, in_rival_u, stopped_outside   true or false, at the end
    signal_outside_s  seconds it spent as a relay

The tournament only counts robots in their U at the end. A fitness that rewards something
else can help training (or mislead it): measure and explain it in your report.
"""


def fitness(run, robots):
    score = run["in_u"]                                   # what wins a match
    if run["time_to_5"] is not None:                       # a bonus (0..1) for reaching 5 early
        score += 1.0 - run["time_to_5"] / run["duration"]
    return score
