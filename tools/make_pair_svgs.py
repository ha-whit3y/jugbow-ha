#!/usr/bin/env python3
# =============================================================================
#  make_pair_svgs.py - draws the looping "how to get into pairing mode"
#  animations, one self-contained SVG per collar model.
#
#  Plain SVG + CSS keyframes: no scripts and no outside files, so they also run
#  inside an <img> (the Home Assistant form shows them that way).
#  Each collar is a simplified drawing of that model: rough outline, and the
#  power button and light where the maker's manual shows them. No logos.
#    DT-61   button on the long edge, light bar on the front
#    880     button on the back between the prongs, light on the rim below it
#    OT9     button on the back above a prong, light window on the front
#  Holds play in REAL TIME: 3 seconds on screen is 3 seconds on the collar.
# =============================================================================
import math, pathlib

GREEN, RED, OFF = "#3ddc84", "#ff5252", "#3a444d"
TAP = (396, 174)                           # where the finger presses Pair


class Anim:
    """Collects keyframes; every track loops over the same `total` seconds."""
    def __init__(self, total): self.total, self.css, self.n = total, [], 0

    def track(self, points, ease="linear"):
        """points = [(second, "css"), ...] -> class name"""
        self.n += 1
        name = f"a{self.n}"
        frames = "".join(f"{100*t/self.total:.2f}%{{{css}}}" for t, css in points)
        self.css.append(f"@keyframes {name}{{{frames}}}"
                        f".{name}{{animation:{name} {self.total}s {ease} infinite}}")
        return name

    def shown(self, *spans):
        """Visible only during these (start, end) spans, with a hard cut."""
        pts = [(0, f"opacity:{int(any(a <= 0 < b for a, b in spans))}")]
        for a, b in sorted(spans):
            if a > 0: pts += [(a - .01, "opacity:0"), (a, "opacity:1")]
            if b < self.total: pts += [(b - .01, "opacity:1"), (b, "opacity:0")]
        end = any(b >= self.total for a, b in spans)
        return self.track(pts + [(self.total, f"opacity:{int(end)}")])


INK, CASE, FACE, DARK = "#8d9bab", "#465163", "#56637a", "#2a323d"     # outline, body, faces, holes


def power(x, y, k=1.0, colour="#eef3f7"):
    """The power symbol, centred on x, y."""
    return (f'<path transform="translate({x} {y}) scale({k})" d="M0-8V1M-5.5-5a8 8 0 1 0 11 0" fill="none" '
            f'stroke="{colour}" stroke-width="2.6" stroke-linecap="round"/>')


def strap(x0, x1, y0, y1, stripe=None):
    """A piece of webbing with stitching (and a coloured stripe)."""
    h, m = y1 - y0, ""
    if stripe:
        m = f'<rect x="{x0}" y="{y0+h*.32:.0f}" width="{x1-x0}" height="{h*.36:.0f}" fill="{stripe}"/>'
    return (f'<rect x="{x0}" y="{y0}" width="{x1-x0}" height="{h}" fill="#0e1318"/>{m}'
            f'<path d="M{x0} {y0+5}H{x1}M{x0} {y1-5}H{x1}" stroke="#c9d2da" stroke-width="1.6" stroke-dasharray="5 4"/>')


def label(x, y, text, anchor="start"):
    return f'<text x="{x}" y="{y}" font-size="13" fill="#b8c4ce" text-anchor="{anchor}">{text}</text>'


