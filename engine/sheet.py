"""The handwriting sheet: prints it, reads photos or scans of it, and turns the letters into a handwriting style. Works offline.

Each page has four square markers (ArUco) in its corners. They say which page it is and where every box lies, however the photo was taken."""
import io, math, re
import cv2
import numpy as np
from symbols import GLYPHS

LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
PAGES = [
    ("Letters and numbers", list(LETTERS)),
    ("Punctuation and maths", list(".,:;!?'\"()[]{}/\\|-_&@#%$₹*+−×÷=≠≈≡<>≤≥±∓∝∞°′√∫∮∑∏∂∇∴∵∠⊥∥∈∉∪∩→←↔⇒")),
    ("Greek and more maths", list("αβγδεζηθικλμνξπρστυφχψωϑΓΔΘΛΞΠΣΦΨΩℓħ⊂⊃⊆⊇∀∃∅∧∨¬⟨⟩⇔↦⊗⊕ℝℂℕℤℒℱ")),
    ("Engineering and drawing signs", list("⌀⌖⏥⌭⌒⌓⏤⌯↗⌰⌴⌵↧ⓂⓁ∡∟℄□△▽○◇⏚∿⎓⚡℧↑↓⇐⇑⇓⇌↺↻↘•⋯⋮⋱✓✗†‡≜≐≲≳≪≫≅∼‖‰€£§★")),
]
SENTENCE = "the quick brown fox jumps over the lazy dog"
CW, CH, X0, Y0, COLS, LABEL, BOX = 48.5, 13.6, 8., 23., 4, 9., 12.9      # millimetres: one character's cell, its label, one writing box
BASE, XH = 7.9, 3.6                                                      # where the base line and the top of small letters are in a box
SAY = (8., 247., 194., 24.)                                              # the box for the sentence on page 1
MARK, INSET, PX = 11., 7., 16                                            # marker size, distance from the paper edge, pixels per mm when reading
DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
CORNERS = [(INSET, INSET), (210 - INSET - MARK, INSET), (210 - INSET - MARK, 297 - INSET - MARK), (INSET, 297 - INSET - MARK)]
assert all(len(set(c)) == len(c) <= 64 for _, c in PAGES)


class Unreadable(ValueError):
    """The photo cannot be used; the text says what to do."""


def place(i):
    """Top left corner of character i's first writing box, in mm."""
    return X0 + i % COLS * CW + LABEL, Y0 + i // COLS * CH + .5


