"""Words on top, and looks over the whole picture, all switched with keys.

  a          words over the visuals (again to take them off)
  s          the visuals inside the words
  right left next or previous line
  9 8        old film, printed dots
  0          a wall of TVs, one more row each press (shift+0 for one screen again)
"""
from vjam import *

LYRICS = """
PLAY
THE KEYS

LIKE AN
INSTRUMENT

NOTHING
STOPS
"""

cells = voronoi(5, speed=0.4).palette("neon", shift=t * 0.1).kaleido(6).rotate(speed=0.03)
stage = cells.bloom(0.4)

words = text(pages(LYRICS), index=counter("right", "left"), size=0.55)
show = stage.overlay(words, over="a", inside="s")

show = show.screens(counter("0", reset="shift+0", start=1, high=8))
show = show.film(key("9").toggle()).dots(key("8").toggle())

out(show)