def dt61():
    front = ('<g transform="translate(20 16)">'
             f'<rect y="14" width="150" height="58" rx="16" fill="{DARK}" stroke="{INK}" stroke-width="2"/>'
             f'<path d="M34 3H116L134 20V66L116 83H34L16 66V20Z" fill="{CASE}" stroke="{INK}" stroke-width="2" stroke-linejoin="round"/>'
             f'<path d="M50 20H100L108 30V58L100 68H50L42 58V30Z" fill="{FACE}"/>'
             f'<path d="M50 28H100M50 36H100M50 44H100M50 52H100M50 60H100" stroke="{CASE}" stroke-width="2.5"/></g>')
    edge = ('<g fill="#c3ccd5" stroke="#7b8896" stroke-width="1.5"><rect x="119" y="226" width="16" height="26" rx="4"/><rect x="205" y="226" width="16" height="26" rx="4"/></g>'
            f'<g stroke="{INK}" stroke-width="2" stroke-linejoin="round"><path d="M98 210H242L226 227H114Z" fill="{DARK}"/>'
            f'<path d="M122 142L134 132H206L218 142Z" fill="{DARK}"/>'
            f'<path d="M84 194V160L122 142H218L256 160V194Z" fill="{CASE}"/><rect x="66" y="194" width="208" height="16" rx="4" fill="{FACE}"/></g>'
            '<g fill="#dfe6ec"><circle cx="190" cy="174" r="2.6"/><circle cx="201" cy="174" r="2.6"/><circle cx="212" cy="174" r="2.6"/><circle cx="223" cy="174" r="2.6"/></g>')
    return dict(btn=(140, 174), ring=27, art=front + edge + label(178, 96, "Front") + label(20, 128, "Side"),
                button=lambda c: f'<rect x="120" y="163" width="40" height="22" rx="8" fill="{c}" stroke="{INK}" stroke-width="1.5"/>' + power(140, 176, .9),
                led=lambda c, e=0: f'<rect x="{56-e}" y="{24-e}" width="{34+2*e}" height="{7+2*e}" rx="{3.5+e}" fill="{c}"/>')


def s880():
    art = (strap(8, 62, 134, 190, "#8fd400") + strap(278, 332, 134, 190, "#8fd400") +
           f'<g fill="none" stroke="{INK}" stroke-width="2"><rect x="57" y="116" width="226" height="92" rx="14" fill="{DARK}"/></g>'
           f'<rect x="66" y="130" width="11" height="64" rx="5" fill="#0e1318"/><rect x="263" y="130" width="11" height="64" rx="5" fill="#0e1318"/>'
           f'<path d="M104 92H236L256 110V222L236 240H104L84 222V110Z" fill="{DARK}" stroke="{INK}" stroke-width="2" stroke-linejoin="round"/>'
           f'<path d="M106 106H234L243 116V196L234 206H106L97 196V116Z" fill="{FACE}"/>'
           '<g stroke="#10151a" stroke-width="2"><circle cx="122" cy="156" r="21" fill="#1a2027"/><circle cx="218" cy="156" r="21" fill="#1a2027"/></g>'
           '<g fill="#3d4856"><circle cx="122" cy="156" r="10"/><circle cx="218" cy="156" r="10"/></g>'
           '<rect x="156" y="164" width="28" height="34" rx="8" fill="#1a2027"/><rect x="163" y="172" width="14" height="18" rx="5" fill="#3d4856"/>')
    return dict(btn=(170, 136), ring=26, art=art + label(20, 30, "Back, with the prongs"),
                button=lambda c: f'<rect x="154" y="120" width="32" height="32" rx="8" fill="{c}" stroke="{INK}" stroke-width="1.5"/>' + power(170, 138),
                led=lambda c, e=0: f'<circle cx="170" cy="223" r="{6.5+e}" fill="{c}"/>')


def ot9():
    octagon = "M{0} {1}H{2}L{3} {4}V{5}L{2} {6}H{0}L{7} {5}V{4}Z"
    front = ('<g transform="translate(20 16)">'
             f'<rect y="14" width="150" height="58" rx="12" fill="{DARK}" stroke="{INK}" stroke-width="2"/>'
             f'<path d="{octagon.format(34, 3, 116, 134, 20, 66, 83, 16)}" fill="{CASE}" stroke="{INK}" stroke-width="2" stroke-linejoin="round"/>'
             '<path d="M40 16H110L120 26V60L110 70H40L30 60V26Z" fill="#0e1318"/>'
             '<path d="M88 27h10v10h-10zv20h10v-10M104 27h10v10h-10zv20h10v-10" fill="none" stroke="#6b5a24" stroke-width="2.5"/>'
             '<g opacity=".55"><circle cx="48" cy="58" r="4" fill="#3ddc84"/><circle cx="60" cy="50" r="4" fill="#ffc857"/><circle cx="72" cy="58" r="4" fill="#ff5252"/></g></g>')
    back = (strap(8, 54, 156, 208) + strap(286, 332, 156, 208) +
            f'<rect x="49" y="136" width="242" height="92" rx="12" fill="{DARK}" stroke="{INK}" stroke-width="2"/>'
            '<rect x="58" y="150" width="10" height="64" rx="5" fill="#0e1318"/><rect x="272" y="150" width="10" height="64" rx="5" fill="#0e1318"/>'
            f'<path d="{octagon.format(102, 121, 238, 258, 139, 225, 243, 82)}" fill="{CASE}" stroke="{INK}" stroke-width="2" stroke-linejoin="round"/>'
            '<g fill="#8d9bab"><circle cx="99" cy="141" r="4.5"/><circle cx="241" cy="141" r="4.5"/><circle cx="99" cy="223" r="4.5"/><circle cx="241" cy="223" r="4.5"/></g>'
            f'<rect x="162" y="130" width="66" height="34" rx="4" fill="{FACE}"/>'
            '<g fill="#c3ccd5" stroke="#1a2027" stroke-width="5"><circle cx="118" cy="190" r="12"/><circle cx="222" cy="190" r="12"/></g>'
            '<circle cx="164" cy="186" r="15" fill="#1a2027"/><g fill="#8d9bab"><circle cx="164" cy="186" r="2"/><circle cx="164" cy="178" r="2"/><circle cx="164" cy="194" r="2"/><circle cx="157" cy="182" r="2"/><circle cx="171" cy="182" r="2"/><circle cx="157" cy="190" r="2"/><circle cx="171" cy="190" r="2"/></g>'
            '<rect x="150" y="209" width="72" height="22" rx="9" fill="#1a2027"/><circle cx="208" cy="220" r="5" fill="#465163"/>')
    return dict(btn=(128, 153), ring=23, art=front + back + label(178, 96, "Front") + label(20, 128, "Back"),
                button=lambda c: f'<circle cx="128" cy="153" r="15" fill="{c}" stroke="{INK}" stroke-width="1.5"/>' + power(128, 155, .9),
                led=lambda c, e=0: f'<rect x="{57-e}" y="{39-e}" width="{34+2*e}" height="{13+2*e}" rx="{2+e}" fill="{c}"/>')