def make_sheet(path, pages=(0, 1, 2, 3)):
    import pymupdf
    from matplotlib import font_manager
    font = pymupdf.Font(fontfile=font_manager.findfont("DejaVu Sans")); mm = 72 / 25.4; doc = pymupdf.open(); R = lambda x, y, w, h: pymupdf.Rect(x * mm, y * mm, (x + w) * mm, (y + h) * mm)
    sym = next((f for f in ("C:/Windows/Fonts/seguisym.ttf",) if __import__("os").path.exists(f)), None); extra = pymupdf.Font(fontfile=sym) if sym else font
    for n in pages:
        title, chars = PAGES[n]; p = doc.new_page(width=210 * mm, height=297 * mm); s = p.new_shape(); t = pymupdf.TextWriter(p.rect)
        for c, (x, y) in enumerate(CORNERS): p.insert_image(R(x, y, MARK, MARK), stream=cv2.imencode(".png", cv2.aruco.generateImageMarker(DICT, n * 4 + c, 240))[1].tobytes())
        t.append((21 * mm, 11.5 * mm), f"My handwriting, page {n + 1} of {len(PAGES)}: {title}", font=font, fontsize=11)
        t.append((21 * mm, 16.8 * mm), "Use a dark, thin pen and write your normal way, a little larger. Small letters fit between the two side marks; keep loops like e and a open.", font=font, fontsize=6.6)
        for i, c in enumerate(chars):
            x, y = place(i); f = font if font.has_glyph(ord(c)) else extra; size = 13; w = f.text_length(c, size) / mm
            t.append(((x - LABEL + max(.4, (LABEL - 1.2 - w) / 2)) * mm, (y + 8.4) * mm), c, font=f, fontsize=size)
            if c in LETTERS and c.lower() in "cosuvwxzpkjiy" and not c.isdigit(): t.append(((x - LABEL + .6) * mm, (y + 11.9) * mm), "capital" if c.isupper() else "small", font=font, fontsize=5)
            elif c in "0OlI1": t.append(((x - LABEL + .6) * mm, (y + 11.9) * mm), {"0": "zero", "l": "small L", "I": "capital i", "1": "one"}.get(c, ""), font=font, fontsize=5)
            for k in range(3): s.draw_rect(R(x + k * BOX, y, BOX, CH - 1))
        s.finish(color=(.72, .72, .74), width=.5)
        for i in range(len(chars)):
            x, y = place(i)
            for k in range(4):
                for v in (BASE, BASE - XH): s.draw_line(pymupdf.Point((x + k * BOX - .55) * mm, (y + v) * mm), pymupdf.Point((x + k * BOX + .55) * mm, (y + v) * mm))
        s.finish(color=(.25, .25, .3), width=.7)
        if n == 0:
            s.draw_rect(R(*SAY)); s.finish(color=(.72, .72, .74), width=.5); t.append(((SAY[0] + 1.5) * mm, (SAY[1] + 3.6) * mm), f"Now write this on one line, with your normal spaces:  {SENTENCE}", font=font, fontsize=7.5)
            s.draw_line(pymupdf.Point((SAY[0] + .1) * mm, (SAY[1] + 16) * mm), pymupdf.Point((SAY[0] + 1.6) * mm, (SAY[1] + 16) * mm)); s.finish(color=(.25, .25, .3), width=.7)
        t.append((21 * mm, 283 * mm), "One good example is enough, three look more natural. Skip any you never use. Made a mistake? Scribble over it and use the next box.", font=font, fontsize=6)
        t.append((21 * mm, 287 * mm), "Use this only for your own handwriting. Photo: lay the page flat in good light and keep all four corner squares in view.", font=font, fontsize=6)
        s.commit(); t.write_text(p)
    doc.save(path, garbage=4, deflate=True)


# ---------------------------------------------------------------- reading
def pictures(name, data):
    """One picture per page from a photo or a scanned PDF."""
    if name.lower().endswith(".pdf"):
        import pymupdf
        with pymupdf.open(stream=data, filetype="pdf") as d: out = [cv2.imdecode(np.frombuffer(p.get_pixmap(dpi=250).tobytes("png"), np.uint8), cv2.IMREAD_COLOR) for p in list(d)[:12]]
    elif name.lower().endswith((".heic", ".heif")): raise Unreadable("This photo is in the iPhone HEIC format. Save or send it as JPG, then add it again.")
    else: out = [cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)]
    if not out or any(i is None for i in out): raise Unreadable("This file is not a picture that can be opened. Use a JPG or PNG photo, or a scanned PDF.")
    return out


