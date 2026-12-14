#!/usr/bin/env python3
"""Loaf Achieved: a flour-dusted robot's first sourdough.

Pure standard-library rasterizer: 2x supersampled RGB canvas, scanline-span
fills, box downscale, hand-rolled PNG encoder (zlib + struct).
"""
import math
import os
import random
import struct
import zlib

S = 2                      # supersample factor
W = 1024 * S
H = 1024 * S

# palette (r, g, b)
INK = (74, 44, 32)
WALL_TOP = (250, 231, 196)
WALL_BOT = (238, 192, 143)
SUN = (255, 243, 196)
SUN_DEEP = (255, 220, 140)
WOOD = (146, 90, 52)
WOOD_DARK = (110, 64, 38)
WOOD_LITE = (178, 118, 72)
TEAL = (38, 138, 138)
TEAL_DARK = (24, 102, 108)
TEAL_LITE = (110, 196, 190)
CREAM = (255, 248, 232)
CREAM_SHADE = (238, 220, 192)
CRUST = (196, 116, 44)
CRUST_DARK = (150, 78, 30)
CRUST_LITE = (232, 164, 84)
SCORE = (250, 224, 168)
PINK = (248, 150, 140)
DARK_EYE = (38, 30, 44)
MOUTH = (122, 42, 44)
TONGUE = (240, 120, 130)
FLOUR = (255, 255, 250)
FLOUR_SHADE = (232, 226, 214)
GOLD = (255, 196, 64)
RED = (205, 72, 58)
GREEN = (96, 150, 84)


class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)

    # -- low level span -------------------------------------------------
    def _span(self, y, x0, x1, col, alpha=255):
        if y < 0 or y >= H:
            return
        x0 = max(0, x0)
        x1 = min(W - 1, x1)
        if x1 < x0:
            return
        base = (y * W + x0) * 3
        n = x1 - x0 + 1
        if alpha >= 255:
            self.px[base:base + n * 3] = bytes(col) * n
        else:
            a = alpha / 255.0
            ia = 1.0 - a
            r, g, b = col
            px = self.px
            for i in range(base, base + n * 3, 3):
                px[i] = int(px[i] * ia + r * a)
                px[i + 1] = int(px[i + 1] * ia + g * a)
                px[i + 2] = int(px[i + 2] * ia + b * a)

    # -- primitives (coords in 1024-space) ------------------------------
    def vgrad(self, x, y, w, h, top, bot):
        x0, y0 = int(x * S), int(y * S)
        x1, y1 = int((x + w) * S) - 1, int((y + h) * S) - 1
        span = max(1, y1 - y0)
        for yy in range(max(0, y0), min(H, y1 + 1)):
            t = (yy - y0) / span
            col = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
            self._span(yy, x0, x1, col)

    def rect(self, x, y, w, h, col, alpha=255):
        x0, x1 = int(x * S), int((x + w) * S) - 1
        for yy in range(int(y * S), int((y + h) * S)):
            self._span(yy, x0, x1, col, alpha)

    def ellipse(self, cx, cy, rx, ry, col, alpha=255):
        cx, cy, rx, ry = cx * S, cy * S, rx * S, ry * S
        y0, y1 = int(cy - ry), int(cy + ry)
        for yy in range(y0, y1 + 1):
            t = (yy - cy) / ry
            if abs(t) > 1:
                continue
            dx = rx * math.sqrt(1.0 - t * t)
            self._span(yy, int(cx - dx), int(cx + dx), col, alpha)

    def circle(self, cx, cy, r, col, alpha=255):
        self.ellipse(cx, cy, r, r, col, alpha)

    def rrect(self, x, y, w, h, r, col, alpha=255):
        self.rect(x + r, y, w - 2 * r, h, col, alpha)
        self.rect(x, y + r, w, h - 2 * r, col, alpha)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.circle(cx, cy, r, col, alpha)

    def poly(self, pts, col, alpha=255):
        p = [(x * S, y * S) for x, y in pts]
        ys = [q[1] for q in p]
        y0, y1 = int(min(ys)), int(max(ys))
        n = len(p)
        for yy in range(y0, y1 + 1):
            xs = []
            for i in range(n):
                ax, ay = p[i]
                bx, by = p[(i + 1) % n]
                if ay == by:
                    continue
                if (ay <= yy < by) or (by <= yy < ay):
                    xs.append(ax + (yy - ay) * (bx - ax) / (by - ay))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(yy, int(xs[i]), int(xs[i + 1]), col, alpha)

    def line(self, x0, y0, x1, y1, width, col, alpha=255):
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width / 2, dx / length * width / 2
        self.poly([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
                   (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)], col, alpha)
        self.circle(x0, y0, width / 2, col, alpha)
        self.circle(x1, y1, width / 2, col, alpha)

    def polyline(self, pts, width, col, alpha=255):
        for a, b in zip(pts, pts[1:]):
            self.line(a[0], a[1], b[0], b[1], width, col, alpha)

    def arc_band(self, cx, cy, rx, ry, a0, a1, width, col, steps=28):
        pts = []
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        self.polyline(pts, width, col)

    def half_ellipse(self, cx, cy, rx, ry, col, flip=False):
        pts = []
        for i in range(33):
            a = math.pi * i / 32
            y = cy + (ry * math.sin(a) if not flip else -ry * math.sin(a))
            pts.append((cx - rx * math.cos(a), y))
        self.poly(pts, col)

    # -- outlined helpers -----------------------------------------------
    def o_ellipse(self, cx, cy, rx, ry, col, ow=5, outline=INK):
        self.ellipse(cx, cy, rx + ow, ry + ow, outline)
        self.ellipse(cx, cy, rx, ry, col)

    def o_rrect(self, x, y, w, h, r, col, ow=5, outline=INK):
        self.rrect(x - ow, y - ow, w + 2 * ow, h + 2 * ow, r + ow, outline)
        self.rrect(x, y, w, h, r, col)

    def o_poly(self, pts, col, ow=6, outline=INK):
        self.poly(pts, col)
        ring = pts + [pts[0]]
        self.polyline(ring, ow, outline)
        self.poly(pts, col)


