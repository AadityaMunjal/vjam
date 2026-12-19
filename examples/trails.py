from liveviz import *

dots = circle(0.06, soft=0.02).move(0.6).kaleido(5).rotate(speed=0.13)
dots = dots.zoom(lfo(0.2, 0.5, 1.4)).tint(1.0, 0.35, 0.2)

trail = feedback(dots, zoom=1.015, rotate=0.002, hue=0.004, fade=0.985)

out(trail.bloom(0.6))
