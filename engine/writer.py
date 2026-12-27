"""Turns the blocks into handwriting on A4 pages. PenGPT writes the words; digits, units and symbols come from checked strokes."""
import math, os, re, sys, unicodedata
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
import numpy as np

XH = 0.123                      # PenGPT's small-letter height
UNITS = set("mm cm km um nm kg mg ml kN mN MN Nm Pa kPa MPa GPa Hz kHz MHz rad rev rpm deg sec min hr kW MW mW kJ MJ mol lb ft in psi ksi bar atm".split())
SUP = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ", "0123456789+−=()ni")); SUB = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜᵢⱼᵣᵤᵥ", "0123456789+−=()aeoxhklmnpstijruv"))
SHORT = set("an as at be by do he if in is it me my no of on or so to up us we".split())
IGNORE = set("\u200b\u200c\u200d\u2060\u2061\u2062\u2063\u2064\ufeff\u00ad\ufe0e\ufe0f\u200e\u200f")
BINARY = set("+−±∓×÷=≠≈≡≅≃∼~∝<>≤≥≪≫→←↔⇒⇔⇌∈⟶"); TALL = set("()[]{}|‖⟨⟩⌈⌉⌊⌋/")
_pen = None


def smooth(p, n=7):
    """Catmull-Rom curve through the points."""
    p = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]]); t = np.linspace(0, 1, n, endpoint=False)[:, None]; out = []
    for a, b, c, d in zip(p, p[1:], p[2:], p[3:]):
        out.append(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3))
    return np.vstack([*out, p[-2:-1]])


def parse(s):
    out = []
    for k in s.split("|"):
        p = np.array([[float(v) for v in q.split(",")] for q in k.lstrip("!").split()]) * [1, -1]
        out.append(p if k[0] == "!" or len(p) < 3 else smooth(p))
    return out


def pen_words(job):
    """Runs in a worker process: writes one word with PenGPT."""
    global _pen
    folder, model, writer, word, variant = job
    if _pen is None:
        sys.path.insert(0, folder); import pen; _pen = pen, pen.Pen(model)
    pen, p = _pen
    t = p.tokens(word, writer, (), .0 if variant == 0 else .22, None, np.random.default_rng(variant))
    if len(t) != 1 or not len(t[0]): return job[3:], None
    q = p.decode(t[0]); return job[3:], [np.round(q[a:b, :2] / XH, 3) for a, b in pen.strokes(q)]


class Box:
    """Something drawn: strokes in mm around a baseline at y = 0 (y down), width w, height a above and d below."""
    __slots__ = ("w", "a", "d", "s", "f", "im", "txt", "m", "g")

    def __init__(self, w=0., a=0., d=0.): self.w, self.a, self.d, self.s, self.f, self.im, self.txt, self.m, self.g = w, a, d, [], [], [], "", False, []

    def put(self, b, x=0., y=0.):
        self.s += [(p + [x, y], t) for p, t in b.s]; self.f += [[p + [x, y] for p in g] for g in b.f]; self.im += [(i, r[0] + x, r[1] + y, r[2], r[3], ink) for i, *r, ink in b.im]
        self.g += [(q + [x, y], *v) for q, *v in b.g]; self.txt += b.txt; self.m |= b.m; self.w, self.a, self.d = max(self.w, x + b.w), max(self.a, b.a - y), max(self.d, b.d + y); return self

    def right(self, b, gap=0.): return self.put(b, self.w + gap if self.w else 0.)

    def scale(self, k):
        o = Box(self.w * k, self.a * k, self.d * k); o.txt, o.m = self.txt, self.m; o.g = [(q * k, *v) for q, *v in self.g]; o.s = [(p * k, t) for p, t in self.s]; o.f = [[p * k for p in g] for g in self.f]
        o.im = [(i, x * k, y * k, w * k, h * k, c) for i, x, y, w, h, c in self.im]; return o


