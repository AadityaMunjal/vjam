from liveviz import *

# Reacts to your microphone. Play some music near it.

core = ring(0.25 + audio.bass * 0.3, width=0.04 + audio.beat * 0.1)
core = core.displace(color_noise(3, speed=0.2 + audio.mid), audio.high * 0.25 + 0.05)
core = core.palette("neon", shift=t * 0.1, cycles=0.6).mask(core)

tunnel = feedback(core, lambda last: last
                  .zoom(1.02 + audio.bass * 0.03)
                  .displace(color_noise(2), 0.006)
                  .hue(0.003) * 0.96)

bars = spectrum(height=0.5).tint(0.3, 0.8, 1.0) * 0.35

out((tunnel + bars).rgb_shift(audio.beat * 0.02).bloom(0.5))
