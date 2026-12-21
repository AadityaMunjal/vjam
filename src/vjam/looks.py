"""WGSL for the whole-picture looks: screen walls, film, dots and tape.

Pattern sizes are in 720ths of the screen height, so they look the same at any resolution.
"""

SCREENS = """
    if (grid < 1.5) { return A(p); }
    let uv = frame_uv(p) * floor(grid); let cell = floor(uv);
    let s = 1.0 - 2.0 * gap; let q = (fract(uv) - 0.5) / s + 0.5;
    if (any(q < vec2f(0.0)) || any(q > vec2f(1.0))) { return vec4f(0.0, 0.0, 0.0, 1.0); }
    // Each set has its own tint, brightness and hum, like a stack of old TVs.
    let own = hash3(vec3f(cell, 7.0)); let split = vec2f(0.0025 * crt, 0.0);
    var c = vec3f(A(from_uv(clamp(q + split, vec2f(0.0), vec2f(1.0)))).r, A(from_uv(q)).g,
                  A(from_uv(clamp(q - split, vec2f(0.0), vec2f(1.0)))).b);
    c *= mix(vec3f(1.0), vec3f(0.9 + 0.2 * own.x, 1.0, 1.1 - 0.2 * own.x), 0.5 * crt);
    c *= mix(1.0, 0.85 + 0.25 * own.y, crt);
    let lines = max(240.0 / floor(grid) * s, 40.0);
    c *= 1.0 - crt * 0.3 * (0.5 + 0.5 * cos(q.y * lines * TAU));
    c *= 1.0 - crt * 0.08 * (0.5 + 0.5 * sin((q.y + T.z * (0.15 + 0.2 * own.x)) * TAU));
    let g = q * 2.0 - 1.0;
    c *= mix(1.0, 1.0 - smoothstep(0.6, 1.9, length(g)), 0.5 * crt);
    c += crt * 0.05 * (1.0 - smoothstep(0.0, 0.9, length((g - vec2f(-0.45, 0.5)) * vec2f(0.8, 1.6))));
    return vec4f(c, 1.0);"""

FILM = """
    if (amount <= 0.0) { return A(p); }
    let frame = floor(T.z * 24.0); let jitter = hash3(vec3f(frame, 17.0, 2.0));
    let clean = A(p); let uv = frame_uv(p); let px = uv * vec2f(720.0 * T.x / T.y, 720.0);
    var y = luma(A(p + (jitter.xy - 0.5) * vec2f(0.0055, 0.0083)));
    // The curve pivots low, so dark footage keeps its shadows.
    y = clamp(0.3 + (y - 0.3) * (1.0 + contrast * 0.9), 0.0, 1.0);
    y = mix(y, y * y * (3.0 - 2.0 * y), contrast * 0.5);
    y *= 1.0 + (jitter.z - 0.5) * 0.06;
    y += (hash3(vec3f(px, frame)).x - 0.5) * 0.22 * grain;
    y *= mix(1.0, 1.0 - smoothstep(0.5, 1.6, length((uv * 2.0 - 1.0) * vec2f(1.0, 0.9))), 0.6);
    for (var i = 0; i < 3; i++) {
        let seed = floor(T.z * (6.0 + f32(i) * 3.0));
        let r = hash3(vec3f(seed, f32(i), 5.0)); let r2 = hash3(vec3f(seed, f32(i), 6.0));
        let width = (0.4 + r.z) / 1280.0 * 1.5;
        let line = (1.0 - smoothstep(0.0, width, abs(uv.x - r.y))) * step(r.x, 0.55 * scratches);
        y = mix(y, select(0.05, 0.95, r2.x > 0.5), line * 0.8);
    }
    let dust = hash3(vec3f(floor(px / 3.0), frame + 0.5));
    if (dust.x > 1.0 - 0.00008 * scratches) { y = select(0.02, 0.9, dust.y > 0.6); }
    let silver = vec3f(clamp(y, 0.0, 1.0)) * vec3f(1.0, 0.994, 0.976);
    return vec4f(mix(clean.rgb, silver, clamp(amount, 0.0, 1.0)), clean.a);"""

DOTS = """
    let c = A(p);
    if (amount <= 0.0) { return c; }
    let cell = floor(frame_uv(p) * vec2f(720.0 * T.x / T.y, 720.0) / max(size, 1.0));
    // Lift the shadows first, or dark footage turns into a few stray specks.
    let y = pow(max(luma(c), 0.0), 0.55)
          + (hash3(vec3f(cell, floor(T.z * 24.0))).x - 0.5) * 0.125;
    let on = step(bayer(cell) + 1.0 / 32.0, y);
    let hue = c.rgb / max(max(c.r, max(c.g, c.b)), 0.05);
    let lit = clamp(mix(c.rgb * 2.0, hue, 0.5), vec3f(0.0), vec3f(1.0));
    return vec4f(mix(c.rgb, lit * on, clamp(amount, 0.0, 1.0)), c.a);"""