def blink(a, b, period):
    """Half-on, half-off spans between a and b."""
    out, t = [], a
    while t < b - .01:
        out.append((t, min(t + period / 2, b))); t += period
    return out


def build(title, collar, total, presses, lights, beeps, captions, window, tap, buzz):
    """presses=[(start,end,is_hold)], lights=[(colour,[spans])], captions=[(start,end,line1,line2)]"""
    A, s = Anim(total), []
    BTN, n_taps = collar["btn"], sum(not h for *_, h in presses)
    # --- finger: waits beside the collar, presses, then taps Pair on the phone
    def pos(p, lift): return f"transform:translate({p[0]+lift}px,{p[1]+lift*1.3:.0f}px)"
    pts = [(0, pos(BTN, 34))]
    for a, b, _ in presses:
        pts += [(a - .18, pos(BTN, 26 if len(presses) > 2 else 34)), (a, pos(BTN, 0)),
                (b, pos(BTN, 0)), (b + .18, pos(BTN, 26 if len(presses) > 2 else 34))]
    pts += [(tap - 1.0, pos(BTN, 34)), (tap - .3, pos(TAP, 26)), (tap, pos(TAP, 0)),
            (tap + .35, pos(TAP, 0)), (tap + .7, pos(TAP, 30)), (total - .5, pos(TAP, 30)), (total, pos(BTN, 34))]
    finger = A.track(pts, "ease-in-out")
    down = A.shown(*[(a, b) for a, b, _ in presses])
    # --- the collar shakes while it vibrates
    sh, k = [(0, "transform:translate(0,0)")], 0
    for a, b in buzz:
        t = a
        while t < b:
            sh.append((t, f"transform:translate({(-4, 4)[k % 2]}px,{(1, -1)[k % 2]}px)")); t += .07; k += 1
        sh.append((b, "transform:translate(0,0)"))
    shake = A.track(sh + [(total, "transform:translate(0,0)")])

    s.append('<rect width="480" height="344" rx="14" fill="#1b232b"/>')
    s.append(f'<g class="{shake}">')
    s.append(collar["art"])
    # light: dark lens, then one coloured layer per light pattern
    s.append(collar["led"](OFF))
    for colour, spans in lights:
        s.append(f'<g class="{A.shown(*spans)}" opacity="0"><g opacity=".3">{collar["led"](colour, 8)}</g>{collar["led"](colour)}</g>')
    # power button + its pressed look
    s.append(collar["button"]("#2b343c") + f'<g class="{down}" opacity="0">{collar["button"]("#0b0f12")}</g>')
    # hold ring: fills in real time
    R = collar["ring"]; C = 2 * math.pi * R
    for a, b, hold in presses:
        if not hold: continue
        r = A.track([(0, f"stroke-dashoffset:{C:.1f}"), (a, f"stroke-dashoffset:{C:.1f}"),
                     (b, "stroke-dashoffset:0"), (total, "stroke-dashoffset:0")])
        s.append(f'<g class="{A.shown((a, b + .25))}" opacity="0"><circle cx="{BTN[0]}" cy="{BTN[1]}" r="{R}" fill="none" stroke="#48545f" stroke-width="5"/>'
                 f'<circle cx="{BTN[0]}" cy="{BTN[1]}" r="{R}" fill="none" stroke="#ffc857" stroke-width="5" stroke-dasharray="{C:.1f}" '
                 f'transform="rotate(-90 {BTN[0]} {BTN[1]})" class="{r}"/></g>')
    s.append('</g>')
    # vibration marks beside the collar
    s.append(f'<g class="{A.shown(*buzz)}" opacity="0" fill="none" stroke="#a78bfa" stroke-width="5" stroke-linecap="round">'
             '<path d="M44 158q-9 12 0 24M30 150q-14 20 0 40M296 158q9 12 0 24M310 150q14 20 0 40"/></g>')
    # seconds counter / press counter, in a badge at the top left
    def badge(a, b, text):
        s.append(f'<g class="{A.shown((a, b))}" opacity="0"><rect x="188" y="16" width="66" height="36" rx="18" fill="#ffc857"/>'
                 f'<text x="221" y="40" text-anchor="middle" font-size="18" font-weight="700" fill="#2b2207">{text}</text></g>')
    taps = 0
    for a, b, hold in presses:
        if hold:
            n = round(b - a + .01) if (b - a) % 1 < .01 else math.ceil(b - a)
            for i in range(n):
                badge(a + i, min(a + i + 1, b) + (.25 if i == n - 1 else 0), f"{i+1} s")
        else:
            taps += 1; badge(a, b + .28, f"{taps} / {n_taps}" if n_taps > 1 else "Press")
    for a, b in beeps:
        s.append(f'<g class="{A.shown((a, b))}" opacity="0"><rect x="262" y="18" width="74" height="32" rx="16" fill="#dfe6ec"/>'
                 '<path d="M278 50l-8 13 20-13Z" fill="#dfe6ec"/>'
                 '<text x="299" y="40" text-anchor="middle" font-size="16" font-weight="700" fill="#1b232b">Beep</text></g>')
    # phone with the Pair button
    s.append('<rect x="352" y="60" width="88" height="158" rx="13" fill="#0e1317" stroke="#56636f" stroke-width="3"/>'
             '<g fill="#3a444d"><rect x="365" y="80" width="62" height="7" rx="3"/><rect x="365" y="96" width="50" height="7" rx="3"/>'
             '<rect x="365" y="112" width="56" height="7" rx="3"/></g>'
             '<rect x="364" y="156" width="64" height="34" rx="9" fill="#7c5ce0"/>'
             f'<rect x="364" y="156" width="64" height="34" rx="9" fill="#c4b5fd" class="{A.shown((tap, tap+.4))}" opacity="0"/>'
             '<text x="396" y="179" text-anchor="middle" font-size="16" font-weight="700" fill="#fff">Pair</text>')
    # radio waves from the phone to the collar
    for i, d in enumerate(("M346 114q-8 14 0 28", "M338 108q-12 20 0 40", "M330 102q-16 26 0 52")):
        s.append(f'<path d="{d}" fill="none" stroke="#a78bfa" stroke-width="4" stroke-linecap="round" opacity="0" '
                 f'class="{A.shown(*[(tap+.2+i*.15+j*.7, tap+.65+i*.15+j*.7) for j in range(3)])}"/>')
    # time left in pairing mode (only where the manual gives one)
    if window:
        a, b = window
        w = A.track([(0, "transform:scaleX(1)"), (a, "transform:scaleX(1)"), (b, f"transform:scaleX({1-(b-a)/10:.2f})"), (total, "transform:scaleX(1)")])
        s.append(f'<g class="{A.shown((a, b))}" opacity="0"><text x="20" y="269" font-size="13" fill="#b8c4ce">10 seconds</text>'
                 '<rect x="98" y="260" width="144" height="8" rx="4" fill="#3a444d"/>'
                 f'<rect x="98" y="260" width="144" height="8" rx="4" fill="#ffc857" class="{w}" style="transform-origin:98px 0"/></g>')
    # finger, above the collar and phone, but under the captions
    s.append(f'<g class="{finger}" style="transform:translate({BTN[0]+34}px,{BTN[1]+44}px)"><g transform="rotate(-38)">'
             '<path d="M-12 8a12 12 0 0 1 24 0V46q16-2 22 8l4 40H-22L-26 62q0-10 14-8Z" fill="#f2c09a" stroke="#a86e45" stroke-width="2"/>'
             '<path d="M-7 6a7 7 0 0 1 14 0v5H-7Z" fill="#fbe3d1"/></g></g>')
    # captions; the last-but-one is what a still picture shows
    s.append('<rect y="282" width="480" height="62" fill="#10161b"/><path d="M0 282H480" stroke="#303b45"/>')
    for i, (a, b, l1, l2) in enumerate(captions):
        s.append(f'<g class="{A.shown((a, b))}" opacity="{int(i == len(captions)-2)}"><circle cx="34" cy="313" r="16" fill="#7c5ce0"/>'
                 f'<text x="34" y="319" text-anchor="middle" font-size="17" font-weight="700" fill="#fff">{i+1}</text>'
                 f'<text x="62" y="308" font-size="17" font-weight="700" fill="#fff">{l1}</text>'
                 f'<text x="62" y="329" font-size="14" fill="#b8c4ce">{l2}</text></g>')
    css = "text{font-family:Roboto,'Segoe UI',Helvetica,Arial,sans-serif}" + "".join(A.css) + \
          "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="480" height="344" viewBox="0 0 480 344" role="img"><title>{title}</title>'
            f'<defs><clipPath id="c"><rect width="480" height="344" rx="14"/></clipPath></defs><style>{css}</style><g clip-path="url(#c)">{"".join(s)}</g></svg>')


