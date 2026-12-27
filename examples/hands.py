"""Play with your hands in front of the camera. Try it on a friend.

  move          two lights follow your hands
  pinch         flare up
  hands apart   open the flower behind them
  tilt          turn it, like a steering wheel
  wave          stir up the colours

Try `uv run vjam hands` first, to check that the camera can see you.
"""
from vjam import *

left, right = hand("left"), hand("right")


def light(h, colour):
    glow = circle(0.03 + h.pinch * 0.14, soft=0.05 + h.pinch * 0.1).move(h.x * 1.78, h.y)
    return glow.tint(colour).brightness(h.seen)


lights = light(left, "cyan") + light(right, "hotpink")
trails = feedback(lights, zoom=1.012, hue=0.004, fade=0.965)

stir = (left.speed + right.speed).clamp()
flower = noise(3, speed=0.15 + stir).displace(color_noise(3), 0.15 + stir * 0.4)
flower = flower.palette("neon", shift=t * 0.05, cycles=3).kaleido(8)
flower = flower.zoom(0.7 + hands.gap).rotate(hands.tilt).contrast(1.6)
flower = flower.brightness(0.35 + hands.gap) * circle(0.25 + hands.gap * 1.3, soft=0.12)

out((flower + trails + lights).bloom(0.7))
