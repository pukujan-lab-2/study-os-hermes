"""Where the words go on the whiteboard. A model guesses coordinates, so its labels land on lines, on each other and on
their own arrows. This keeps the drawing as it is and moves the words: each label goes to the nearest spot that is clear,
and the line that pointed at it follows. Pure geometry, no model."""

from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right

W, H, EDGE = 900, 560, 16
# Average letter width of the handwriting faces, as a share of the size. The page sets this exact width (textLength), so a
# label takes the same room in every browser's font.
LETTER = 0.5
LEAD = 1.06  # from one line of a label to the next
GAP = 8  # clear space kept around words


def width(text: str, size: float) -> float:
    return len(text) * size * LETTER


def _wrap(text: str) -> list[str]:
    """The text in two lines, as even as its spaces allow (or in one, when it has none)."""
    cuts = [k for k, ch in enumerate(text) if ch == " "]
    if not cuts:
        return [text]
    k = min(cuts, key=lambda c: max(c, len(text) - c - 1))
    return [text[:k], text[k + 1 :]]


def _lines(m: dict) -> list[str]:
    return m.get("lines") or [m["text"]]


def _wide(m: dict) -> float:
    return max(width(t, m["size"]) for t in _lines(m))


def _drop(m: dict) -> float:
    """From the first line's baseline to the bottom of the last one."""
    return m["size"] * (0.26 + LEAD * (len(_lines(m)) - 1))


def box(m: dict, x: float | None = None, y: float | None = None) -> tuple[float, float, float, float]:
    """A label's rectangle (left, top, right, bottom). y is the line its first row of letters stands on."""
    x = m["x"] if x is None else x
    y = m["y"] if y is None else y
    return x, y - m["size"] * 0.74, x + _wide(m), y + _drop(m)


def _grow(b, by):
    return b[0] - by, b[1] - by, b[2] + by, b[3] + by


def _overlap(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _line(x, y, x2, y2) -> list[tuple[float, float]]:
    n = max(2, int(math.hypot(x2 - x, y2 - y) / 5))
    return [(x + (x2 - x) * i / n, y + (y2 - y) * i / n) for i in range(n + 1)]


def _path(d: str) -> list[tuple[float, float]]:
    """Points along a path of M L C Q Z (either case)."""
    words = re.findall(r"[MLCQZmlcqz]|-?\d*\.?\d+(?:e-?\d+)?", d)
    out: list[tuple[float, float]] = []
    x = y = sx = sy = 0.0
    k, i, cmd = 0, 0, "M"
    need = {"M": 2, "L": 2, "C": 6, "Q": 4, "Z": 0}
    while i < len(words) and k < 4000:
        k += 1
        if words[i].upper() in need and words[i].isalpha():
            cmd = words[i]
            i += 1
        up = cmd.upper()
        if up == "Z":
            out += _line(x, y, sx, sy)
            x, y = sx, sy
            if i < len(words) and not words[i].isalpha():
                i += 1  # numbers after a Z mean nothing
            continue
        n = need[up]
        try:
            v = [float(w) for w in words[i : i + n]]
        except ValueError:
            break
        if len(v) < n:
            break
        i += n
        if cmd.islower():
            v = [a + (x if j % 2 == 0 else y) for j, a in enumerate(v)]
        if up == "M":
            x, y = sx, sy = v
            cmd = "l" if cmd == "m" else "L"  # more pairs after a move are lines
            continue
        p = [(x, y), *zip(v[::2], v[1::2])]
        if up == "L":
            out += _line(x, y, *p[1])
        else:
            for s in range(0, 25):
                t = s / 24
                q = p
                while len(q) > 1:
                    q = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for a, b in zip(q, q[1:])]
                out.append(q[0])
        x, y = p[-1]
    return out


def points(m: dict) -> list[tuple[float, float]]:
    """Points along what a mark draws (its ink, not its inside)."""
    k = m["kind"]
    if k == "circle":
        n = max(16, int(m["r"] * 1.3))
        return [(m["x"] + m["r"] * math.cos(6.2832 * i / n), m["y"] + m["r"] * math.sin(6.2832 * i / n)) for i in range(n)]
    if k == "box":
        x, y, x2, y2 = m["x"], m["y"], m["x"] + m["w"], m["y"] + m["h"]
        return _line(x, y, x2, y) + _line(x2, y, x2, y2) + _line(x2, y2, x, y2) + _line(x, y2, x, y)
    if k in ("line", "arrow"):
        return _line(m["x"], m["y"], m["x2"], m["y2"])
    return _path(m["d"]) if k == "path" else []


def _hits(b, pts) -> int:
    return sum(1 for x, y in pts if b[0] < x < b[2] and b[1] < y < b[3])