def flatten(im):
    """Finds the four corner squares and returns (page number, the page seen straight from above, dark ink = high values)."""
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY); p = cv2.aruco.DetectorParameters(); p.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX; best = {}
    for size in (1600, 2600, 1000):
        k = min(1., size / max(g.shape)); small = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        for v in (small, cv2.createCLAHE(3, (8, 8)).apply(small)):
            c, ids, _ = cv2.aruco.ArucoDetector(DICT, p).detectMarkers(v)
            for q, i in zip(c, ids.ravel() if ids is not None else []):
                if i < 4 * len(PAGES): best.setdefault(int(i), q[0] / k)
        if len(best) >= 4: break
    if not best: raise Unreadable("No corner squares were found. Use a photo of the handwriting sheet, with all four corner squares in view and in focus.")
    n = max({i // 4 for i in best}, key=lambda n: sum(i // 4 == n for i in best)); have = {i % 4: q for i, q in best.items() if i // 4 == n}
    if len(have) < 4: raise Unreadable(f"Page {n + 1}: the {' and '.join(('top left', 'top right', 'bottom right', 'bottom left')[c] for c in range(4) if c not in have)} corner square cannot be seen. Take the photo again with all four corners in view.")
    src = np.vstack([have[c] for c in range(4)]); dst = np.vstack([np.array([(x, y), (x + MARK, y), (x + MARK, y + MARK), (x, y + MARK)]) * PX for x, y in CORNERS]).astype(np.float32); H, _ = cv2.findHomography(src.astype(np.float32), dst, cv2.RANSAC, 6.)
    side = min(np.hypot(*(q[1] - q[0])) for q in have.values()) / MARK
    if side < 5: raise Unreadable(f"Page {n + 1}: the photo is too small to read the pen lines. Move closer or use a higher quality setting.")
    flat = cv2.warpPerspective(im, H, (210 * PX, 297 * PX), flags=cv2.INTER_AREA if side > PX else cv2.INTER_CUBIC, borderValue=(255, 255, 255)).min(axis=2).astype(np.float32)
    light = cv2.GaussianBlur(cv2.dilate(cv2.resize(flat, None, fx=.125, fy=.125, interpolation=cv2.INTER_AREA), np.ones((9, 9))), (0, 0), 6); light = cv2.resize(light, (flat.shape[1], flat.shape[0])); return n, 1 - np.clip(flat / np.maximum(light, 1), 0, 1)


def level(dark, chars):
    """How dark a pixel must be to count as pen, found from this page's own ink."""
    v = np.concatenate([dark[int((y + 1) * PX):int((y + CH - 2) * PX):2, int((x + 1) * PX):int((x + 3 * BOX - 1) * PX):2].ravel() for x, y in (place(i) for i in range(len(chars)))]); noise = float(np.percentile(v, 50) + 4 * (np.percentile(v, 50) - np.percentile(v, 16)) + .05); ink = v[v > max(noise, .16)]
    if len(ink) < 300: return .3
    t, _ = cv2.threshold((ink * 255).astype(np.uint8).reshape(-1, 1), 0, 255, cv2.THRESH_OTSU); return float(np.clip(min(t / 255, .55 * np.percentile(ink, 90)), max(.14, noise), .5))


def ink_in(dark, x, y, w, h, t):
    """The pen strokes in one box as a mask, without specks and printed marks. Second value: does it run over the edge?"""
    m = (dark[int(y * PX):int((y + h) * PX), int(x * PX):int((x + w) * PX)] > t).astype(np.uint8); n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8); keep = np.zeros_like(m); H, W = m.shape; cut = False
    for i in range(1, n):
        a, b, c, d, area = st[i]; edge = a <= 1 or b <= 1 or a + c >= W - 1 or b + d >= H - 1
        if area < .1 * PX * PX or (edge and max(c, d) < 1.3 * PX): continue
        if edge and (area / (c * d) > .5 and min(c, d) < .5 * PX): continue                       # a piece of the printed box line
        keep[lab == i] = 1; cut |= edge
    return loops(keep, dark[int(y * PX):int(y * PX) + H, int(x * PX):int(x * PX) + W]), cut


def holes(m):
    """How many closed loops a shape has (tiny pinholes do not count), and how many separate parts."""
    n, _, st, _ = cv2.connectedComponentsWithStats(np.pad(1 - m, 1, constant_values=1), connectivity=4); return int((st[1:, 4] > .03 * PX * PX).sum()) - 1, cv2.connectedComponents(m, connectivity=8)[0]


def loops(m, dark):
    """Opens small loops (e, a, g ...) that filled up in a soft photo: their middle is a little lighter than the pen line around it."""
    if not m.any(): return m
    top = cv2.dilate(cv2.GaussianBlur(dark, (0, 0), .8) * m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(.45 * PX) + 1,) * 2)); h0, p0 = holes(m); best = m
    for q in (.7, .76, .82, .87, .91):
        v = (m > 0) & (dark > q * top); v = v.astype(np.uint8); h, p = holes(v)
        if h > h0 and p <= p0: best, h0 = v, h
    return best