class Hand:
    def __init__(self, style, bank, glyphs, marks, same, report, pen_dir, model, xheight=2.3, neatness=.5, seed=1):
        self.style, self.rep, self.job, self.X, self.r, self.odd = style, report, (pen_dir, model, style), xheight, np.random.default_rng(seed), np.random.default_rng([seed, 43])
        self.m, self.same, self.words, self.turn = 2 * (1 - neatness), same, {}, {}
        self.v = .7 + .5 * self.m                                   # even the neatest hand never draws the same letter or line twice
        self.g = {c: [parse(s)] for c, s in glyphs.items()}; self.marks = {c: parse(s) for c, s in marks.items()}
        own = bank[style].get("_own", {}); self.own = style == "mine" or bool(own); self.tight = own.get("letter", .2)      # a handwriting traced from someone's own pages
        for c, vs in bank[style].items():
            if c != "_own" and (c not in glyphs or self.own): self.g[c] = [[np.array(s, float) for s in v] for v in vs]
        self.fix, self.font = 1., None; self.gap = own.get("gap", 2.1 if style == "mine" else 1.); self.stats = dict(pengpt=0, letters=0)

    # ---- words by PenGPT, made in one go on all processor cores
    def by_model(self, w, before=""): return (len(w) >= 3 or w.lower() in SHORT) and re.fullmatch(r"[A-Za-z][a-z]+", w) and (w not in UNITS or w in ("in", "bar", "min")) and not before[-1:].isdigit()

    def prepare(self, words, progress=print):
        n = {}
        for w in words: n[w] = n.get(w, 0) + 1
        jobs = [(*self.job, w, v) for w, k in n.items() for v in range(min(3, k))]
        if not jobs: return
        progress(f"Writing {len(n)} different words with PenGPT ...")
        os.environ["OPENBLAS_NUM_THREADS"] = os.environ["OMP_NUM_THREADS"] = "1"
        with ProcessPoolExecutor(min(8, os.cpu_count() or 1), mp_context=get_context("spawn")) as ex:
            for i, ((w, v), s) in enumerate(ex.map(pen_words, jobs, chunksize=4)):
                if s and self.sane(w, s): self.words.setdefault(w, []).append(s)
                if i % 100 == 99: progress(f"  {i + 1} of {len(jobs)}")
        h = [1.66 / -min(p[:, 1].min() for p in v[0]) for w, v in self.words.items() if w[0].isupper() or set(w) & set("bdhl")]
        self.fix = float(np.clip(np.median(h), .9, 1.3)) if h else 1.
        bad = [w for w in n if w not in self.words]
        if bad: self.rep.add(self.rep.info, f"{len(bad)} word(s) came out badly from PenGPT, so they are written letter by letter instead: {', '.join(bad[:12])}")

    def sane(self, w, s):
        """Catches words where PenGPT skipped, repeated or scribbled letters, by comparing the size with the same word in single letters."""
        p = np.vstack(s); wide = np.ptp(p[:, 0]); want = sum(np.ptp(np.vstack(self.g[c][0])[:, 0]) for c in w) + .22 * (len(w) - 1)
        return .55 < wide / want < 1.5 and p[:, 1].min() > -3.2 and p[:, 1].max() < 2.2

    # ---- single characters
    def shake(self, strokes, k):
        """The same shape as a hand would repeat it: slant, size and height change, the whole shape bends gently, and each stroke lands a little differently."""
        r, v = self.r, self.v; a, sx, sy, dy = r.normal(0, .035 * v), r.normal(1, .035 * v), r.normal(1, .035 * v), r.normal(0, .025 * v)
        way = r.uniform(0, 2 * np.pi, 3); wave = np.c_[np.cos(way), np.sin(way)] * (2 * np.pi / np.array([1.3, 2.2, 3.6]))[:, None]; amp = r.normal(0, 1, (3, 2)) * np.array([.016, .036, .054])[:, None] * v; ph = r.uniform(0, 2 * np.pi, 3); out = []
        for p in strokes:
            if np.ptp(p, 0).max() < .1: out.append((np.c_[p[:, 0] * sx - p[:, 1] * a, p[:, 1] * sy + dy] * k, 1.7)); continue
            if len(p) < 40:                                         # enough points for a straight stroke to bend
                n = np.maximum(1, np.ceil(np.hypot(*np.diff(p, axis=0).T) / .2)).astype(int); p = np.vstack([*(x + (y - x) * np.linspace(0, 1, m, endpoint=False)[:, None] for x, y, m in zip(p, p[1:], n)), p[-1:]])
            q = p + np.sin(p @ wave.T + ph) @ amp; c = q.mean(0); t = r.normal(0, .012 * v); q = c + (q - c) * r.normal(1, .02 * v) @ np.array([[1, t], [-t, 1]]) + r.normal(0, .012 * v, 2)
            out.append((np.c_[q[:, 0] * sx - q[:, 1] * a, q[:, 1] * sy + dy] * k, r.uniform(.88, 1.12)))
        return out

    def pick(self, key, n):
        """Which version to draw: by chance, and seldom the last one again. Taking turns would show as a pattern."""
        i = int(self.r.integers(n)); i = int(self.r.integers(n)) if i == self.turn.get(key) else i; self.turn[key] = i; return i

    def make(self, strokes, k, txt):
        s = self.shake(strokes, k); q = np.vstack([p for p, _ in s]); x0 = q[:, 0].min(); b = Box(np.ptp(q[:, 0]), max(0, -q[:, 1].min()), max(0, q[:, 1].max()))
        b.s = [(p - [x0, 0], t) for p, t in s]; b.txt = txt; return b

    def char(self, c, k):
        """k = small-letter height in mm."""
        if c in self.g:
            v = self.g[c]; return self.make(v[self.pick(c, len(v))], k, c)
        d = unicodedata.normalize("NFD", c)
        if len(d) > 1 and d[0] in self.g and all(m in self.marks for m in d[1:]): return self.marked(d[0], d[1:], k, c)
        return self.printed(c, k)

    def marked(self, base, marks, k, txt):
        b = self.char({"i": "ı", "j": "ȷ"}.get(base, base), k) if isinstance(base, str) else base; b.txt = txt; top = b.a + .12 * k
        for m in marks:
            s = self.marks[m]; wide = max(1, (b.w / k) / .85) if m in "\u0304\u0305\u20d7\u20d6\u0302\u0303" else 1
            for p, t in self.shake([p * [wide, 1] for p in s], k): b.s.append((p + [b.w / 2, -top], t))
            top += .42 * k
        b.a = top; return b

    def printed(self, c, k):
        """Last resort: the printed shape in pen colour, and a line in the report. Never left out."""
        from matplotlib.textpath import TextPath
        from matplotlib.font_manager import FontProperties, get_font, findfont
        if self.font is None: self.font = FontProperties(family="DejaVu Sans"); self.cmap = get_font(findfont(self.font)).get_charmap()
        name = f"{c} (U+{ord(c):04X} {unicodedata.name(c, 'unknown').lower()})"; b = Box(k, 1.5 * k)
        if ord(c) in self.cmap and c != "\ufffd":
            self.rep.add(self.rep.missed, f"No handwritten version of {name}; its printed shape was drawn instead."); P = TextPath((0, 0), c, size=1.8 * k, prop=self.font).to_polygons()
            g = [np.array(p) * [1, -1] for p in P if len(p) > 2]
            if g: q = np.vstack(g); b = Box(q[:, 0].max(), max(0, -q[:, 1].min()), max(0, q[:, 1].max())); b.f = [g]
        else:
            self.rep.add(self.rep.missed, f"Could not draw {name}. An empty box marks the place."); b.s = [(np.array([[0, 0], [0, -1.4], [.8, -1.4], [.8, 0], [0, 0]]) * k, 1.)]
        b.txt = c; return b

    def word(self, w, k, spell=False):
        """One word without spaces (letters, digits and symbols mixed)."""
        b, before = Box(), ""
        for run in re.findall(r"[A-Za-z]+|[^A-Za-z]", w):
            if not spell and run in self.words and self.by_model(run, before):
                v = self.words[run]; b.right(self.make(v[self.pick(run, len(v))], k * self.fix, run), .2 * k); self.stats["pengpt"] += 1
            else:
                for c in run:
                    mark = unicodedata.combining(c) and c in self.marks and b.s
                    if mark:
                        for p, t in self.shake(self.marks[c], k): b.s.append((p + [b.w - .35 * k, -b.a - .1 * k], t))
                        b.txt += c; continue
                    gap = space(before[-1:], c, len(before) > 1)
                    if gap == .2 and self.own: gap = self.tight
                    b.right(self.char(c, k), gap * k * self.r.normal(1, .1 * self.m)); before += c; self.stats["letters"] += 1
            before += run if len(run) > 1 else ""
        return b

    # ---- small mistakes, only when they are asked for. They have their own chance numbers, so everything else on the page stays the same.
    def cross_out(self, b, k):
        """A written word with a pen line through it: usually one line, sometimes two, now and then a quick zigzag."""
        r = self.odd; o = Box(); o.put(b); w, y = b.w, -.5 * k; a, z = -.25 * k, w + .25 * k; how = r.random(); tilt = r.normal(0, .1) * k

        def stroke(dy, x0=a, x1=z):
            t = np.linspace(0, 1, max(6, int((x1 - x0) / 1.2))); bend = r.normal(0, .09, 2) * k
            return np.c_[x0 + (x1 - x0) * t, y + dy + tilt * (1 - 2 * t) + bend[0] * np.sin(np.pi * t) + bend[1] * np.sin(2 * np.pi * t)]
        if how < .62: o.s.append((stroke(0), 1.15))
        elif how < .86: o.s += [(stroke(-.17 * k), 1.1), (stroke(.16 * k, a + abs(r.normal(0, .3)) * k, z - abs(r.normal(0, .3)) * k), 1.1)]
        else:
            n = max(5, int(w / (.42 * k))); x = np.linspace(a, z, n) + r.normal(0, .06 * k, n); o.s.append((smooth(np.c_[x, y + np.where(np.arange(n) % 2, .36, -.36) * k * r.uniform(.8, 1.15, n)], 5), 1.05))
        o.w = z; return o

    def slip(self, b, k):
        """One small slip of the pen in a word: a tail that runs on, a gap where the ink skipped, or a line gone over twice."""
        r = self.odd; long = [i for i, (p, _) in enumerate(b.s) if len(p) > 5 and np.hypot(*np.diff(p, axis=0).T).sum() > 1.1 * k]
        if not long: return b
        how = r.random(); i = long[-1] if how < .4 else long[int(r.integers(len(long)))]; p, t = b.s[i]; s = list(b.s)
        if how < .4:                                                # the pen leaves the paper late
            d = p[-1] - p[-4]; d = d / max(1e-6, np.hypot(*d)); d = np.array([abs(d[0]) * .6 + .5, d[1] * .5 - .15]); u = np.linspace(0, 1, 7)[1:, None]; s[i] = (np.vstack([p, p[-1] + u * d * k * r.uniform(.5, .9)]), t)
        elif how < .7:                                              # the ink skips
            L = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]; u = np.linspace(0, L[-1], max(40, len(p))); q = np.c_[np.interp(u, L, p[:, 0]), np.interp(u, L, p[:, 1])]
            x = r.uniform(.3, .6) * L[-1]; g = r.uniform(.16, .28) * k; s[i:i + 1] = [(q[u < x], t * .85), (q[u > x + g], t)]
        else:                                                       # gone over twice
            n = len(p); m = max(5, int(n * r.uniform(.4, .7))); a = int(r.integers(0, n - m + 1)); s.append((p[a:a + m] + r.normal(0, .055, 2) * k + np.linspace(0, 1, m)[:, None] * r.normal(0, .06, 2) * k, t * .95))
        b.s = s; return b

    # ---- equations
    def row(self, nodes, k):
        b, prev, prevbin = Box(), "", False; words = re.search("[A-Za-z]{3,} +[A-Za-z]{2,}", "".join(n[1] if n[0] == "t" else "." for n in nodes or []))
        for n in nodes or []:
            if n[0] == "t":
                for c in clean(n[1]):
                    if c.isspace(): b.w += (.95 if words else .45) * k if b.w else 0; continue
                    if unicodedata.combining(c) and b.s: b.put(self.marked(Box(0, 1.02 * k), c, k, c) if c in self.marks else self.char(c, k), b.w - .35 * k); continue
                    binary = c in BINARY and prev and prev not in "([{,;" and prev not in BINARY; g = .45 if binary or (prev and prev in BINARY and prevbin) else space(prev, c, False) if c not in BINARY and prev not in BINARY else .2
                    if c in SUP or c in SUB: s = self.char((SUP.get(c) or SUB.get(c)), .66 * k); s.txt = c; b.put(s, b.w + .1 * k, (-.85 if c in SUP else .4) * k)
                    else: b.right(self.char(c, k), g * k)
                    prev, prevbin = c, bool(binary) or (c in BINARY and c not in "+−±∓~∼" and not prev)
            else: b.right(self.node(n, k), (.42 if prev and prev in BINARY and prevbin else .34 if prev and prev in ".·⋅" else .4 if "frac" in (n[0], prev) or n[0] == "nary" else .2) * k); prev, prevbin = n[0], False
        return b

    def line(self, x0, x1, y):
        n = max(2, int((x1 - x0) / 6)); j = np.cumsum(self.r.normal(0, .06 * self.v, n)); return np.c_[np.linspace(x0, x1, n), y + j - j.mean()]

    def trail(self, p, size=.16):
        """A drawn line: gentle wobble across it, both ends exactly where they belong."""
        p = np.array(p, float); d = np.hypot(*np.diff(p, axis=0).T); p = p[np.r_[True, d > 1e-6]]
        if len(p) < 2: return p
        L = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]; n = max(2, int(L[-1] / 1.2) + 1)
        u = np.unique(np.r_[np.linspace(0, L[-1], n), L]) if len(p) < 40 else np.linspace(0, L[-1], max(n, 24)); q = np.c_[np.interp(u, L, p[:, 0]), np.interp(u, L, p[:, 1])]
        if L[-1] < 2.5: return q
        k = max(2, int(L[-1] / 14) + 2); a = self.r.normal(0, size * self.v, k); a[0] = a[-1] = 0; t = np.gradient(q, axis=0); t /= np.maximum(np.hypot(*t.T), 1e-9)[:, None]
        knots = np.linspace(0, L[-1], k); e = np.interp(u, knots, a); w = max(1, len(u) // (2 * k)); e = np.convolve(np.pad(e, w, mode="edge"), np.ones(2 * w + 1) / (2 * w + 1), "valid") * np.minimum(1, np.minimum(u, L[-1] - u) / 3)
        return q + np.c_[-t[:, 1], t[:, 0]] * e[:, None]

    def sketch(self, art, w, h, pen=None, shade=True, uneven=True):
        """Draws a graph by hand into a box w x h mm (top left corner at 0, 0). pen: one colour for everything, or None to keep the colours."""
        x0, y0, x1, y1 = art["r"]; k = w / (x1 - x0); at = lambda p: (np.array(p, float) - [x0, y0]) * k; b = Box(w); out = []; dark = lambda c: max(c) - min(c) < .12
        def ink(c, area=False):
            if pen is not None: return pen
            if max(c) - min(c) < (.04 if area else .12): return (.13, .13, .16) if not area else (.42, .42, .46)
            lo, hi = min(c), max(c); v = tuple((q - lo) / (hi - lo) for q in c); return tuple(.12 + .5 * q for q in v) if area or lo > .45 else tuple(min(.85, q * .95) for q in c)
        # labels first, so that shading can leave room for them
        words = []
        for l in art["labels"]:
            X = float(np.clip(l["s"] * k * .5, 1.45, self.X * 1.05)); t = self.label(l["items"], X); room = max(l["w"] * k * 1.12, 2.2 * X)
            if t.w > room: t = t.scale(max(room / t.w, .68, 1.25 / X))
            q = at([l["at"]])[0]; half = l["w"] * k / 2; turn = l["turn"]; c, s = ((1, 0), (0, -1), (0, 1))[turn if turn >= 0 else 2]; mid = q + half * np.array([c, s]); rot = np.array([[c, s], [-s, c]])
            put = [((p - [t.w / 2, 0]) @ rot + mid, v) for p, v in t.s]; fills = [[(p - [t.w / 2, 0]) @ rot + mid for p in g] for g in t.f]; a = np.vstack([p for p, _ in put] or [[mid]]); words.append((put, fills, ink(l["c"]), a.min(0) - .5, a.max(0) + .5)); b.txt += t.txt
        styles = {}
        for a in art["areas"]:
            ps = [at(p) for p in a["p"]]
            if not ps: continue
            q = np.vstack(ps); size = np.ptp(q, axis=0); lum = sum(a["c"]) / 3
            if size.max() < 4.2 or size.min() < .9:                # dots and arrow heads
                if lum < .93: out += [(p, "fill", 0, ink(a["c"])) for p in ps]
                continue
            covered = sum(np.prod(np.maximum(0, np.minimum(hi, q.max(0)) - np.maximum(lo, q.min(0)))) for *_, lo, hi in words)
            if not shade or lum > .955 or (a["edge"] and covered > .12 * np.prod(size)): continue
            key = tuple(round(v, 1) for v in a["c"]); n = styles.setdefault(key, len(styles)); out += [(p, "line", .55, ink(a["c"], True)) for p in self.hatch(ps, (45, -45, 20, 70, 0, 110)[n % 6], 1.5 + .35 * (n // 2 % 3), [(lo, hi) for *_, lo, hi in words])]
        looks = {}; name = lambda c: tuple(round(v, 1) for v in c); far = lambda p: np.hypot(*np.diff(p, axis=0).T).sum()
        for l in art["lines"]:                                     # with one pen, curves are told apart by their dashes
            if not l["dash"] and not dark(l["c"]) and far(at(l["p"])) > .2 * w: looks.setdefault(name(l["c"]), len(looks))
        for l in art["lines"]:
            p = at(l["p"]); dash = [max(.35, v * k) for v in l["dash"]]; c = l["c"]
            if pen is not None and not dash and name(c) in looks and far(p) > 4: dash = ([], [4., 1.6], [4., 1.2, .7, 1.2], [1.1, 1.1], [7., 1.4])[looks[name(c)] % 5]
            t = float(np.clip(l["w"] / 1.1, .72, 1.25)); q = self.trail(p)
            out += [(v, "line", t, ink(c)) for v in (dashes(q, dash, self.r if uneven else None) if dash and len(q) > 1 else [q])]
        for p, kind, t, c in out:
            if len(p): b.g.append((np.array(p, float), kind, t, c))
        for put, fills, c, *_ in words: b.g += [(p, "line", v * .9, c) for p, v in put] + [(p, "fill", 0, c) for g in fills for p in g]
        b.a, b.d = 0, h; return b

    def label(self, items, k):
        """A short label on a graph: normal words, but closer together than in running text."""
        b, gap = Box(), False
        for i in items:
            if i[0] == "tab": gap = True; continue
            if i[0] != "text": continue
            for p in re.split(r"(\s+)", clean(i[1])):
                if not p: continue
                if p.isspace(): gap = True; continue
                sc = i[2]; star = sc == "sup" and set(p) <= set("*∗"); w = self.star(p, k) if star else self.word(p, k * (.62 if sc else 1), True); w.txt = p
                b.put(w, b.w + (.92 if gap else .14) * k if b.w else 0, 0 if star else {"sup": -.8 * k, "sub": .5 * k}.get(sc, 0)); gap = False
        return b

    def hatch(self, polys, angle, step, holes):
        """Pen shading: slanted lines inside a shape, leaving room for the labels."""
        a = math.radians(angle); R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]); P = [p @ R for p in polys]; q = np.vstack(P); out = []; y = q[:, 1].min() + .5 * step
        while y < q[:, 1].max():
            xs = []
            for p in P:
                for (x0, y0), (x1, y1) in zip(p, np.roll(p, -1, 0)):
                    if (y0 > y) != (y1 > y): xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
            for l, r in zip(sorted(xs)[::2], sorted(xs)[1::2]):
                if r - l < .7: continue
                n = max(2, int((r - l) / .4)); line = np.c_[np.linspace(l + .15, r - .15, n), np.full(n, y)] @ R.T; free = np.ones(n, bool)
                for lo, hi in holes: free &= ~((line > lo) & (line < hi)).all(1)
                cut = np.flatnonzero(np.diff(np.r_[0, free.astype(int), 0]))
                out += [self.trail(line[[i, j - 1]], .1) for i, j in zip(cut[::2], cut[1::2]) if j - i > 2]
            y += step * self.r.uniform(.88, 1.12)
        return out

    def fit(self, c, k, a, d):
        """A bracket stretched to the height of what it holds."""
        b = self.char(c, k); h = b.a + b.d; want = a + d
        if want > h * 1.05:
            f = want / h; b.s = [(np.c_[p[:, 0] * min(1.6, f ** .4), (p[:, 1] + b.a) * f - a], t) for p, t in b.s]; b.f = [[np.c_[p[:, 0], (p[:, 1] + b.a) * f - a] for p in g] for g in b.f]; b.w *= min(1.6, f ** .4); b.a, b.d = a, d
        return b

    def node(self, n, k):
        K, ax = n[0], .7 * k; b = Box(); small = max(.62 * k, .55 * self.X)
        if K in ("frac", "stack"):
            q = max(.86 * k, .62 * self.X); u, v = self.row(n[1], q), self.row(n[2], q); w = max(u.w, v.w) + .5 * k; b.put(u, (w - u.w) / 2, -ax - .42 * k - u.d)
            b.put(v, (w - v.w) / 2, -ax + .42 * k + v.a); b.w = w
            if K == "frac": b.s.append((self.line(0, w, -ax), 1.))
        elif K == "script":
            b = self.row(n[1], k); w = b.w + .16 * k; top = max(.95 * k, b.a - .75 * k); low = max(.3 * k, b.d)
            if n[2]: s = self.row(n[2], small); b.put(s, w, low + .15 * k)
            up = clean("".join(q[1] for q in n[3])) if n[3] and all(q[0] == "t" for q in n[3]) else ""
            if up and set(up) <= {"′"}: s = self.row(n[3], k); b.put(s, w, 0)
            elif up and set(up) <= set("*∗"): s = self.star(up, k); b.put(s, w, 0)
            elif n[3]: s = self.row(n[3], small); b.put(s, w, -top - s.d)
        elif K == "rad":
            e = self.row(n[2], k); a, d = e.a + .3 * k, max(e.d, .05 * k) + .05 * k; h = a + d; t = .55 * k + .08 * h; x = 0.
            if n[1]: g = self.row(n[1], .55 * k); b.put(g, 0, d - .55 * h - g.d); x = max(0, g.w - .25 * k)
            b.s.append((np.vstack([[[x, d - .4 * h], [x + .3 * t, d - .48 * h], [x + .6 * t, d], [x + t, -a]], self.line(x + t, x + t + e.w + .3 * k, -a)[1:]]), 1.)); b.txt += "√"; b.put(e, x + t + .12 * k); b.w, b.a, b.d = x + t + e.w + .3 * k, max(b.a, a), max(b.d, d)
        elif K == "nary":
            _, op, lo, hi, e, loc = n; e = self.row(e, k); c = clean(op); big = Box()
            for q in c: s = self.char(q, k); f = max(1.25, min(2.2, .8 * (e.a + e.d) / (s.a + s.d))); big.right(self.shift(s.scale(f), ax), -.25 * k)
            L, H = self.row(lo, small) if lo else None, self.row(hi, small) if hi else None
            if loc == "undOvr":
                w = max(big.w, L.w if L else 0, H.w if H else 0); b.put(big, (w - big.w) / 2)
                if L: b.put(L, (w - L.w) / 2, big.d + .25 * k + L.a)
                if H: b.put(H, (w - H.w) / 2, -big.a - .25 * k - H.d)
            else:
                b.put(big); w = b.w
                if L: b.put(L, w - .25 * k, big.d - .2 * k)
                if H: b.put(H, w + .1 * k, -big.a + H.a * .7)
            b.right(e, .3 * k)
        elif K == "delim":
            e = self.row(n[2], k); a = max(e.a, 1.3 * k) + .1 * k; d = max(e.d, .1 * k) + .1 * k
            for c in clean(n[1] or ""): b.right(self.fit(c, k, a, d))
            b.right(e, .15 * k)
            for c in clean(n[3] or ""): b.right(self.fit(c, k, a, d), .15 * k)
        elif K == "acc":
            b = self.row(n[2], k); m = {"^": "\u0302", "~": "\u0303", "¯": "\u0305", "‾": "\u0305", "→": "\u20d7", "˙": "\u0307", "¨": "\u0308", "ˆ": "\u0302", "˜": "\u0303", "⃗": "\u20d7", "´": "\u0301", "`": "\u0300", "ˇ": "\u030c"}.get(n[1], n[1])
            if m == "\u0332": b.s.append((self.line(0, b.w, b.d + .2 * k), 1.)); b.d += .3 * k; b.txt += m
            elif m in self.marks: b = self.marked(b, m, k, b.txt + n[1])
            else: b.right(self.char(m, k)); self.rep.add(self.rep.missed, f"An accent mark (U+{ord(m[0]):04X}) was written after its letter instead of above it.")
        elif K == "limit":
            e, l = self.row(n[1], k), self.row(n[2], small); w = max(e.w, l.w); b.put(e, (w - e.w) / 2); b.put(l, (w - l.w) / 2, e.d + .3 * k + l.a if n[3] == "low" else -e.a - .3 * k - l.d)
        elif K in ("matrix", "rows"):
            R = [[self.row(c, k) for c in r] for r in n[1]] if K == "matrix" else [[self.row(p, k) for p in split_marks(r)] for r in n[1]]
            cols = max(map(len, R), default=0); W = [max((r[i].w for r in R if i < len(r)), default=0) for i in range(cols)]; y = 0.; H = []
            for r in R: a, d = max([c.a for c in r] + [k]), max([c.d for c in r] + [.2 * k]); H.append((a, d))
            y = -(sum(a + d for a, d in H) + .45 * k * (len(H) - 1)) / 2 - ax
            for r, (a, d) in zip(R, H):
                x = 0.; y += a
                for i, c in enumerate(r): b.put(c, x + ((W[i] - c.w) / 2 if K == "matrix" else W[i] - c.w if i % 2 == 0 and cols > 1 else 0), y); x += W[i] + (.9 * k if K == "matrix" else .3 * k)
                y += d + .45 * k
        elif K == "boxed":
            e = self.row(n[1], k); p = .4 * k; b.put(e, p); b.w += p; b.a += p; b.d += p
            b.s += [(self.line(0, b.w, -b.a), 1.), (self.line(0, b.w, b.d), 1.), (np.array([[0, -b.a], [0, b.d]]), 1.), (np.array([[b.w, -b.a], [b.w, b.d]]), 1.)]
        elif K == "br": b.w = .6 * k
        else: raise ValueError(f"unknown equation part {K}")
        b.m |= K not in ("script", "acc", "br"); return b

    def star(self, up, k):
        """The star in P* : bigger than other raised signs, or it looks like a dot."""
        b = Box()
        for c in up: b.right(self.make([np.array(q) * 1.15 for q in ([[0, -1.7], [0, -1.05]], [[-.28, -1.54], [.28, -1.2]], [[.28, -1.54], [-.28, -1.2]])], k, c), .15 * k)
        return b

    def shift(self, b, axis):
        """Centre a big symbol on the middle line of the equation."""
        o = Box(); return o.put(b, 0, (b.a - b.d) / 2 - axis)


def space(prev, c, inner=True):
    """Gap before character c, in small-letter heights. Points and commas need clear room or 0.8 looks like 08."""
    if c in ".·⋅,": return .34
    if prev in ".·⋅" or (prev == "," and c.isdigit()): return .42
    if c in BINARY or (prev in BINARY and inner and prev): return .42
    if c.isdigit() and prev.isdigit(): return .27
    if "-" in (c, prev) and prev: return .3
    return .38 if c in ";:" else .14 if c in "'’′°" else .2


def dashes(p, d, r=None):
    """Cuts a drawn line into dashes (lengths in mm: on, off, on, off ...). With r, every dash and gap comes out a little different, as by hand."""
    L = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]; d = d * 2 if len(d) % 2 else d; out, x, i = [], 0., 0
    while x < L[-1]:
        e = min(L[-1], x + d[i % len(d)] * (float(np.clip(r.normal(1, .3 if i % 2 else .24), .5, 1.75)) if r is not None else 1))
        if i % 2 == 0: u = np.r_[x, L[(L > x) & (L < e)], e]; out.append(np.c_[np.interp(u, L, p[:, 0]), np.interp(u, L, p[:, 1])])
        x = e; i += 1
    return out


def split_marks(r):
    """Word keeps '&' as alignment marks inside stacked equations."""
    out = [[]]
    for n in r:
        if n[0] == "t" and "&" in n[1]:
            for i, p in enumerate(n[1].split("&")):
                if i: out.append([])
                if p: out[-1].append(("t", p))
        else: out[-1].append(n)
    return out


def clean(s):
    """One shape per character; invisible characters go, everything visible stays."""
    from symbols import GLYPHS, SAME
    out = ""
    for c in s:
        if c in IGNORE: continue
        if c in "¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞": out += (" " if out[-1:].isdigit() else "") + unicodedata.normalize("NFKC", c).replace("⁄", "/")      # 3½ must not become 31/2
        elif c in SAME: out += SAME[c]
        elif c in GLYPHS or c in SUP or c in SUB or c.isascii(): out += c
        elif c.isspace(): out += " "
        else:
            q = unicodedata.normalize("NFKC", c); out += "".join(SAME.get(x, x) for x in (q if q != c and not q.isspace() else c))
    return out


class Pages:
    def __init__(self, hand, paper="ruled", spacing=8., pen=(.07, .13, .5), width=.42, seed=1):
        self.h, self.rep, self.paper, self.sp, self.pen, self.width = hand, hand.rep, paper, spacing, pen, width * (.85 if hand.own else 1)
        ruled = paper == "ruled"; self.L, self.Rt, self.top = (28., 200., 30.) if ruled else (20., 190., 24.); self.rows = int((297 - 14 - self.top) / spacing) + 1
        self.pages, self.k, self.X = [Box()], 0, hand.X; self.r = np.random.default_rng(seed + 7); self.tilt, self.climb = 0., .02; self.graphs, self.colours, self.neat, self.shade, self.uneven = False, True, False, False, True

    # ---- text -> pieces that stay together -> lines
    def pieces(self, items, k, spell=False):
        out, cur = [], None; h = self.h

        def end():
            nonlocal cur
            if cur is not None and (cur.w or cur.s): out.append(cur)
            cur = None
        for it in items:
            if it[0] == "text":
                for p in re.split(r"(\s+)", self.frac(clean(it[1]))):
                    if not p: continue
                    if p.isspace(): end(); out.append("gap" if len(p) < 3 else "gap" * 1); continue
                    for part in re.findall(f"[{re.escape(''.join(SUP))}]+|[{re.escape(''.join(SUB))}]+|[^{re.escape(''.join(SUP) + ''.join(SUB))}]+", p):
                        sc, m = (it[2], None) if part[0] not in SUP and part[0] not in SUB else ("sup", SUP) if part[0] in SUP else ("sub", SUB)
                        q = "".join(m[c] for c in part) if m else part
                        if sc == "sup" and set(q) <= set("*∗"): b, sc = h.star(q, k), ""
                        elif sc == "sup" and set(q) <= {"′"}: b, sc = h.word(q, k, spell), ""
                        else: b = h.word(q, k * (.66 if sc else 1), spell)
                        b.txt = part if m else b.txt; cur = cur or Box()
                        cur.put(b, cur.w + (.17 if sc or not cur.w else .2) * k if cur.w else 0, {"sup": -.85 * k, "sub": .38 * k}.get(sc, 0))
            elif it[0] in ("crossed", "spelling", "slip"):
                b = h.word(it[1], k, spell); cur = cur or Box(); gap = .2 * k if cur.w else 0
                if it[0] == "crossed": b.txt = ""; cur.right(h.cross_out(b, k), gap); end(); out.append("gap"); cur = Box(); gap = 0; b = h.word(it[2], k, spell)
                b.txt = it[2]; cur.right(h.slip(b, k) if it[0] == "slip" else b, gap)
            elif it[0] == "math":
                if len(it[1]) == 1: cur = cur or Box(); cur.right(h.row(it[1], k), .2 * k)
                else:
                    end(); parts = self.split_math(it[1])
                    for p in parts: out.append(h.row(p, k)); out.append("thin")
                    if parts: out.pop()
                    cur = out.pop() if out and isinstance(out[-1], Box) else None
            elif it[0] == "picture":
                end(); s = it[1]; w, a = s["size"]; f = min(1.25 * k / 1.75, (self.Rt - self.L) / w); b = Box(w * f, a * f * .72, a * f * .28); b.im = [(s["im"], 0, -b.a, b.w, a * f, True)]; b.txt = "[picture]"; out.append(b)
            elif it[0] == "br": end(); out.append("br")
            elif it[0] == "tab": end(); out.append("tab")
        end(); return out

    def frac(self, s): return re.sub(r"(\d)⁄(\d)", r"\1/\2", s)

    def split_math(self, nodes):
        """Long equations may break before = + − at the outer level."""
        flat = []
        for n in nodes:
            if n[0] == "t": flat += [("t", c) for c in clean(n[1])]
            else: flat.append(n)
        out, cur = [], []
        for i, n in enumerate(flat):
            if n[0] == "br": out.append(cur); cur = []; continue
            if n[0] == "t" and n[1] in "=≈≤≥⇒→" and cur and len(cur) > 0: out.append(cur); cur = []
            cur.append(n)
        return [c for c in out + [cur] if c]

    def lines(self, pcs, width, k, first=0.):
        out, cur, x, gap = [], Box(), first, 0.; cur.w = first; started = False

        def new():
            nonlocal cur, started; out.append(cur); cur = Box(); started = False
        for p in pcs:
            if isinstance(p, str):
                if p == "br": new(); gap = 0.
                elif p == "tab":
                    if started: gap = max(gap, 6 * k)
                    else: cur.w += 3 * k
                elif p == "thin": gap = max(gap, .6 * k)
                else: gap = max(gap, self.h.gap * k * self.r.normal(1, .1 * self.h.m))
                continue
            if started and cur.w + gap + p.w > width: new()
            if p.w > width:
                f = width / p.w; self.rep.add(self.rep.check, f"Something too wide for the page was made {round((1 - f) * 100)}% smaller: \"{p.txt[:50]}\""); p = p.scale(f)
            cur.put(p, cur.w + (gap if started else 0), self.r.normal(0, .03 * k * self.h.m)); started = True; gap = 0.
        if started or cur.s or cur.im: out.append(cur)
        return out

    # ---- placing on the ruled rows
    def y(self, row): return self.top + row * self.sp

    def turn_page(self): self.pages.append(Box()); self.k = 0; self.blank = -1

    def need(self, b, cell=False):
        """Ruled rows used above and below the baseline."""
        n = max(1, math.ceil((b.a + ((.45 if cell else .22) if b.m else -.18) * self.sp) / self.sp)); return n, max(0, math.ceil((b.d - (.42 if b.m else .55) * self.sp) / self.sp))

    def place(self, b, x, center=None):
        n, e = self.need(b)
        if n + e > self.rows: f = (self.rows - 1) * self.sp / (b.a + b.d); self.rep.add(self.rep.check, "One very tall item was made smaller to fit a page."); b = b.scale(f); n, e = self.need(b)
        if self.k + n + e > self.rows and self.k: self.turn_page()
        if center: x = max(self.L, (self.L + self.Rt - b.w) / 2)
        slope = self.r.normal(0, .0012 * self.h.m); t = Box(); t.put(b); lift = 0.
        if self.paper == "plain" and self.h.m:                       # unlined paper: lines climb to the right, gaps vary a little
            self.tilt = min(self.climb, self.tilt + .005); lift = float(np.clip(self.r.normal(0, .3 * self.h.m), -.6, .6)) if self.tilt > .005 else 0.
            slope = slope * .6 - self.tilt * min(1.3, self.h.m); lift += slope * (x - self.L)
        t.s = [(p + np.c_[np.zeros(len(p)), slope * p[:, 0]], w) for p, w in t.s]; t.f = [[p + np.c_[np.zeros(len(p)), slope * p[:, 0]] for p in g] for g in t.f]; t.im = [(i, a, y + slope * (a + w / 2), w, q, c) for i, a, y, w, q, c in t.im]
        self.pages[-1].put(t, x + (self.r.normal(0, .35 * self.h.m) if not center else 0), self.y(self.k + n - 1) + lift); self.k += n + e; self.deep = b.m and self.k

    def skip(self, n=1):
        if 0 < self.k < self.rows and self.k != getattr(self, "blank", -1): self.k += n; self.blank = self.k

    def stay(self, n):
        """Start a new page unless n rows are free (keeps headings and captions with what follows)."""
        if self.k and self.k + n > self.rows: self.turn_page()

    def write(self, blocks):
        for i, b in enumerate(blocks):
            nxt = blocks[i + 1] if i + 1 < len(blocks) else None; k = self.X; W = self.Rt - self.L; kind = b["k"]
            if kind == "heading":
                f = {1: 1.35, 2: 1.18}.get(b["level"], 1.08); self.skip()
                ls = self.lines(self.pieces(b["items"] if not b.get("label") else [("text", b["label"], "")] + b["items"], k * f), W, k * f); self.stay(len(ls) + 2 + (self.image_rows(nxt) if nxt and nxt["k"] in ("image", "missing") else 0))
                for l in ls:
                    y = max(.55 * k, min(l.d, .6 * k) + .15 * k); l.s.append((self.h.line(0, l.w, y), 1.05)); self.place(l, self.L)
            elif kind in ("para", "caption"):
                f = .92 if kind == "caption" else 1; ind = 7. * b.get("indent", 0); lab = Box()
                if b.get("label"): lab = self.lines(self.pieces([("text", b["label"], "")], k), W, k); lab = lab[0] if lab else Box()
                hang = max(7., lab.w + 1.2 * k) if lab.w else 0.; x0 = self.L + max(0, ind - 7. if lab.w else ind)
                ls = self.lines(self.pieces(b["items"], k * f), self.Rt - x0 - hang, k * f)
                if nxt and nxt["k"] in ("image", "missing", "table") and kind == "caption" and nxt["k"] == "table": self.stay(len(ls) + 3)
                for j, l in enumerate(ls):
                    if kind == "caption": self.place(l, 0, True); continue
                    q = Box()
                    if lab.w and j == 0: q.put(lab)
                    q.put(l, hang); self.place(q, x0)
                if kind == "caption" and nxt and nxt["k"] not in ("image", "missing", "table"): self.skip()
            elif kind == "equation":
                ls = self.lines(self.pieces(b["items"], k), W - 12, k)
                for j, l in enumerate(ls): self.place(l, self.L + (12 if j == 0 else 20))
            elif kind in ("image", "missing"): self.image(b, nxt)
            elif kind == "table": self.table(b)

    def image_size(self, b):
        W = self.Rt - self.L; H = .42 * self.rows * self.sp
        if b["k"] == "image": iw, ih = b["im"].size; w, h = b["size"] or (iw * 25.4 / 130, ih * 25.4 / 130); h = w * ih / iw if abs(h / w * iw / ih - 1) > .02 else h
        else: w, h = b["size"] or (60, 30)
        f = min(1, W / w, H / h); return w * f, h * f

    def image_rows(self, b): return math.ceil((self.image_size(b)[1] + .6 * self.sp) / self.sp)

    def picture_box(self, b, w, h):
        o = Box(w, h, 0)
        if b["k"] == "image" and b.get("art") and b.get("hand", self.graphs): o.put(self.h.sketch(b["art"], w, h, None if self.colours else self.pen, self.shade, self.uneven), 0, -h); o.w, o.a, o.d = w, h, 0
        elif b["k"] == "image": o.im = [(b["im"], 0, -h, w, h, False)]
        else:
            o.s = [(self.h.line(0, w, -h), 1.), (self.h.line(0, w, 0), 1.), (np.array([[0, -h], [0., 0]]), 1.), (np.array([[w, -h], [w, 0.]]), 1.)]
            t = self.lines(self.pieces([("text", "picture missing: see report", "")], .7 * self.X, True), w - 4, .7 * self.X)
            for i, l in enumerate(t): o.put(l, 2, -h + 6 * (i + 1))
        o.txt = ""; return o

    def image(self, b, nxt):
        self.tilt = 0.      # text below a level picture starts level again
        w, h = self.image_size(b); n = self.image_rows(b); self.stay(n + (1 + len(text_len(nxt)) if nxt and nxt["k"] == "caption" else 0))
        self.pages[-1].put(self.picture_box(b, w, h), (self.L + self.Rt - w) / 2, self.y(self.k - 1) + (n * self.sp + h) / 2 + .1 * self.sp); self.k += n

    def table(self, t):
        self.tilt = 0.; line = (lambda a, b, y: np.array([[a, y], [b, y]], float)) if self.neat else self.h.line; lean = 0. if self.neat else .15
        rows = t["rows"]; cols = max(sum(c["span"] for c in r) for r in rows); k = .95 * self.X; pad = 2.; W = self.Rt - self.L
        cell = lambda c: [(b, self.pieces(([("text", b["label"], ""), ("text", " ", "")] if b.get("label") else []) + b["items"], k)) if "items" in b else (b, None) for b in self.flat(c["blocks"])]
        P = [[cell(c) for c in r] for r in rows]; want, least = [10.] * cols, [8.] * cols

        def natural(ps):
            best = x = 0.
            for p in ps or []: x = 0. if p == "br" else x + (p.w if isinstance(p, Box) else 1.1 * self.h.gap * k); best = max(best, x)
            return best
        for r, pr in zip(rows, P):
            i = 0
            for c, pc in zip(r, pr):
                if c["span"] == 1:
                    for b, ps in pc:
                        a, m = (natural(ps), max([p.w for p in ps if isinstance(p, Box)] or [0])) if ps is not None else (min(60, self.image_size(b)[0]), 20)
                        want[i], least[i] = max(want[i], a + 2 * pad + 1.5), max(least[i], m + 2 * pad + 1)
                i += c["span"]
        if sum(want) > W:
            extra = [a - b for a, b in zip(want, least)]; room = W - sum(least)
            want = [b + max(0, room) * e / (sum(extra) or 1) for b, e in zip(least, extra)]
            if sum(want) > W: want = [w * W / sum(want) for w in want]
        X = np.r_[0, np.cumsum(want)]; x0 = self.L + min(4., W - X[-1]); self.stay(min(4, len(rows) + 1)); off = .42 * self.sp; self.k += 1 if not self.k or getattr(self, "deep", False) == self.k else 0; top = True
        for ri, (r, pr) in enumerate(zip(rows, P)):
            cont, i, n = [], 0, 1
            for c, pc in zip(r, pr):
                w = X[min(cols, i + c["span"])] - X[i] - 2 * pad; body = []; used = 0
                for b, ps in pc:
                    if ps is None:
                        iw, ih = self.image_size(b); f = min(1, w / iw, 60 / ih); m = math.ceil((ih * f + 3) / self.sp); body.append((self.picture_box(b, iw * f, ih * f), used + m - 1, -.05 * self.sp + off)); used += m
                    else:
                        for l in self.lines(ps, w, k): a, e = self.need(l, True); body.append((l, used + a - 1, 0.)); used += a + e
                n = max(n, used); cont.append((i, c, body)); i += c["span"]
            if n > self.rows - 1: self.rep.add(self.rep.missed, "A table row is taller than a page, so its end is cut off. Split that row in Word.")
            if self.k + n > self.rows: self.turn_page(); self.k = 1; top = True
            pg, y0, y1 = self.pages[-1], self.y(self.k - 1) + off, self.y(self.k + n - 1) + off; g = Box()
            if top: g.s.append((line(0, X[-1], 0), .9)); top = False
            for i, c, body in cont:
                a, b = X[i], X[min(cols, i + c["span"])]
                if i == 0: g.s.append((np.array([[a, 0], [a + self.r.normal(0, lean * self.h.m), y1 - y0]]), .9))
                g.s.append((np.array([[b, 0], [b + self.r.normal(0, lean * self.h.m), y1 - y0]]), .9)); below = False
                if ri + 1 < len(rows):
                    j = 0
                    for q in rows[ri + 1]: below = below or (j == i and q["cont"]); j += q["span"]
                if not below: g.s.append((line(a, b, y1 - y0), .9))
                for l, rr, dy in body: g.put(l, a + pad, self.sp * (rr + 1) - off + dy)
            pg.put(g, x0, y0); self.k += n
        self.skip()

    def flat(self, blocks):
        for b in blocks:
            if b["k"] == "table":
                self.rep.add(self.rep.check, "A table inside a table was written as lines of text in its cell.")
                for r in b["rows"]: yield dict(k="para", items=sum([[("text", " ; ", "")] * bool(i) + q.get("items", []) for i, q in enumerate(x for c in r for x in c["blocks"])], []))
            else: yield b

    # ---- PDF
    def save(self, path):
        import io, pymupdf
        from PIL import Image
        mm = 72 / 25.4; doc = pymupdf.open(); P = pymupdf.Point
        for pg in self.pages:
            p = doc.new_page(width=210 * mm, height=297 * mm)
            if self.paper == "ruled":
                s = p.new_shape()
                for r in range(self.rows): s.draw_line(P(0, self.y(r) * mm + 1), P(210 * mm, self.y(r) * mm + 1))
                s.finish(color=(.68, .8, .93), width=.5); s.draw_line(P(24 * mm, 0), P(24 * mm, 297 * mm)); s.finish(color=(.93, .6, .62), width=.6); s.commit()
            for im, x, y, w, h, ink in pg.im:
                im = im.convert("RGBA")
                if ink: g = np.array(Image.alpha_composite(Image.new("RGBA", im.size, "white"), im).convert("L")); a = np.empty((*g.shape, 4), np.uint8); a[..., :3] = [int(v * 255) for v in self.pen]; a[..., 3] = 255 - g; im = Image.fromarray(a, "RGBA")
                else: im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im).convert("RGB")
                lim = 2200 / max(im.size); im = im.resize((max(1, int(im.width * lim)), max(1, int(im.height * lim))), Image.Resampling.LANCZOS) if lim < 1 else im
                f = io.BytesIO(); im.save(f, "PNG"); p.insert_image(pymupdf.Rect(x * mm, y * mm, (x + w) * mm, (y + h) * mm), stream=f.getvalue(), keep_proportion=False)
            s = p.new_shape()
            for q, t in pg.s:
                if len(q) < 2 or np.ptp(q, 0).max() < .05: q = np.vstack([q[:1], q[:1] + [.12, .05]])
                s.draw_polyline([P(*v) for v in q * mm]); s.finish(color=self.pen, width=self.width * t * mm, lineCap=1, lineJoin=1, closePath=False)
            for q, kind, t, c in pg.g:
                if kind == "fill" and len(q) > 2: s.draw_polyline([P(*v) for v in q * mm]); s.finish(color=c, fill=c, width=.2 * mm, lineJoin=1, closePath=True); continue
                if len(q) < 2 or np.ptp(q, 0).max() < .05: q = np.vstack([q[:1], q[:1] + [.12, .05]])
                s.draw_polyline([P(*v) for v in q * mm]); s.finish(color=c, width=self.width * t * mm, lineCap=1, lineJoin=1, closePath=False)
            for g in pg.f:
                for q in g: s.draw_polyline([P(*v) for v in q * mm])
                s.finish(color=None, fill=self.pen, even_odd=True, closePath=True)
            s.commit()
        doc.save(path, garbage=4, deflate=True); return len(self.pages)


