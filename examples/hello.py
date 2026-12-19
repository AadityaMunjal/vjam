from liveviz import *

# Run with:  uv run liveviz run examples/hello.py
# Then change a number and save.

clouds = noise(scale=2, speed=0.15)
shape = clouds.displace(color_noise(1.5), 0.4).palette("sunset", shift=t * 0.05, cycles=2)

out(shape.kaleido(6).rotate(speed=0.02))