def thin(m):
    """Zhang-Suen: wears the ink down to a line one pixel wide."""
    m = np.pad(m.astype(np.uint8), 1)
    while True:
        gone = 0
        for step in (0, 1):
            p = [np.roll(m, s, (0, 1)) for s in ((1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1))]; b = sum(p); a = sum((p[i] == 0) & (p[(i + 1) % 8] == 1) for i in range(8))
            c, d = (p[0] * p[2] * p[4], p[2] * p[4] * p[6]) if not step else (p[0] * p[2] * p[6], p[0] * p[4] * p[6]); k = (m == 1) & (b >= 2) & (b <= 6) & (a == 1) & (c == 0) & (d == 0); gone += k.sum(); m[k] = 0
        if not gone: break
    p = [np.roll(m, s, (0, 1)) for s in ((1, 0), (0, -1), (-1, 0), (0, 1))]                          # stairs: drop corner pixels that are not needed
    for y, x in zip(*np.nonzero(m)):
        for (a, b) in (((-1, 0), (0, 1)), ((0, 1), (1, 0)), ((1, 0), (0, -1)), ((0, -1), (-1, 0))):
            if m[y + a[0], x + a[1]] and m[y + b[0], x + b[1]] and not any(m[y - u, x - v] for u, v in (a, b, (a[0] + b[0], a[1] + b[1]))): m[y, x] = 0; break
    return m[1:-1, 1:-1].astype(bool)