def sparkle(c, cx, cy, r, col=GOLD):
    pts = [(cx, cy - r), (cx + r * 0.28, cy - r * 0.28), (cx + r, cy),
           (cx + r * 0.28, cy + r * 0.28), (cx, cy + r),
           (cx - r * 0.28, cy + r * 0.28), (cx - r, cy),
           (cx - r * 0.28, cy - r * 0.28)]
    c.poly(pts, col)


def puff(c, cx, cy, r, seed):
    rng = random.Random(seed)
    for _ in range(9):
        a = rng.uniform(0, math.tau)
        d = rng.uniform(0, r * 0.75)
        rr = rng.uniform(r * 0.35, r * 0.62)
        c.circle(cx + d * math.cos(a), cy + d * math.sin(a) * 0.7,
                 rr, FLOUR_SHADE)
    for _ in range(9):
        a = rng.uniform(0, math.tau)
        d = rng.uniform(0, r * 0.7)
        rr = rng.uniform(r * 0.32, r * 0.58)
        c.circle(cx + d * math.cos(a), cy + d * math.sin(a) * 0.7 - 4,
                 rr, FLOUR)


def jar(c, x, y, w, h, body, lid):
    c.o_rrect(x, y, w, h, 10, body, ow=4)
    c.rrect(x - 3, y - 14, w + 6, 18, 7, lid)
    c.rect(x + 8, y + 12, 9, h - 26, FLOUR, alpha=110)


