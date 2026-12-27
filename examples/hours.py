"""Mountains at any time of day. Change `hour` and save: the sun travels there, and arrives on
a bar line.

  j          the hills jump
  space      tap along with the music to set the tempo
  enter      arrive now
"""
from vjam import *

hour = 6.5  # 0 to 24. Try 12, 18 and 23
wind = 0.02  # speeds ease across too

beat = tempo(120, tap="space")
landing(beat, bars=2, now="enter")

sky = shader("""
    let turn = (hour - 6.0) / 24.0 * TAU; let height = sin(turn);
    let day = smoothstep(-0.1, 0.5, height); let dusk = exp(-height * height * 12.0);
    let up = clamp(p.y * 0.6 + 0.35, 0.0, 1.0);
    var c = mix(mix(vec3f(0.10, 0.14, 0.32), vec3f(0.02, 0.03, 0.11), up),
                mix(vec3f(0.85, 0.93, 0.90), vec3f(0.16, 0.50, 0.76), up), day);
    c = mix(c, mix(vec3f(1.0, 0.56, 0.30), vec3f(0.36, 0.18, 0.45), sqrt(up)), dusk);
    let q = p * 40.0; let star = hash3(vec3f(floor(q), 1.0));
    let glow = clamp(1.0 - length(fract(q) - 0.5) / (0.1 + 0.3 * star.y), 0.0, 1.0);
    c += step(0.985, star.x) * glow * clamp(p.y * 3.0, 0.0, 1.0) * (1.0 - day) * 1.5;
    let sun = length(p - vec2f(-cos(turn) * 1.3, height * 0.95 - 0.2));
    let moon = length(p - vec2f(cos(turn) * 1.3, -height * 0.85 - 0.2));
    c += vec3f(0.5, 0.28, 0.13) * exp(-sun * 2.5) + vec3f(0.18, 0.24, 0.36) * exp(-moon * 4.0);
    c = mix(c, vec3f(1.0, 0.94, 0.76), 1.0 - smoothstep(0.2, 0.205, sun));
    c = mix(c, vec3f(0.90, 0.93, 0.96), 1.0 - smoothstep(0.12, 0.125, moon));
    return vec4f(c, 1.0);""", hour=hour).buffer()

jump = key("j").hit(0.5)
land = sky
for i in range(6):  # from the farthest ridge to the nearest
    near = i / 5
    land = land.shader("""
        if (p.y > level + tall) { return A(p); }  // nothing this high, so don't work it out
        let x = p.x * (0.9 + near) + seed + drift;
        var ridge = 0.0; var size = tall;
        for (var i = 0; i < 6; i++) {
            ridge += size * (0.5 - abs(noise3(vec3f(x * exp2(f32(i)), seed, 0.0)) - 0.5));
            size *= 0.45;
        }
        let cover = clamp((level + ridge - p.y) * 200.0, 0.0, 1.0);
        if (cover <= 0.0) { return A(p); }
        let haze = B(vec2f(p.x * 0.5, -0.1)).rgb;  // far hills fade into the sky
        let c = mix(haze, haze * vec3f(0.06, 0.09, 0.16), near * 0.85 + 0.1);
        let mist = haze * clamp((level + 0.1 - p.y) * 1.7, 0.0, 1.0) * 0.3 * (1.0 - near);
        if (cover >= 1.0) { return vec4f(c + mist, 1.0); }
        return vec4f(mix(A(p).rgb, c + mist, cover), 1.0);""",
        sky, near=near, seed=i * 7.3, drift=t * (wind * (i + 1)), level=-0.35 - i * 0.2,
        tall=(0.5 + near * 0.4) * (1 + jump * 0.6))

out(land)