def trace(m):
    """Centre line of the ink as smooth pen strokes, in pixels."""
    m = np.pad(m.astype(np.float32), 6); m = cv2.GaussianBlur(m, (0, 0), 1.) > .5
    if not m.any(): return []
    k = thin(m); parts, lab, _, mid = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    for i in range(1, parts):                                      # a dot can wear away completely: keep its middle
        if not k[lab == i].any(): k[int(round(mid[i][1])), int(round(mid[i][0]))] = True
    thick = cv2.distanceTransform(m.astype(np.uint8), cv2.DIST_L2, 5); n8 = np.ones((3, 3), np.float32)
    deg = cv2.filter2D(k.astype(np.float32), -1, n8, borderType=cv2.BORDER_CONSTANT) - 1; joint = k & (deg > 2.5); jn, jl, _, cen = cv2.connectedComponentsWithStats(joint.astype(np.uint8), connectivity=8); rn, rl = cv2.connectedComponents((k & ~joint).astype(np.uint8), connectivity=8); segs = []
    for r in range(1, rn):
        P = {tuple(p) for p in np.argwhere(rl == r)}; near = lambda p: [q for q in ((p[0] + a, p[1] + b) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b) if q in P]; start = next((p for p in sorted(P) if len(near(p)) <= 1), min(P)); path, left = [start], P - {start}
        while True:
            nx = sorted((q for q in near(path[-1]) if q in left), key=lambda q: abs(q[0] - path[-1][0]) + abs(q[1] - path[-1][1]))
            if not nx: break
            path.append(nx[0]); left.discard(nx[0])
        ends = [None, None]
        for e, p in enumerate((path[0], path[-1])):
            js = jl[max(0, p[0] - 1):p[0] + 2, max(0, p[1] - 1):p[1] + 2]; js = js[js > 0]
            if len(js) and not (e and ends[0] == js[0] and len(path) < 4): ends[e] = int(js[0])
        at = lambda j: (cen[j][1], cen[j][0]); pts = ([at(ends[0])] if ends[0] else []) + path + ([at(ends[1])] if ends[1] else [])
        if ends == [None, None] and len(path) > 12 and np.hypot(*np.subtract(path[0], path[-1])) < 3.5: pts.append(path[0])
        if (ends[0] is None) != (ends[1] is None):                 # a real stroke sticks out of the ink around its crossing; a spur does not
            j = at(ends[0] or ends[1]); tip = path[-1] if ends[0] else path[0]
            if np.hypot(tip[0] - j[0], tip[1] - j[1]) < 1.02 * thick[int(round(j[0])), int(round(j[1]))]: continue
        segs.append([ends, np.array(pts, float)])
    for j in range(1, jn):                                         # lines that run straight through a crossing become one stroke
        while True:
            c = [(a, e) for a, s in enumerate(segs) for e in (0, 1) if s[0][e] == j]; best = None
            for x in range(len(c)):
                for y in range(x + 1, len(c)):
                    (a, e), (b, f) = c[x], c[y]
                    if a == b: continue
                    d = lambda i, g: (lambda p: p[min(len(p) - 1, 9)] - p[0])(segs[i][1] if g == 0 else segs[i][1][::-1]); u, v = d(a, e), d(b, f); q = -(u @ v) / (np.hypot(*u) * np.hypot(*v) + 1e-9)
                    if q > .5 and (best is None or q > best[0]): best = (q, a, e, b, f)
            if not best: break
            _, a, e, b, f = best; A, B = segs[a], segs[b]; pa = A[1] if e == 1 else A[1][::-1]; pb = B[1] if f == 0 else B[1][::-1]; segs = [s for i, s in enumerate(segs) if i not in (a, b)] + [[[A[0][1 - e], B[0][1 - f]], np.vstack([pa, pb[1:]])]]
    w = np.exp(-np.arange(-7, 8) ** 2 / (2 * 2.4 ** 2)); w /= w.sum(); out = []
    for _, p in segs:
        q = np.c_[tuple(np.convolve(np.pad(p[:, i], 7, mode="edge"), w, "valid") for i in (1, 0))]
        if len(p) > 2: q[0], q[-1] = p[0][::-1], p[-1][::-1]
        out.append(q - 6)
    if not out: y, x = np.argwhere(m).mean(0) - 6; out = [np.array([[x, y], [x + 1, y + 1]])]
    return out


def read_page(im):
    """One photographed page -> dict(page, chars={c: [strokes in mm, base line at y = 0]}, notes, spacing)."""
    n, dark = flatten(im); chars = PAGES[n][1]; t = level(dark, chars); got, notes = {}, []
    for i, c in enumerate(chars):
        x, y = place(i); good = []
        for k in range(3):
            pad = .85; m, cut = ink_in(dark, x + k * BOX + pad, y + pad, BOX - 2 * pad, CH - 1 - 2 * pad, t); area = int(m.sum())
            if area < .1 * PX * PX: continue
            if area > .3 * m.size: notes.append(f"{c}: box {k + 1} is scribbled over, so it was skipped."); continue
            s = [(q / PX + [pad, pad - BASE]) for q in trace(m)]
            if cut: notes.append(f"{c}: box {k + 1} runs over the edge. Check it.")
            if s: good.append([np.round(q, 3) for q in s])
        if good: got[c] = good
    off, small = filled(got); notes += [f"{c}: version {k + 1} has a loop that filled with ink, so it is left out." for c, k in sorted(off)]
    if small: notes.append(f"{' '.join(small)}: the loop looks open or filled in every version. If it should be closed, write it larger and add the photo again.")
    return dict(page=n, chars=got, off=off, notes=notes, spacing=spacing(dark, t) if n == 0 else None)


def loose(s):
    """How many closed loops a traced letter has when it is drawn with a normal pen."""
    q = np.vstack(s); k = 60 / max(np.ptp(q[:, 1]), .3); m = np.zeros((110, max(60, int(np.ptp(q[:, 0]) * k) + 45)), np.uint8)
    for p in s: cv2.polylines(m, [np.round((np.asarray(p) - q.min(0)) * k + 20).astype(np.int32)], False, 1, 4)
    return cv2.connectedComponents(1 - m, connectivity=4)[0] - 2