# B is this effect's own previous frame.
VHS = """
    if (amount <= 0.0) { return A(p); }
    let time = T.z; let frame = floor(time * 30.0);
    var cc = frame_uv(p) * 2.0 - 1.0;
    cc *= 1.0 + amount * 0.06 * cc.yx * cc.yx;
    var uv = cc * 0.5 + 0.5;
    if (any(uv < vec2f(0.0)) || any(uv > vec2f(1.0))) { return vec4f(0.0, 0.0, 0.0, 1.0); }
    let track = 0.6 * amount; let wob = 0.5 * amount; let chroma = 0.6 * amount;
    // Vertical hold: constant jitter, and a jump now and then, more often on a kick.
    let hold = hash3(vec3f(floor(time * 24.0), 1.0, 1.0));
    uv.y += (hold.x - 0.5) * 0.003 * track;
    if (hold.y > 0.985 - 0.1 * kick) { uv.y += (hold.z - 0.5) * 0.08 * track; }
    let line = floor(uv.y * 240.0);
    var dx = sin(uv.y * 14.0 + time * 1.7) * 0.003 * wob
           + (noise3(vec3f(line * 0.5 + time * 40.0, 0.0, 0.0)) - 0.5) * 0.004 * wob;
    var band = 0.0;
    for (var i = 0; i < 2; i++) {
        var d = abs(uv.y - fract(time * (0.07 + 0.05 * f32(i)) + f32(i) * 0.43));
        d = min(d, 1.0 - d) * 30.0;
        band += select(kick, 1.0, i == 0) * exp(-d * d);
    }
    band *= track;
    dx += band * (hash3(vec3f(line, frame, 2.0)).x - 0.5) * 0.08;
    let foot = (1.0 - smoothstep(0.0, 0.04, uv.y)) * track;
    dx += foot * (0.04 + 0.03 * sin(uv.y * 900.0 + time * 60.0));
    let u = vec2f(fract(uv.x + dx), clamp(uv.y, 0.0, 1.0));
    // Sharp brightness over smeared colour.
    var yiq = to_yiq(A(from_uv(u)).rgb); var smear = vec2f(0.0);
    for (var k = -3; k <= 3; k++) {
        let at = vec2f(fract(u.x + f32(k) * 0.0065 * chroma + 0.004 * chroma), u.y);
        smear += (1.0 - abs(f32(k)) / 4.0) * to_yiq(A(from_uv(at)).rgb).yz;
    }
    yiq = vec3f(yiq.x, smear / 4.0 * (1.0 + 0.35 * chroma));
    yiq.x += 0.09 * amount * (to_yiq(A(from_uv(vec2f(fract(u.x - 0.014), u.y))).rgb).x - 0.3);
    var c = from_yiq(yiq);
    let split = (0.002 + 0.004 * abs(cc.x)) * chroma;
    c.r = mix(c.r, A(from_uv(vec2f(fract(u.x + split), u.y))).r, 0.6);
    c.b = mix(c.b, A(from_uv(vec2f(fract(u.x - split), u.y))).b, 0.6);
    let noise = 0.5 * amount; let px = frame_uv(p) * vec2f(720.0 * T.x / T.y, 720.0);
    c += (hash3(vec3f(px, frame)).x - 0.5) * 0.14 * noise;
    c = mix(c, vec3f(hash3(vec3f(px * 0.5, frame + 0.5)).y),
            clamp(band * 0.7 + foot * 0.8, 0.0, 1.0) * noise);
    let drop = hash3(vec3f(line, frame, 3.0));
    if (drop.x > 0.9965 - 0.004 * noise && abs(uv.x - drop.y) < 0.08 * drop.z) { c = vec3f(0.95); }
    let last = B(p).rgb;
    c = mix(max(c, last * 0.22 * amount), last, 0.05 * amount);
    c *= (1.0 - 0.22 * amount * (0.5 + 0.5 * cos(uv.y * 240.0 * TAU))) * (1.0 + 0.11 * amount);
    c *= mix(1.0, 1.0 - smoothstep(0.35, 1.35, length(cc)), 0.6 * min(amount, 1.0));
    // Lifted blacks, teal shadows, warm highlights.
    let l = dot(c, vec3f(0.299, 0.587, 0.114));
    let tape = c * 0.88 + vec3f(0.035, 0.05, 0.06) * (1.0 - l) + vec3f(0.04, 0.02, -0.02) * l;
    return vec4f(clamp(mix(c, tape, min(amount, 1.0)), vec3f(0.0), vec3f(1.0)), 1.0);"""