class _Grid:
    """How many ink points lie in a rectangle, fast: sorted by row, then by place in the row."""

    def __init__(self, pts):
        self.rows: dict[int, list[float]] = {}
        self.cells: dict[int, list[tuple[float, float]]] = {}
        for x, y in pts:
            self.cells.setdefault(int(y // 8), []).append((x, y))
        for r in self.cells.values():
            r.sort()
        self.rows = {k: [x for x, _ in r] for k, r in self.cells.items()}

    def count(self, b) -> int:
        n = 0
        for k in range(int(b[1] // 8), int(b[3] // 8) + 1):
            xs = self.rows.get(k)
            if not xs:
                continue
            lo, hi = bisect_right(xs, b[0]), bisect_left(xs, b[2])
            if (k * 8 > b[1]) and (k * 8 + 8 <= b[3]):
                n += hi - lo
            else:
                n += sum(1 for x, y in self.cells[k][lo:hi] if b[1] < y < b[3])
        return n


def _dist(b, x, y) -> float:
    return math.hypot(max(b[0] - x, 0, x - b[2]), max(b[1] - y, 0, y - b[3]))


def _shape(m) -> tuple[float, float, float, float]:
    if m["kind"] == "circle":
        return m["x"] - m["r"], m["y"] - m["r"], m["x"] + m["r"], m["y"] + m["r"]
    return m["x"], m["y"], m["x"] + m["w"], m["y"] + m["h"]


def _apart(a, b) -> float:
    return math.hypot(max(a[0] - b[2], 0, b[0] - a[2]), max(a[1] - b[3], 0, b[1] - a[3]))


def _edge(b, fx, fy) -> tuple[float, float]:
    """The point on a rectangle's edge nearest to (fx, fy) outside it."""
    x, y = min(max(fx, b[0]), b[2]), min(max(fy, b[1]), b[3])
    if b[0] < x < b[2] and b[1] < y < b[3]:  # it was inside: out through the nearest side
        x, y = min(((b[0], y), (b[2], y), (x, b[1]), (x, b[3])), key=lambda q: math.hypot(q[0] - fx, q[1] - fy))
    return round(x, 1), round(y, 1)


def _leaders(marks: list[dict], labels: list[dict]) -> dict[int, list[tuple[dict, str]]]:
    """
    Pointers: by label, the lines that start at its words and which end is the words'. An arrow points away from its
    label, so only its tail counts; an arrow whose head is near some words is part of the drawing (light, wind, a force).
    So is a line that starts where other ink is: a ray that bounces, the next side of a shape.
    """
    ink = [(m, points(m)) for m in marks if m["kind"] != "text"]
    out: dict[int, list[tuple[dict, str]]] = {id(m): [] for m in labels}
    for m in marks:
        if m["kind"] not in ("line", "arrow") or not labels:
            continue
        ends = [("", m["x"], m["y"])] + ([("2", m["x2"], m["y2"])] if m["kind"] == "line" else [])
        ends = [e for e in ends if not any(abs(px - e[1]) < 10 and abs(py - e[2]) < 10 for o, pts in ink if o is not m for px, py in pts)]
        near = sorted(((_dist(box(t), x, y), n, end, t) for end, x, y in ends for n, t in enumerate(labels)), key=lambda e: e[:2])
        if near and near[0][0] < 26 and not (any(d < 26 and e != near[0][2] and t is not near[0][3] for d, _, e, t in near)):
            out[id(near[0][3])].append((m, near[0][2]))
    return out


def _words(t: str) -> tuple:
    return tuple(sorted(re.findall(r"\w+", t.lower())))


def _once(marks: list[dict]) -> list[dict]:
    """Without what was drawn twice in the same place: the same words, or a circle traced again a little off."""
    out: list[dict] = []
    for m in marks:
        if m["kind"] == "text":
            again = any(k["kind"] == "text" and _words(k["text"]) == _words(m["text"]) and _overlap(_grow(box(k), 45), box(m)) for k in out)
        elif m["kind"] == "circle":
            again = any(k["kind"] == "circle" and 6 < math.hypot(k["x"] - m["x"], k["y"] - m["y"]) < m["r"] * 0.15 and abs(k["r"] - m["r"]) < m["r"] * 0.06 for k in out)
        else:
            again = False
        if not again:
            out.append(m)
    return out


def tidy(sketch: dict) -> dict:
    """The same drawing with its words clear of the ink and of each other."""
    marks = _once([dict(m) for m in sketch["marks"]])
    labels = [m for m in marks if m["kind"] == "text"]
    start = {id(m): (m["x"], m["y"], m["size"]) for m in labels}
    for m in labels:
        if m["x"] + _wide(m) > W - EDGE:  # two lines before it runs off the board or is pushed back over the drawing
            m["lines"] = _wrap(m["text"])
            m["size"] = round(max(18, min(m["size"], (W - 2 * EDGE) / (_wide(m) / m["size"]))), 1)
        m["x"] = round(max(EDGE, min(m["x"], W - EDGE - _wide(m))), 1)
        m["y"] = round(max(EDGE + m["size"] * 0.74, min(m["y"], H - EDGE - _drop(m))), 1)
    lead = _leaders(marks, labels)
    ink = {id(m): points(m) for m in marks if m["kind"] != "text"}
    every = _Grid([q for pts in ink.values() for q in pts])
    solid = [m for m in marks if m["kind"] in ("circle", "box")]

    def inside(m, b):
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if m["kind"] == "circle":
            return math.hypot(cx - m["x"], cy - m["y"]) < m["r"]
        return m["x"] < cx < m["x"] + m["w"] and m["y"] < cy < m["y"] + m["h"]

    home = {id(m): frozenset(id(s) for s in solid if inside(s, box(m))) for m in labels}
    # What each label stands beside: where its pointer points, else the nearest ink. It stays beside it.
    beside: dict[int, list[tuple[float, float]]] = {}
    for m in labels:
        if lead[id(m)]:
            beside[id(m)] = [(q["x"], q["y"]) if end else (q["x2"], q["y2"]) for q, end in lead[id(m)]]
        elif ink:
            b = box(m)
            near = min(ink.values(), key=lambda pts: min((_dist(b, *q) for q in pts), default=9e9))
            beside[id(m)] = near[:: max(1, len(near) // 60)]
    # Other things on the board: words that end up closer to one of these than to their own would name the wrong thing.
    others = {id(m): [o for o in solid if not any(_dist(_shape(o), *q) < 12 for q in beside.get(id(m), ()))] for m in labels}
    reach = {k: min((_dist(box(m), *q) for q in v), default=0.0) for m in labels for k, v in beside.items() if k == id(m)}

    def own(m, b):
        return sum(_hits(b, ink[id(q)]) for q, _ in lead[id(m)])

    def cost(m, x, y, most=9e9):
        b = _grow(box(m, x, y), GAP)
        x0, y0, s0 = start[id(m)]
        cheap = math.hypot(x - x0, y - y0) * 0.12 + (s0 - m["size"]) * 1.2 + (5 if len(_lines(m)) > 1 else 0)
        if cheap >= most:
            return 9e9
        cheap += (every.count(b) - own(m, b)) * 12 + sum(_overlap(b, box(t)) for t in labels if t is not m) * 0.5
        if cheap >= most:
            return 9e9
        here = box(m, x, y)
        far = min((_dist(here, *q) for q in beside.get(id(m), ())), default=0.0) - reach.get(id(m), 0.0)
        mine = min((_dist(here, *q) for q in beside.get(id(m), ())), default=0.0)
        wrong = any(_apart(here, _shape(o)) < mine for o in others[id(m)] if id(o) not in home[id(m)])
        # A word that stood inside a thing (solid wax, in the candle) still names its inside; one that stood outside stays out.
        lost = len(home[id(m)] ^ frozenset(id(s) for s in solid if inside(s, here)))
        # Words over the end of their own pointer would hide what it points at.
        hide = sum(1 for q, end in lead[id(m)] if _dist(b, *((q["x"], q["y"]) if end else (q["x2"], q["y2"]))) < 18)
        return (
            cheap
            + max(0.0, far) * 0.45
            + lost * 18
            + wrong * 30
            + hide * 60
        )

    def clear(m, x, y):
        b = _grow(box(m, x, y), GAP - 4)
        return every.count(b) <= own(m, b) and not any(_overlap(b, box(t)) for t in labels if t is not m)

    for _ in range(3):
        # The most tangled words move first; the clear ones stay put as long as nothing pushes them.
        busy = [m for m in sorted(labels, key=lambda m: -cost(m, m["x"], m["y"])) if not clear(m, m["x"], m["y"])]
        if not busy:
            break
        for m in busy:
            if clear(m, m["x"], m["y"]):
                continue
            x0, y0, s0 = start[id(m)]
            best = (cost(m, m["x"], m["y"]), m["x"], m["y"], m["size"], _lines(m))
            for lines in ([m["text"]], _wrap(m["text"])):
                for size in dict.fromkeys((s0, max(24, s0 * 0.86), max(20, s0 * 0.72))):
                    if size > s0:
                        continue
                    m["size"], m["lines"] = round(size, 1), lines
                    for y in range(int(EDGE + size * 0.74), int(H - EDGE - _drop(m)) + 1, 14):
                        for x in range(EDGE, max(EDGE + 1, int(W - EDGE - _wide(m)) + 1), 16):
                            if abs(x - x0) > 380 or abs(y - y0) > 300:
                                continue
                            c = cost(m, x, y, best[0])
                            if c < best[0]:
                                best = (c, float(x), float(y), m["size"], lines)
            _, m["x"], m["y"], m["size"], m["lines"] = best
    for m in labels:
        b = _grow(box(m), 6)
        moved = (m["x"], m["y"]) != start[id(m)][:2]
        for q, end in lead[id(m)]:
            at = (q["x" + end], q["y" + end])
            tip = (q["x"], q["y"]) if end else (q["x2"], q["y2"])
            # The pointer follows words that moved, and lets go of words it struck through.
            if (moved or _dist(b, *at) == 0) and _dist(b, *tip) > 14:
                q["x" + end], q["y" + end] = _edge(b, *tip)
    # Each line of a label is written on its own, one after the other.
    out: list[dict] = []
    for m in marks:
        if m["kind"] != "text":
            out.append(m)
            continue
        for n, text in enumerate(m.pop("lines", None) or [m["text"]]):
            out.append({**m, "text": text, "y": round(m["y"] + n * m["size"] * LEAD, 1), "w": round(width(text, m["size"]), 1)})
    return {**sketch, "marks": out}