def filled(chars):
    """Versions whose loop filled up while another version of the same letter kept it, and letters where every version lost it."""
    off, small = [], []
    for c, need in dict.fromkeys("abdegopqADOPQR0469", 1).items() | {"B": 2, "8": 2}.items():
        n = [loose(s) for s in chars.get(c, [])]
        if n and max(n) >= 1: off += [(c, k) for k, v in enumerate(n) if v < min(max(n), need)]
        elif n and c in "eo0": small.append(c)
    return off, sorted(small)


def spacing(dark, t):
    """Gaps in the written sentence, in mm: between words and between letters."""
    x, y, w, h = SAY; m, _ = ink_in(dark, x + 2.2, y + 5, w - 3, h - 5.8, t); n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8); cols = np.nonzero(m.any(0))[0]
    if len(cols) < 20 * PX: return None
    gaps = sorted((b - a) / PX for a, b in zip(cols, cols[1:]) if b - a > 1); words = SENTENCE.count(" "); pen = 2 * float(np.median(cv2.distanceTransform(m, cv2.DIST_L2, 5)[thin(m)])) / PX
    if len(gaps) < words: return None
    word, letter = gaps[-words:], gaps[:-words]                    # measured from ink to ink; the writer counts from the middle of one line to the next
    return dict(word=float(np.median(word)) + pen, letter=(float(np.median(letter)) if len(letter) > 5 else 0.) + pen, clear=word[0] > 1.25 * (letter[-1] if letter else 0) and word[0] > .8)


# ---------------------------------------------------------------- photo letters -> a style the writer can use
FLOOR, DEEP = set("abcdefhiklmnorstuvwxz" + LETTERS[26:]), set("gjpqy")


def simplify(p, tol=.012):
    keep, todo = {0, len(p) - 1}, [(0, len(p) - 1)]
    while todo:
        i, j = todo.pop()
        if j - i < 2: continue
        d = p[j] - p[i]; q = p[i + 1:j] - p[i]; L = d @ d; t = np.clip(q @ d / L, 0, 1) if L else np.zeros(len(q)); e = np.hypot(*(q - t[:, None] * d).T); k = int(e.argmax())
        if e[k] > tol: keep.add(i + 1 + k); todo += [(i, i + 1 + k), (i + 1 + k, j)]
    return p[sorted(keep)]


