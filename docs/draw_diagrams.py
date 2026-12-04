#!/usr/bin/env python3
"""Draws the pinout, the wiring diagrams and the benchmark chart in docs/images.   python docs/draw_diagrams.py

The pins must match components/mic_board, individual_tests/*/main/main.c and the Kconfig defaults of the firmware.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "images"
INK, SOFT, LINE, PAPER, PCB = "#1d2521", "#56615a", "#c9cfca", "#ffffff", "#1f3d36"
V33, GND, CLK, DAT, WS, LED = "#d0342c", "#2b2b2b", "#1f6fd1", "#15803d", "#b45309", "#7c3aed"
LEFT = "3V3 3V3 RST 4 5 6 7 15 16 17 18 8 3 46 9 10 11 12 13 14 5V G".split()
RIGHT = "G TX RX 1 2 42 41 40 39 38 37 36 35 0 45 48 47 21 20 19 G G".split()
PITCH, BW = 23, 210


class Svg:
    def __init__(self, w, h, title):
        self.w, self.h, self.o = w, h, []
        self.title = title

    def add(self, s):
        self.o.append(s)

    def rect(self, x, y, w, h, fill, stroke="none", r=6, sw=1.5):
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def text(self, x, y, s, size=13, fill=INK, anchor="start", weight=400):
        s = str(s).replace("&", "&amp;").replace("<", "&lt;")
        self.add(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" font-weight="{weight}">{s}</text>')

    def wire(self, pts, color):
        p = " ".join(f"{x},{y}" for x, y in pts)
        self.add(f'<polyline points="{p}" fill="none" stroke="{PAPER}" stroke-width="8"/>')
        self.add(f'<polyline points="{p}" fill="none" stroke="{color}" stroke-width="3" stroke-linejoin="round"/>')

    def dot(self, x, y, color, r=5):
        self.add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}"/>')

    def save(self, name):
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}" role="img" '
                f'aria-label="{self.title}" font-family="Helvetica, Arial, sans-serif"><title>{self.title}</title>')
        body = f'<rect width="{self.w}" height="{self.h}" rx="10" fill="{PAPER}" stroke="{LINE}"/>' + "".join(self.o)
        (OUT / name).write_text(head + body + "</svg>\n")


def pin_y(top, i):
    return top + 34 + i * PITCH


def board(s, x, top, used):
    """The development board seen from above, antenna up. used: {("L" or "R", pin index): colour}"""
    h = 34 * 2 + 21 * PITCH
    s.rect(x, top, BW, h, PCB, r=10)
    s.rect(x + 55, top - 16, 100, 22, "#d9d4c3", r=3)                       # antenna
    s.rect(x + 55, top + 6, 100, 150, "#c4c9c6", r=3)
    s.text(x + 105, top + 70, "ESP32-S3", 14, INK, "middle", 700)
    s.text(x + 105, top + 88, "WROOM-1", 12, INK, "middle")
    s.text(x + 105, top + 104, "N16R8", 12, INK, "middle")
    s.rect(x + 89, top + 300, 32, 32, "#f4f4f4", r=4)
    s.text(x + 105, top + 292, "RGB LED", 11, "#e7eeea", "middle")
    s.dot(x + 105, top + 316, LED, 8)
    s.rect(x + 80, top + h - 26, 50, 36, "#b9c0ba", r=6)
    s.text(x + 105, top + h - 34, "USB-C", 11, "#e7eeea", "middle")
    for side, names in (("L", LEFT), ("R", RIGHT)):
        for i, n in enumerate(names):
            px, y = (x, pin_y(top, i)) if side == "L" else (x + BW, pin_y(top, i))
            c = used.get((side, i))
            s.add(f'<circle cx="{px}" cy="{y}" r="7" fill="{c or "#e9ece9"}" stroke="{PAPER}" stroke-width="2"/>')
            s.text(px + (14 if side == "L" else -14), y + 4.5, n, 12.5, "#ffffff" if c else "#9fb4ac", "start" if side == "L" else "end", 700 if c else 400)
    return h


def mic(s, x, y, name, sub, pins, gap=32, w=190, cap=None):
    """pins: [(number, name, colour)] from top to bottom. -> y of every pin"""
    h = 66 + gap * len(pins)
    s.rect(x, y, w, h, "#f6f8f6", "#7d8a82")
    s.text(x + w / 2, y + 24, name, 16, INK, "middle", 700)
    s.text(x + w / 2, y + 42, sub, 12, SOFT, "middle")
    ys = [y + 74 + gap * i for i in range(len(pins))]
    for (num, label, c), py in zip(pins, ys):
        s.rect(x + w - 92, py - 11, 92, 22, c, r=4)
        s.text(x + w - 84, py + 4.5, label, 12.5, "#ffffff", "start", 700)
        if num:
            s.text(x + w - 100, py + 4.5, num, 12, SOFT, "end")
    if cap:
        a, b, cx = ys[0], ys[-1], x - 26
        m = (a + b) / 2
        s.add(f'<path d="M{x} {a}H{cx}V{m - 5}M{cx} {m + 5}V{b}H{x}" fill="none" stroke="{SOFT}" stroke-width="2"/>')
        s.add(f'<path d="M{cx - 12} {m - 5}h24M{cx - 12} {m + 5}h24" stroke="{INK}" stroke-width="3"/>')
        s.text(cx - 18, m + 4.5, cap, 12, INK, "end", 700)
    return ys


def legend(s, x, y, items):
    for label, c in items:
        s.rect(x, y - 10, 20, 6, c, r=3)
        s.text(x + 27, y - 2, label, 12.5, SOFT)
        x += 48 + 7.2 * len(label)


def single(name, sub, pins, wires, file, cap, notes):
    """wires: {mic pin index: (board pin index, colour)}; the rest goes to GND"""
    s = Svg(900, 640, f"{name} wired to the ESP32-S3")
    s.text(30, 38, f"{name} to ESP32-S3", 20, INK, "start", 700)
    top, bx, mx, my = 70, 600, 110, 150
    used = {("L", b): c for b, c in wires.values()}
    used[("L", 21)] = GND
    ys = mic(s, mx, my, name, sub, pins, cap=cap)
    edge, rail = mx + 190, 355
    grounds = [i for i in range(len(pins)) if i not in wires]
    lanes = {}
    for k, i in enumerate(sorted(wires)):
        lanes[i] = 400 + 28 * k
    for i, (b, c) in wires.items():
        s.wire([(edge, ys[i]), (lanes[i], ys[i]), (lanes[i], pin_y(top, b)), (bx, pin_y(top, b))], c)
    for i in grounds:
        s.wire([(edge, ys[i]), (rail, ys[i])], GND)
    s.wire([(rail, ys[grounds[0]]), (rail, pin_y(top, 21)), (bx, pin_y(top, 21))], GND)
    for i in grounds:
        s.dot(rail, ys[i], GND)
    board(s, bx, top, used)
    for k, n in enumerate(notes):
        s.text(30, 452 + 20 * k, n, 13, SOFT)
    legend(s, 30, 616, [("3.3 V", V33), ("Ground", GND), ("Clock", CLK), ("Data", DAT)] + ([("Word select", WS)] if len(wires) == 4 else []))
    s.save(file)


def three_mics():
    s = Svg(940, 880, "IM69D128S, SPC18P8LM4H and INMP441 wired to one ESP32-S3")
    s.text(30, 38, "Three microphones on one ESP32-S3", 20, INK, "start", 700)
    top, bx, mx = 150, 640, 110
    a = mic(s, mx, 66, "IM69D128S", "PDM, microphone 1 (blue LED)",
            [("1", "VDD", V33), ("2", "CLOCK", CLK), ("3", "DATA", DAT), ("4", "LR", GND), ("5", "GND", GND)], gap=28, cap="1 µF")
    c = mic(s, mx, 298, "SPC18P8LM4H", "PDM, microphone 3 (yellow LED)",
            [("1", "Vdd", V33), ("4", "CLOCK", CLK), ("5", "DATA", DAT), ("2", "SELECT", GND), ("3", "GROUND", GND)], gap=28, cap="0.1 µF")
    b = mic(s, mx, 530, "INMP441 module", "I2S, microphone 2 (green LED)",
            [("", "VDD", V33), ("", "SCK", CLK), ("", "WS", WS), ("", "SD", DAT), ("", "L/R", GND), ("", "GND", GND)], gap=28)
    edge, v, g, k = mx + 190, 335, 365, 405
    power, ground, clock = (a[0], c[0], b[0]), (*a[3:], *c[3:], *b[4:]), (a[1], c[1])
    s.wire([(v, b[0]), (v, pin_y(top, 0)), (bx, pin_y(top, 0))], V33)
    s.wire([(v, a[0]), (v, pin_y(top, 0))], V33)
    s.wire([(g, a[3]), (g, b[5])], GND)
    s.wire([(g, pin_y(top, 21)), (bx, pin_y(top, 21))], GND)
    s.wire([(k, a[1]), (k, c[1])], CLK)
    s.wire([(k, pin_y(top, 3)), (bx, pin_y(top, 3))], CLK)
    for ys, x, color in ((power, v, V33), (ground, g, GND), (clock, k, CLK)):
        for y in ys:
            s.wire([(edge, y), (x, y)], color)
    for y, pin, lane, color in ((a[2], 4, 440, DAT), (c[2], 5, 470, DAT), (b[1], 7, 510, CLK), (b[2], 8, 540, WS), (b[3], 9, 570, DAT)):
        s.wire([(edge, y), (lane, y), (lane, pin_y(top, pin)), (bx, pin_y(top, pin))], color)
    for ys, x, color in (((*power, pin_y(top, 0)), v, V33), ((*ground, pin_y(top, 21)), g, GND), ((*clock, pin_y(top, 3)), k, CLK)):
        for y in ys:
            s.dot(x, y, color)
    board(s, bx, top, {("L", 0): V33, ("L", 3): CLK, ("L", 4): DAT, ("L", 5): DAT, ("L", 7): CLK, ("L", 8): WS, ("L", 9): DAT, ("L", 21): GND})
    s.text(30, 824, "A dot is a connection. Lines that cross without a dot are not connected.", 13, SOFT)
    legend(s, 30, 858, [("3.3 V", V33), ("Ground", GND), ("Clock", CLK), ("Data", DAT), ("Word select", WS)])
    s.save("wiring-three-mics.svg")


def pinout():
    s = Svg(940, 700, "Pins of the ESP32-S3 board used in this project")
    s.text(30, 38, "ESP32-S3-DEV-KIT-N16R8: pins used in this project", 20, INK, "start", 700)
    top, bx = 80, 365
    L = {0: (V33, "3.3 V for the microphones"), 3: (CLK, "GPIO4   PDM CLOCK, shared"), 4: (DAT, "GPIO5   PDM DATA"),
         5: (DAT, "GPIO6   PDM DATA of the SPC18P8LM4H"),
         7: (CLK, "GPIO15   I2S SCK"), 8: (WS, "GPIO16   I2S WS"), 9: (DAT, "GPIO17   I2S SD"), 21: (GND, "Ground, also for the select pins")}
    R = {1: (SOFT, "GPIO43, 44   USB serial: live audio, flashing"), 9: (LED, "GPIO38   RGB status LED (on the board)"),
         11: (SOFT, "GPIO35, 36, 37   used by the PSRAM: do not connect"), 18: (SOFT, "GPIO19, 20   native USB: the USB drive")}
    used = {("L", i): c for i, (c, _) in L.items()} | {("R", i): SOFT for i in (1, 2, 10, 11, 12, 18, 19)} | {("R", 9): LED}
    for i, (c, t) in L.items():
        y = pin_y(top, i)
        s.add(f'<path d="M{bx - 30} {y}H{bx}" stroke="{c}" stroke-width="3"/>')
        s.text(bx - 38, y + 4.5, t, 13.5, INK, "end", 700)
    for i, (c, t) in R.items():
        y = pin_y(top, i) + (PITCH / 2 if i in (1, 18) else 0)
        a, b = {1: (1, 2), 9: (9, 9), 11: (10, 12), 18: (18, 19)}[i]
        s.add(f'<path d="M{bx + BW + 14} {pin_y(top, a)}V{pin_y(top, b)}M{bx + BW + (14 if a != b else 0)} {y}h{16 if a != b else 30}" stroke="{c}" stroke-width="3" fill="none"/>')
        s.text(bx + BW + 38, y + 4.5, t, 12.5, INK, "start", 700 if c == LED else 400)
    board(s, bx, top, used)
    s.text(30, 680, "Seen from above, antenna at the top, not to scale. The header order is the same as on the ESP32-S3-DevKitC-1.", 13, SOFT)
    s.save("pinout-board.svg")


def chart():
    data = json.loads((HERE.parent / "benchmark" / "results" / "mic_benchmark.json").read_text())
    mics, color = ["INMP441", "IM69D128S"], {"INMP441": "#2a78d6", "IM69D128S": "#eb6834"}
    conds = [("quiet", "Normal room"), ("kitchen", "Room + kitchen noise")]
    s = Svg(760, 380, "Orders understood exactly, out of 30")
    s.text(30, 36, "Orders understood exactly, out of 30", 18, INK, "start", 700)
    x = 30
    for m in mics:
        s.rect(x, 54, 12, 12, color[m], r=3)
        s.text(x + 19, 64.5, m, 13)
        x += 40 + 9 * len(m)
    base, top = 320, 96
    for v in (0, 10, 20, 30):
        y = base - (base - top) * v / 30
        s.add(f'<path d="M64 {y}H730" stroke="{"#8d9690" if v == 0 else "#e6e9e6"}"/>')
        s.text(54, y + 4.5, v, 12, SOFT, "end")
    for c, (key, label) in enumerate(conds):
        cx = 64 + 666 * (c + 0.5) / 2
        for k, m in enumerate(mics):
            n = sum(r[key]["filters"]["off"]["exact"] for r in data.values() if r["mic"] == m)
            h, bx = (base - top) * n / 30, cx - 59 + k * 62
            s.add(f'<path d="M{bx} {base}V{base - h + 4}q0 -4 4 -4h48q4 0 4 4V{base}z" fill="{color[m]}"/>')
            s.text(bx + 28, base - h - 8, n, 15, INK, "middle", 700)
        s.text(cx, base + 24, label, 13.5, INK, "middle")
    s.text(30, 366, "Offline English recognition, computer voice from a loudspeaker. A gap of 4 or 5 orders can be chance.", 12, SOFT)
    s.save("benchmark.svg")


def main():
    OUT.mkdir(exist_ok=True)
    pinout()
    single("SPC18P8LM4H", "Syntiant, PDM", [("1", "Vdd", V33), ("4", "CLOCK", CLK), ("5", "DATA", DAT), ("2", "SELECT", GND), ("3", "GROUND", GND)],
           {0: (0, V33), 1: (3, CLK), 2: (4, DAT)}, "wiring-spc18p8lm4h.svg", "0.1 µF",
           ["SELECT to ground = left channel.", "Put the capacitor as close to the", "microphone as possible."])
    single("IM69D128S", "Infineon, PDM", [("1", "VDD", V33), ("2", "CLOCK", CLK), ("3", "DATA", DAT), ("4", "LR", GND), ("5", "GND", GND)],
           {0: (0, V33), 1: (3, CLK), 2: (4, DAT)}, "wiring-im69d128s.svg", "1 µF",
           ["LR select to ground = left channel.", "Put the capacitor as close to the", "microphone as possible."])
    single("INMP441 module", "TDK InvenSense, I2S", [("", "VDD", V33), ("", "SCK", CLK), ("", "WS", WS), ("", "SD", DAT), ("", "L/R", GND), ("", "GND", GND)],
           {0: (0, V33), 1: (7, CLK), 2: (8, WS), 3: (9, DAT)}, "wiring-inmp441.svg", None,
           ["L/R to ground = left channel.", "Use 3.3 V, never 5 V."])
    three_mics()
    chart()


if __name__ == "__main__":
    main()
