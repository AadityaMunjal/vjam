"""Two players, two inks, one sheet of paper. Where they overlap you get a third colour.

  uv run vjam run examples/duet.py --friends

  j          your sun swells
  k          stripes
  l          ripples
  space      tap along with the music to set the tempo

You print in red. Your friend has the same keys, and prints in blue. Until somebody joins,
a s d play their part.
"""
from vjam import *

beat = tempo(110, tap=key("space", player=1))


def ink(colour, side, keys):
    """What one player prints, on their side of the paper."""
    swell, stripes, ripples = keys
    x, y = side * (0.45 + sin(beat.bar * 6.28) * 0.05), side * cos(beat.bar * 6.28) * 0.08
    sun = circle(0.42 + beat.pulse * 0.04 + swell.hit(0.8) * 0.4, soft=0.35)
    lines = osc(4, speed=side * 0.1).rotate(side * 0.125) * stripes.hit(1.5)
    waves = osc(4, speed=1).kaleido(60) * ripples.hit(1.5)
    shapes = sun.lighten(waves).move(x, y).lighten(lines)
    # A halftone screen: more ink makes bigger dots. Each ink has its own angle.
    dots = shapes.shader("""
        let q = rot(p, tilt) * 12.0; let cell = floor(q) + 0.5;
        let level = sqrt(luma(A(rot(cell / 12.0, -tilt))));
        return vec4f(vec3f(smoothstep(-0.06, 0.06, level * 0.8 - length(q - cell))), 1.0);
        """, tilt=side * 0.26)
    return color("white").mix(color(colour), dots)


mine = [key(k, player=1) for k in "jkl"]
theirs = [key(k, player=2) | key(solo, player=1) for k, solo in zip("jkl", "asd")]

out(color("#f4ecdc") * ink("#ff4f5e", -1, mine) * ink("#1f7fd1", 1, theirs))