def build(chars, space=None, spare=None):
    """{character: [versions]} in mm -> one entry for bank.json. spare: a bank entry that lends letters that are missing."""
    from writer import parse
    box = lambda s: (lambda q: (q.min(0), q.max(0)))(np.vstack(s)); high = lambda cs: [box(s)[1][1] - box(s)[0][1] for c in cs for s in chars.get(c, [])]; xh = high("aceimnorsuvwxz".replace("i", ""))
    if len(xh) < 6: raise Unreadable("There are too few small letters to work out your letter size. Fill in at least the small letters on page 1.")
    X = float(np.median(xh)); ratio = lambda cs, lo, hi, d: float(np.clip(np.median(v) / X, lo, hi)) if len(v := high(cs)) > 2 else d; tall, cap, num = ratio("bdhkl", 1.5, 2.5, 1.95), ratio("ABDEFGHKLMNPRTUVXZ", 1.35, 2.4, 1.75), ratio("0123456789", 1.2, 2.3, 1.6); out = {}
    for c, versions in chars.items():
        vs = []
        for s in versions:
            lo, hi = box(s); h, w = max(hi[1] - lo[1], .2), max(hi[0] - lo[0], .2); k = 1 / X; up = -hi[1] * k
            if c in LETTERS:
                want = 1 if c in "aceimnorsuvwxz" and c != "i" else tall if c in "bdhkl" else cap if c.isupper() else num if c.isdigit() else None
                if want: k = (want / h) * (1 / X * h / want) ** .4                                   # mostly the usual size, partly this one's own
                up = 0. if c in FLOOR and abs(hi[1]) < 1.7 else -hi[1] * k                           # letters stand on the line; tails keep their place
                if c in DEEP: up = (1.45 if c == "j" else 1.) - h * k                                  # top of the bowl at small-letter height
                if c == "f" and hi[1] > .8: up = -hi[1] * k
            elif c in GLYPHS:                                      # signs take the size and height that the writer expects
                g = np.vstack(parse(GLYPHS[c])); a, b = g.min(0), g.max(0); flat = (b[0] - a[0]) > 1.5 * (b[1] - a[1]); k = (b[0] - a[0]) / w if flat else (b[1] - a[1]) / h; k = float(np.clip(k, .3 / X, 2.6 / X)) if c not in ".·:;⋯⋮⋱∴∵" else (b[1] - a[1] + b[0] - a[0]) / (h + w)
                up = -(a[1] + b[1]) / 2 - h * k / 2
            vs.append([simplify((p - [lo[0], hi[1]]) * k - [0, up]).round(2).tolist() for p in s])
        out[c] = vs
    lean = [math.degrees(math.atan2(p[0][0] - p[-1][0], abs(p[-1][1] - p[0][1]) + 1e-6)) * (1 if p[0][1] < p[-1][1] else -1) for c in "lhbkdtLTIHEFBDPR1" for s in chars.get(c, []) for p in [max(s, key=lambda q: np.ptp(q[:, 1]))] if np.ptp(p[:, 1]) > 1.2 * X and np.ptp(p[:, 0]) < .6 * np.ptp(p[:, 1])]
    lean = float(np.clip(np.median(lean), -25, 35)) if len(lean) > 3 else 0.; borrowed = []
    for c, vs in (spare or {}).items():
        if c in out or c not in LETTERS: continue
        borrowed.append(c); a = math.tan(math.radians(lean)); out[c] = [[(np.array(p) @ np.array([[1, 0], [-a, 1]])).round(2).tolist() for p in s] for s in vs]
    gap, letter = (float(np.clip(space["word"] / X, .9, 3.)), float(np.clip(space["letter"] / X, .06, .45))) if space and space.get("clear") else (1.5, .2)
    out["_own"] = dict(gap=round(gap * 1.05, 2), letter=round(letter, 2), lean=round(lean, 1), borrowed="".join(borrowed)); return out


def alike(entry, n=24):
    """Letters of this handwriting that could be mistaken for each other, e.g. G and C."""
    def image(s):
        q = np.vstack([np.array(p) for p in s]); lo, size = q.min(0), max(np.ptp(q, 0).max(), .3); m = np.zeros((n + 8, n + 8), np.uint8); off = (n - np.ptp(q, 0) / size * (n - 1)) / 2 + 4
        for p in s: cv2.polylines(m, [np.round(((np.array(p) - lo) / size * (n - 1) + off)).astype(np.int32)], False, 1, 1)
        return m, cv2.distanceTransform(1 - m, cv2.DIST_L2, 3)
    far = lambda a, b: max((b[1][a[0] > 0]).mean(), (a[1][b[0] > 0]).mean()); out = []
    for pair in "GC G6 BD B8 D0 O0 l1 I1 7T 1/ uv nh ao au ec 5S 2z 2Z 4y 9g 9q θ8 θ0 σ6 β8 vν wω xχ τT t+ 7? b6 Uu".split():
        a, b = pair; A, B = entry.get(a), entry.get(b)
        if not A or not B or a in entry["_own"]["borrowed"] or b in entry["_own"]["borrowed"] or pair in ("O0", "vν", "wω", "xχ", "Uu"): continue
        if min(far(image(x), image(y)) for x in A for y in B) < .85: out.append(pair)
    return out
