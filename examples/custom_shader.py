from liveviz import *

# For when you want to write WGSL yourself. p is the position; y runs from -1 to 1.

plasma = shader("""
    let v = sin(p.x * freq + time) + sin(length(p) * freq * 1.7 - time * 1.3);
    return vec4f(vec3f(v * 0.25 + 0.5), 1.0);
""", freq=6, time=t)

# A(p) reads the node the effect is applied to.
waves = plasma.shader("return A(p + vec2f(0.0, sin(p.x * 8.0) * amount));", amount=lfo(0.2, 0, 0.2))

out(waves.palette("ocean", cycles=2))
