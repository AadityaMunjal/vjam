"""Words stretched between your hands like a rubber band.

  hands      hold up both: the word reaches from one to the other. Pull, squeeze and turn it
  space      tap along with the music. There's a new word every bar
"""
from vjam import *

WORDS = """
PLAY

WITH

YOUR

HANDS
"""

beat = tempo(110, tap="space")
left, right = hand("left"), hand("right")
x, y = (left.x + right.x) / 2 * 1.78, (left.y + right.y) / 2  # halfway between them
wide = (hands.gap * 1.15 + 0.15).clamp(0.4, 1.3)

word = text(pages(WORDS), index=beat.beats / 4, size=2)  # as large as fits
word = word.shader("return A(p / vec2f(wide, tall));", wide=wide, tall=0.5 / (wide + 0.2) + 0.4)
word = word.rotate(hands.tilt).move(x, y)

# Each frame stamps the word on top of the last one, enlarged. Black and white take turns.
stripe = lfo(1.6, shape="square")
rings = feedback(word, lambda last: last.move(-x, -y).zoom(1.018).move(x, y)
                 .threshold(0.5, soft=0.4).mix(solid(stripe), word), blend="none")

out(rings.mix(color("#ff3b1f"), word))
