"""Wet paint that you push around with your hands. Try it on a friend.

  move       drag the paint along
  closer     drag more of it at once
  pinch      let ink drip from your fingers, in rings that spread
  c          other inks

Take your hands away and the paint slowly settles. Try `uv run vjam hands` first, to check
that the camera can see you.
"""
from vjam import *


def drag(paint, hand):
    """The paint after a hand has moved through it. Red and green hold how far it has come,
    and blue counts the drips."""
    x = hand.x * 1.78  # 1.78 is 16:9
    y = hand.y
    grip = hand.near.range(40, 10)
    drip = hand.pinch
    return paint.shader("""
        let d = p - vec2f(x, y);
        let near = seen * exp(-dot(d, d) * grip);
        let source = p - near * (vec2f(dx, dy) + d * drip * 0.04);
        let inside = clamp(source, vec2f(-1.77, -0.99), vec2f(1.77, 0.99));
        return A(inside) + vec4f(source - p, near * near * drip * 0.03, 0.0);""",
        x=x, y=y, dx=x - x.smooth(0.024), dy=y - y.smooth(0.024),
        grip=grip, drip=drip, seen=hand.seen)


paint = feedback(solid(0), lambda last: drag(drag(last, hand("left")), hand("right")) * 0.998,
                 blend="none")

# Every pixel gets the ink of the place its paint came from, so it never blurs.
inks = paint.shader("""
    let home = p + A(p).xy;
    let v = home.y * 8.0 + noise3(vec3f(home * 1.3, time)) * 9.0 + A(p).z * 8.0;
    let band = v - floor(v / 8.0) * 8.0; let s = fwidth(v) + 0.02;
    var c = vec3f(0.96, 0.90, 0.78);
    c = mix(c, vec3f(0.55, 0.07, 0.13), smoothstep(0.9 - s, 0.9 + s, band));
    c = mix(c, vec3f(0.93, 0.62, 0.16), smoothstep(3.1 - s, 3.1 + s, band));
    c = mix(c, vec3f(0.05, 0.20, 0.27), smoothstep(3.7 - s, 3.7 + s, band));
    c = mix(c, vec3f(0.96, 0.90, 0.78), smoothstep(5.9 - s, 5.9 + s, band));
    c = mix(c, vec3f(0.12, 0.45, 0.44), smoothstep(6.3 - s, 6.3 + s, band));
    c = mix(c, vec3f(0.96, 0.90, 0.78), smoothstep(8.0 - s, 8.0, band));
    return vec4f(c, 1.0);""", time=t * 0.03)

out(inks.hue(key("c").toggle().smooth(0.3) * 0.45))