def draw():
    c = Canvas()
    rng = random.Random(1214)

    # ===== kitchen backdrop =====
    c.vgrad(0, 0, 1024, 1024, WALL_TOP, WALL_BOT)
    # wall tiles hint (faint horizontal lines)
    for ty in range(120, 800, 86):
        c.rect(0, ty, 1024, 3, (255, 255, 255), alpha=46)

    # arched sunlit window framing the hero
    c.ellipse(512, 330, 272, 272, WOOD_DARK)
    c.rect(240, 330, 544, 478, WOOD_DARK)
    c.ellipse(512, 330, 248, 248, SUN)
    c.rect(264, 330, 496, 462, SUN)
    c.vgrad(264, 120, 496, 672, (255, 248, 214), SUN_DEEP)
    # sun disc + hills through window
    c.circle(650, 215, 62, (255, 214, 110))
    c.circle(650, 215, 46, (255, 228, 150))
    c.ellipse(350, 872, 310, 140, (205, 220, 164))
    c.ellipse(710, 890, 330, 150, (184, 208, 148))
    # window mullions
    c.rect(502, 92, 20, 700, WOOD_DARK)
    c.rect(264, 392, 496, 18, WOOD_DARK)
    # curtains
    for side, x0 in ((-1, 240), (1, 784)):
        pts = [(x0, 120), (x0 - side * 74, 150), (x0 - side * 58, 470),
               (x0 - side * 88, 560), (x0, 540)]
        c.o_poly(pts, TEAL, ow=5)
        for i in range(3):
            fx = x0 - side * (18 + i * 20)
            c.line(fx, 150, fx - side * 8, 520, 7, TEAL_DARK)
    c.rect(214, 104, 596, 16, WOOD_DARK)
    c.circle(214, 112, 15, GOLD)
    c.circle(810, 112, 15, GOLD)

    # side shelves with jars
    for sx in (36, 828):
        c.rect(sx, 452, 160, 16, WOOD)
        c.rect(sx, 452, 160, 5, WOOD_LITE)
        c.poly([(sx + 12, 468), (sx + 34, 468), (sx + 12, 502)], WOOD_DARK)
        c.poly([(sx + 148, 468), (sx + 126, 468), (sx + 148, 502)], WOOD_DARK)
    jar(c, 52, 382, 46, 70, (244, 196, 120), RED)
    jar(c, 110, 366, 52, 86, (206, 226, 200), TEAL_DARK)
    jar(c, 844, 374, 50, 78, (246, 214, 170), WOOD_DARK)
    jar(c, 906, 390, 44, 62, (238, 180, 160), RED)
    # hanging utensils, left rail
    c.rect(48, 196, 150, 10, WOOD_DARK)
    c.line(82, 206, 82, 268, 8, (120, 120, 128))
    c.o_ellipse(82, 296, 24, 32, (176, 182, 190), ow=4)
    c.line(140, 206, 140, 262, 8, WOOD)
    c.o_rrect(118, 262, 44, 58, 10, WOOD_LITE, ow=4)
    for gx in (130, 140, 150):
        c.line(gx, 272, gx, 310, 4, WOOD_DARK)
    # hanging pan, right
    c.rect(830, 196, 150, 10, WOOD_DARK)
    c.line(905, 206, 905, 248, 10, INK)
    c.o_ellipse(905, 306, 56, 56, (70, 76, 88), ow=5)
    c.circle(905, 306, 42, (96, 104, 120))
    c.ellipse(888, 288, 16, 10, (190, 200, 214))

    # bunting across the top corners
    for pts, cols in (
            ([(0, 30), (90, 66), (180, 84), (268, 70)],
             [RED, GOLD, TEAL_LITE]),
            ([(1024, 30), (934, 66), (844, 84), (756, 70)],
             [TEAL_LITE, GOLD, RED])):
        c.polyline(pts, 5, WOOD_DARK)
        for i, col in enumerate(cols):
            a, b = pts[i], pts[i + 1]
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            c.o_poly([a, b, (mx, my + 52)], col, ow=4)

    # ===== counter =====
    c.rect(0, 800, 1024, 224, WOOD)
    c.rect(0, 800, 1024, 26, WOOD_LITE)
    c.rect(0, 826, 1024, 6, WOOD_DARK)
    for px_ in (70, 300, 640, 860):
        c.rrect(px_, 862, 150, 128, 12, WOOD_DARK)
        c.rrect(px_ + 10, 872, 130, 108, 10, WOOD)
    for kx in (145, 375, 715, 935):
        c.circle(kx, 878, 9, GOLD)
    # checked cloth runner under robot
    c.rrect(322, 792, 380, 34, 10, RED)
    for i in range(9):
        c.rect(340 + i * 42, 792, 18, 34, CREAM, alpha=150)
    c.ellipse(512, 812, 210, 26, (90, 52, 30), alpha=90)  # soft shadow

    # flour sack (left, on counter)
    sack = [(104, 812), (96, 690), (128, 648), (218, 648), (248, 692),
             (242, 812)]
    c.o_poly(sack, (240, 222, 192), ow=6)
    c.poly([(96, 690), (248, 692), (240, 726), (104, 724)], CREAM_SHADE)
    c.ellipse(172, 652, 52, 20, FLOUR)
    c.circle(172, 752, 34, RED)
    c.circle(172, 752, 27, CREAM)
    for ang in (-0.5, 0.0, 0.5):  # wheat sprig on the label
        c.line(172, 772, 172 + 20 * math.sin(ang), 736, 5, CRUST)
        c.ellipse(172 + 22 * math.sin(ang), 734, 7, 12, CRUST_LITE)
    puff(c, 140, 632, 34, seed=7)

    # mixing bowl with dough (right, on counter)
    c.ellipse(852, 716, 88, 34, FLOUR)                 # dough mound
    c.ellipse(830, 706, 40, 22, FLOUR)
    bowl = [(762, 722), (942, 722), (916, 792), (880, 812), (824, 812),
            (788, 792)]
    c.o_poly(bowl, TEAL, ow=6)
    c.ellipse(852, 722, 90, 20, TEAL_DARK)
    c.ellipse(852, 718, 78, 15, FLOUR_SHADE)
    c.arc_band(852, 758, 62, 34, 0.25, math.pi - 0.25, 7, TEAL_LITE)
    c.line(912, 700, 968, 622, 15, WOOD)               # spoon handle
    c.o_ellipse(974, 610, 20, 28, WOOD_LITE, ow=4)
    # eggs + rolling pin
    for ex, ey in ((742, 788), (776, 796)):
        c.o_ellipse(ex, ey, 20, 25, (252, 240, 220), ow=4)
    c.line(262, 810, 372, 802, 26, WOOD_LITE)
    c.line(234, 812, 264, 810, 13, WOOD_DARK)
    c.line(368, 802, 398, 800, 13, WOOD_DARK)

    # ===== robot arms (behind loaf, in front of window) =====
    # left arm hoisting high, right arm straining lower under the sag
    c.polyline([(392, 612), (322, 470), (302, 300)], 44, INK)
    c.polyline([(392, 612), (322, 470), (302, 300)], 34, TEAL)
    c.polyline([(632, 612), (716, 540), (742, 452)], 44, INK)
    c.polyline([(632, 612), (716, 540), (742, 452)], 34, TEAL)
    # elbow joints
    c.o_ellipse(322, 470, 26, 26, GOLD, ow=5)
    c.o_ellipse(716, 540, 26, 26, GOLD, ow=5)
    # effort ticks near straining arm
    for tx, ty, ang in ((790, 500, -0.6), (806, 548, -0.2), (782, 592, 0.3)):
        c.line(tx, ty, tx + 34 * math.cos(ang), ty + 34 * math.sin(ang),
               8, RED)

    # ===== the lopsided sourdough =====
    # sagging right lobe first (hangs far below the loaf line)
    lobe = [(640, 188), (716, 196), (772, 252), (788, 330), (768, 410),
            (724, 452), (686, 430), (664, 348), (648, 262)]
    c.o_poly(lobe, CRUST, ow=7)
    c.ellipse(716, 322, 42, 96, CRUST_LITE)
    c.ellipse(700, 302, 24, 66, (240, 182, 102))
    # main loaf, tilted: proud high left end, round belly
    loaf = [(232, 252), (248, 204), (300, 164), (392, 138), (512, 128),
            (618, 140), (686, 176), (712, 224), (688, 268), (596, 298),
            (452, 308), (330, 300), (258, 282)]
    c.o_poly(loaf, CRUST, ow=7)
    c.ellipse(468, 206, 208, 70, CRUST_LITE)
    c.ellipse(450, 190, 172, 52, (240, 182, 102))
    c.ellipse(330, 256, 92, 38, CRUST_DARK, alpha=70)
    # scored slashes: diagonal leaf-cuts bursting open
    for sx, sy in ((338, 202), (462, 180), (580, 190)):
        c.polyline([(sx - 42, sy + 24), (sx - 8, sy - 2), (sx + 44, sy - 22)],
                   18, SCORE)
        c.polyline([(sx - 42, sy + 24), (sx - 8, sy - 2), (sx + 44, sy - 22)],
                   6, (255, 244, 210))
    # dough bridge over the seam so the sag reads as one loaf
    c.ellipse(676, 238, 52, 66, CRUST_LITE)
    c.ellipse(664, 222, 34, 44, (240, 182, 102))
    # score on the sagging lobe
    c.polyline([(692, 296), (726, 332), (714, 378)], 14, SCORE)
    # crust speckles
    for _ in range(90):
        a = rng.uniform(0, math.tau)
        d = math.sqrt(rng.uniform(0, 1))
        x = 470 + 225 * d * math.cos(a)
        y = 214 + 80 * d * math.sin(a)
        c.circle(x, y, rng.uniform(2.5, 5), CRUST_DARK, alpha=120)
    for _ in range(34):
        c.circle(rng.uniform(676, 762), rng.uniform(240, 416),
                 rng.uniform(2.5, 5), CRUST_DARK, alpha=120)

    # hands gripping: left under loaf, right cupping the sagging lobe
    for hx, hy in ((300, 296), (742, 444)):
        c.o_ellipse(hx, hy, 34, 28, CREAM, ow=6)
        for fx in (-20, 0, 20):
            c.line(hx + fx, hy - 14, hx + fx * 1.15, hy - 40, 13, CREAM)
            c.circle(hx + fx * 1.15, hy - 42, 8, CREAM)

    # flour cloud bursting around the loaf
    puff(c, 252, 150, 58, seed=11)
    puff(c, 726, 128, 52, seed=23)
    puff(c, 812, 330, 44, seed=31)
    puff(c, 206, 330, 40, seed=41)
    puff(c, 512, 96, 46, seed=53)
    for sx, sy, sr in ((176, 210, 26), (838, 196, 30), (640, 74, 22),
                       (356, 84, 20), (872, 430, 20), (150, 452, 18)):
        sparkle(c, sx, sy, sr)
        c.circle(sx, sy, 5, (255, 240, 190))

    # ===== robot body =====
    # feet + stubby legs on the counter
    c.rect(438, 762, 34, 34, TEAL_DARK)
    c.rect(552, 762, 34, 34, TEAL_DARK)
    c.o_rrect(414, 790, 84, 30, 14, RED, ow=5)
    c.o_rrect(526, 790, 84, 30, 14, RED, ow=5)
    # egg body
    c.o_ellipse(512, 668, 148, 128, CREAM, ow=7)
    c.ellipse(512, 706, 104, 82, TEAL)
    c.ellipse(512, 696, 104, 82, TEAL_LITE, alpha=60)
    # chest gauge with a heart needle, maxed out
    c.o_ellipse(512, 682, 46, 46, CREAM, ow=5)
    for ang in (2.6, 3.5, 4.4, 5.3):
        c.line(512 + 34 * math.cos(ang), 682 + 34 * math.sin(ang),
               512 + 41 * math.cos(ang), 682 + 41 * math.sin(ang), 5, INK)
    c.line(512, 682, 512 + 30 * math.cos(-0.7), 682 + 30 * math.sin(-0.7),
           7, RED)
    c.circle(512, 682, 8, INK)
    heart = [(512, 748), (488, 724), (480, 706), (494, 694), (512, 706),
             (530, 694), (544, 706), (536, 724)]
    c.o_poly(heart, RED, ow=4)
    # rivets
    for rx_, ry_ in ((408, 612), (616, 612), (396, 700), (628, 700)):
        c.circle(rx_, ry_, 8, GOLD)
        c.circle(rx_ - 2, ry_ - 2, 3, (255, 240, 200))

    # neck + head
    c.rect(482, 532, 60, 34, TEAL_DARK)
    c.o_rrect(356, 356, 312, 206, 78, CREAM, ow=7)
    # ear knobs
    c.o_ellipse(348, 466, 26, 38, TEAL, ow=5)
    c.o_ellipse(676, 466, 26, 38, TEAL, ow=5)
    c.circle(348, 466, 12, GOLD)
    c.circle(676, 466, 12, GOLD)
    # face screen tint
    c.rrect(386, 392, 252, 140, 56, (255, 240, 214))
    # huge shining eyes, looking up at the loaf
    for ex in (452, 572):
        c.o_ellipse(ex, 462, 40, 54, DARK_EYE, ow=4)
        c.circle(ex - 13, 428, 15, FLOUR)
        c.circle(ex + 14, 452, 8, FLOUR)
        c.circle(ex + 6, 486, 5, (170, 210, 255))
        # hopeful raised brows
        c.arc_band(ex, 408, 40, 26, math.pi * 1.12, math.pi * 1.88, 9, INK)
    # rosy cheeks
    c.ellipse(404, 512, 30, 19, PINK, alpha=190)
    c.ellipse(620, 512, 30, 19, PINK, alpha=190)
    # open delighted mouth
    c.half_ellipse(512, 500, 42, 48, MOUTH)
    c.polyline([(470, 500), (512, 512), (554, 500)], 8, INK)
    c.half_ellipse(512, 524, 26, 22, TONGUE)
    c.ellipse(512, 503, 22, 6, FLOUR)  # top teeth

    # askew chef hat, tipped by the effort
    hat = [(392, 386), (382, 330), (418, 308), (438, 266), (498, 246),
           (556, 254), (588, 288), (634, 304), (630, 352), (562, 378),
           (452, 396)]
    c.o_poly(hat, FLOUR, ow=6)
    c.ellipse(446, 312, 52, 42, FLOUR)
    c.ellipse(554, 296, 50, 40, FLOUR)
    c.ellipse(500, 278, 56, 44, FLOUR)
    c.poly([(392, 386), (630, 352), (626, 386), (398, 418)], FLOUR_SHADE)
    c.polyline([(392, 386), (630, 352)], 6, INK)
    c.polyline([(398, 418), (626, 386)], 6, INK)
    for hx, hy in ((452, 378), (512, 370), (572, 362)):
        c.line(hx, hy, hx - 2, hy + 28, 5, (206, 198, 184))
    # a flour handprint smudge on the hat
    c.ellipse(566, 318, 20, 14, FLOUR_SHADE, alpha=200)

    # flour dusting all over the robot
    for _ in range(130):
        a = rng.uniform(0, math.tau)
        d = math.sqrt(rng.uniform(0, 1))
        x = 512 + 150 * d * math.cos(a)
        y = 668 + 126 * d * math.sin(a)
        c.circle(x, y, rng.uniform(2, 6), FLOUR, alpha=210)
    for _ in range(70):
        x = rng.uniform(372, 652)
        y = rng.uniform(372, 546)
        if min(abs(x - 452), abs(x - 572)) < 52 and 398 < y < 528:
            continue  # keep the shining eyes clean
        c.circle(x, y, rng.uniform(2, 5), FLOUR, alpha=185)
    for _ in range(40):  # dust on the arms
        t = rng.uniform(0, 1)
        c.circle(392 + (302 - 392) * t + rng.uniform(-16, 16),
                 612 + (300 - 612) * t + rng.uniform(-10, 10),
                 rng.uniform(2, 5), FLOUR, alpha=200)
        t = rng.uniform(0, 1)
        c.circle(632 + (742 - 632) * t + rng.uniform(-16, 16),
                 612 + (452 - 612) * t + rng.uniform(-10, 10),
                 rng.uniform(2, 5), FLOUR, alpha=200)
    # falling flour motes in the sunbeam
    for _ in range(110):
        x = rng.uniform(180, 850)
        y = rng.uniform(90, 780)
        c.circle(x, y, rng.uniform(1.8, 4.2), FLOUR, alpha=150)

    # warm vignette corners
    for vx, vy in ((0, 0), (1024, 0), (0, 1024), (1024, 1024)):
        c.ellipse(vx, vy, 360, 360, (120, 64, 36), alpha=34)

    return c


def downscale(canvas):
    """Box-average the 2048 canvas down to 1024 RGB rows."""
    src = canvas.px
    stride = W * 3
    out = bytearray(1024 * 1024 * 3)
    o = 0
    for y in range(1024):
        r0 = (2 * y) * stride
        r1 = r0 + stride
        for x in range(1024):
            i = r0 + x * 6
            j = r1 + x * 6
            out[o] = (src[i] + src[i + 3] + src[j] + src[j + 3]) >> 2
            out[o + 1] = (src[i + 1] + src[i + 4] + src[j + 1] + src[j + 4]) >> 2
            out[o + 2] = (src[i + 2] + src[i + 5] + src[j + 2] + src[j + 5]) >> 2
            o += 3
    return out


def encode_png(rgb, width=1024, height=1024):
    raw = bytearray()
    row = width * 3
    for y in range(height):
        raw.append(0)  # filter: none
        raw += rgb[y * row:(y + 1) * row]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    png = encode_png(downscale(draw()))
    path = os.path.join(out_dir, "entry.png")
    with open(path, "wb") as fh:
        fh.write(png)
    os.chmod(path, 0o644)
    print("wrote %s (%d bytes)" % (path, len(png)))


if __name__ == "__main__":
    main()