OUT = {
 # Off (3 s, red) -> hold 6 s -> green blinks quickly -> Pair
 "dt612": build("Pairing mode, DT-61(2/3)", dt61(), 19,
    presses=[(1, 4, True), (6, 12, True)],
    lights=[(RED, blink(3.3, 4.9, .4)), (GREEN, blink(11.7, 15.6, .25))],
    beeps=[], window=None, tap=14.6, buzz=[(15.6, 17.8)],
    captions=[(0, 5.2, "Hold the power button 3 seconds", "The light goes red: the collar is off"),
              (5.2, 12.3, "Hold it again, for 6 seconds", "Until the green light blinks quickly"),
              (12.3, 15.6, "Press Pair", "While the green light blinks quickly"),
              (15.6, 19, "The collar vibrates", "It is paired")]),
 # One press (on) -> hold 2-3 s until beep + fast flashing -> Pair within 10 s
 "caixianlin880": build("Pairing mode, SLOPEHILL 880", s880(), 15,
    presses=[(1, 1.4, False), (4, 7, True)],
    lights=[(GREEN, [(1.3, 2.3)] + blink(6.8, 11.3, .25))],
    beeps=[(6.8, 7.8)], window=(7.1, 11.3), tap=10.2, buzz=[(11.3, 13.5)],
    captions=[(0, 3.3, "Press the power button to turn it on", "Skip this if it is on already"),
              (3.3, 7.7, "Hold the power button 2 to 3 seconds", "Until it beeps and the light flashes quickly"),
              (7.7, 11.3, "Press Pair", "Within 10 seconds"),
              (11.3, 15, "The collar vibrates", "It is paired")]),
 # Hold 2 s (on: beep, vibrate, slow blinking) -> 3 presses -> beep, solid green -> Pair within 10 s
 "smartpet_ot9": build("Pairing mode, BLACKDOG OT9", ot9(), 17,
    presses=[(1, 3, True), (6.4, 6.7, False), (7.3, 7.6, False), (8.2, 8.5, False)],
    lights=[(GREEN, [(3, 3.3), (4.3, 4.6), (5.6, 5.9), (8.6, 13.3)])],
    beeps=[(3, 3.8), (8.6, 9.6)], window=(8.6, 13.3), tap=12.2, buzz=[(3, 3.8), (13.3, 15.5)],
    captions=[(0, 5.3, "Hold the power button 2 seconds", "It beeps and vibrates: the collar is on"),
              (5.3, 9.6, "Press the power button 3 times", "It beeps and the light turns solid green"),
              (9.6, 13.3, "Press Pair", "Within 10 seconds"),
              (13.3, 17, "The collar vibrates", "It is paired")]),
}
here = pathlib.Path(__file__).resolve().parent.parent / "custom_components/dog_collar_remote/frontend"
for k, v in OUT.items():
    (here / f"pair-{k}.svg").write_text(v)
    print(k, len(v))