def text_len(b):
    from readers import text_of
    return [0] * (1 + len(text_of(b)) // 60)


def all_words(blocks, hand):
    """Every word PenGPT will be asked to write."""
    out = []

    def go(items):
        for i in items:
            if i[0] == "text" and True:
                before = ""
                for run in re.findall(r"[A-Za-z]+|[^A-Za-z]", clean(i[1])):
                    if hand.by_model(run, before): out.append(run)
                    before = run
            elif i[0] in ("crossed", "spelling", "slip"): out.extend(w for w in ({i[1], i[2]} if i[0] == "crossed" else {i[1]}) if hand.by_model(w))
    for b in blocks:
        if "items" in b: go(b["items"]); go([("text", b.get("label") or "", "")])
        if b["k"] == "table":
            for r in b["rows"]:
                for c in r: out += all_words(c["blocks"], hand)
    return out


def written(blocks):
    """What should be on the page, without spaces: compared with what was really drawn."""
    from readers import text_of
    return re.sub(r"\s", "", clean(text_of(blocks)))


def make_pdf(blocks, out, report, bank, pen_dir, model, style="f912z", paper="ruled", pen=(.07, .13, .5), size=2.3, spacing=8., neatness=.5, seed=1, letters_only=False, graphs=False, graph_colours=True, neat_tables=False, shade=False, uneven_dashes=True, crossed=0, spelling=0, slips=0, progress=print):
    from collections import Counter
    from symbols import GLYPHS, MARKS, SAME
    import slips as mistakes
    plan, done = mistakes.plan(blocks, crossed, spelling, slips, seed)
    h = Hand(style, bank, GLYPHS, MARKS, SAME, report, pen_dir, model, size, neatness, seed)
    if not letters_only and not h.own: h.prepare(all_words(plan, h), progress)
    p = Pages(h, paper, spacing, pen, seed=seed); p.graphs, p.colours, p.neat, p.shade, p.uneven = graphs, graph_colours, neat_tables, shade, uneven_dashes; p.write(plan); n = p.save(out)
    text = lambda s: Counter(c for c in unicodedata.normalize("NFKC", s) if not c.isspace())
    want, got = text(written([b for b in blocks])), text("".join(b.txt for b in p.pages))
    drawn = sum(b["k"] == "image" and bool(b.get("art")) and b.get("hand", graphs) for b in blocks)
    if drawn:
        report.info = [t for t in report.info if "text inside a picture stays printed" not in t]; report.add(report.check, f"{drawn} graph(s) were drawn by hand. Compare their labels and values with your file.")
    kept = sum(b["k"] == "image" and not b.get("art") for b in blocks)
    if graphs and kept: report.add(report.info, f"{kept} picture(s) are photos or image files, not lines, so they stay printed.")
    left, redone = [f"{a} ({b})" for k, a, b in done if k == "spelling"], [b for k, a, b in done if k == "crossed"]
    if left: report.add(report.check, f"{len(left)} word(s) were misspelled on purpose, with the right word in brackets: {', '.join(left)}")
    if redone: report.add(report.info, f"{len(redone)} word(s) were crossed out and written again: {', '.join(redone)}")
    p.want, p.got = want, got; lost = {c: k for c, k in ((c, want[c] - got[c]) for c in want) if k > 0 and c not in "&"}
    if lost: report.add(report.missed, "Some characters in your file were not drawn: " + ", ".join(f"{c} x{k}" for c, k in lost.items()))
    progress(f"Done: {n} page(s), {sum(got.values())} characters drawn. {h.stats['pengpt']} words by PenGPT."); return p
