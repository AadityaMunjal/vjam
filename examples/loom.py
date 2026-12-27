"""A loom that weaves your rhythm. Every hit leaves its mark in the cloth, so a phrase that
you keep turns into a repeating pattern.

  a s d f    a mark in each of the four strips
  l          keep: weave the last four beats again and again (tap again to add, hold to clear)
  space      tap along with the music to set the tempo
"""
from vjam import *

beat = tempo(120, tap="space")
keep(beat, "l", beats=4)

rows = beat.beats * 6  # six threads to a beat, and 72 fill the screen
head = (rows - rows % 1) * 2 / 72  # where it's being woven. The cloth goes round like a belt


def strip(k, x, ground, mark):
    """One strip of cloth. A mark starts as wide as the strip and narrows as the hit fades."""
    hit = key(k, f"strip {k}").hit(0.9)
    width = (1 - (1 - hit) ** 3) * 0.6 - 0.1
    band, gap, core = (rect(width - less, 9, soft=0.001) for less in (0, 0.17, 0.28))
    cloth = color(ground).mix(color(mark), band).mix(color(ground), gap).mix(color(mark), core)
    return (cloth * rect(4 / 9, 9, soft=0.001)).move(x) * (1 + hit * 0.3)


strips = strip("a", 2 / 9, "#3a1140", "#ff8a1f") + strip("s", 6 / 9, "#d81e6b", "#ffe1c9")
strips = strips + strip("d", 10 / 9, "#ff8a1f", "#4a0f48")
strips = (strips + strip("f", 14 / 9, "#5b1350", "#36c3b4")).mirror()

# Only the newest row changes. The rest stays exactly where it is, so it never blurs.
cloth = feedback(strips, lambda last: last.shader("""
    return select(A(p), B(p), fract((head - p.y) * 0.5) < 0.03);""", strips, head=head),
    blend="none")

# Unrolled, with the newest row at the bottom, over the bare threads of the loom.
out(cloth.pixelate(72).shader("""
    let c = A(vec2f(p.x, fract((head - p.y * 0.96) * 0.5) * 2.0 - 1.0));
    let thread = abs(fract(p.x * 18.0) - 0.5) * 2.0;
    let bare = vec3f(0.13, 0.05, 0.15) + smoothstep(0.6, 0.7, thread) * vec3f(0.30, 0.17, 0.20);
    return vec4f(mix(bare, c.rgb * (0.86 + 0.14 * thread), step(0.01, luma(c))), 1.0);""",
    head=head))
