"""Reads .docx and PDF answers into simple blocks. Nothing is dropped silently: problems go to Report."""
import io, re, zipfile, posixpath
import xml.etree.ElementTree as ET
from collections import Counter
from PIL import Image, ImageOps


class Report:
    def __init__(self): self.missed, self.check, self.info = [], [], []

    def add(self, where, text):
        if text not in where: where.append(text)

    def show(self):
        for title, L in (("NOT WRITTEN AS HANDWRITING - fix these by hand", self.missed),
                         ("PLEASE CHECK THESE AGAINST YOUR FILE", self.check), ("For your information", self.info)):
            if L:
                print(f"\n{title} ({len(L)})")
                for t in L: print("  -", t)
        if not (self.missed or self.check): print("\nNo problems found. Still read the pages once before you hand them in.")


def text_of(x):
    """Plain text of any block, inline item or equation (used for checking)."""
    if x is None: return ""
    if isinstance(x, str): return x
    if isinstance(x, list): return "".join(text_of(i) for i in x)
    if isinstance(x, dict):
        if x["k"] == "table": return "\n".join("\t".join("\n".join(text_of(b) for b in c["blocks"]) for c in r) for r in x["rows"])
        return (x.get("label") or "") + text_of(x["items"]) if "items" in x else ""
    k = x[0]
    if k in ("text", "t"): return x[1]
    if k == "br": return "\n"
    if k == "tab": return "\t"
    if k == "picture": return "[picture]"
    if k == "limit": return text_of(x[1]) + text_of(x[2])
    if k == "nary": return x[1] + "".join(text_of(i) for i in x[2:5])
    if k == "rad": return text_of(x[1]) + "√" + text_of(x[2])
    if k == "acc": return text_of(x[2]) + x[1]
    return "".join(text_of(i) for i in x[1:])


# ================================================================ Word
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
V = "{urn:schemas-microsoft-com:vml}"
SYM = {**dict(zip(range(0x61, 0x7B), "αβχδεφγηιϕκλμνοπθρστυϖωξψζ")), **dict(zip(range(0x41, 0x5B), "ΑΒΧΔΕΦΓΗΙϑΚΛΜΝΟΠΘΡΣΤΥςΩΞΨΖ")),
       0x22: "∀", 0x24: "∃", 0x5C: "∴", 0x5E: "⊥", 0xA2: "′", 0xA3: "≤", 0xA5: "∞", 0xAB: "↔", 0xAC: "←", 0xAD: "↑", 0xAE: "→", 0xAF: "↓", 0xB0: "°",
       0xB1: "±", 0xB2: "″", 0xB3: "≥", 0xB4: "×", 0xB5: "∝", 0xB6: "∂", 0xB7: "•", 0xB8: "÷", 0xB9: "≠", 0xBA: "≡", 0xBB: "≈", 0xBC: "…", 0xC6: "∅",
       0xCE: "∈", 0xD0: "∠", 0xD1: "∇", 0xD5: "∏", 0xD6: "√", 0xD7: "⋅", 0xDB: "⇔", 0xDE: "⇒", 0xE5: "∑", 0xF2: "∫", 0x2D: "−"}
DING = {0xE0: "→", 0xFC: "✓", 0xA7: "•", 0xD8: "•", 0x76: "•", 0x71: "□", 0x6C: "•", 0x6E: "•"}


def symbol_font(s, font, rep):
    """Old 'Symbol' font text stores Greek as ordinary letters: turn it back into the real characters."""
    out = ""
    for c in s:
        n = ord(c) - 0xF000 if 0xF000 <= ord(c) <= 0xF0FF else ord(c)
        if n > 0xFF: out += c; continue
        r = DING.get(n, "\ufffd") if "ding" in font.lower() else SYM.get(n) or (chr(n) if 0x20 <= n < 0x7F else "\ufffd")
        if r == "\ufffd": rep.add(rep.missed, f"A symbol from the font '{font}' (code {n:#x}) could not be identified. It is drawn as an empty box.")
        out += r
    return out


def roman(n):
    s = ""
    for v, r in zip((1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1), "m cm d cd c xc l xl x ix v iv i".split()):
        while n >= v: s += r; n -= v
    return s


class Docx:
    def __init__(self, data, rep):
        try: self.z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile: raise ValueError("This is not a real .docx file (or it has a password). Open it in Word and save it again as .docx.")
        self.rep, self.names = rep, set(self.z.namelist())
        main = next((n for n in self.names if re.fullmatch(r"word/document\d*\.xml", n)), None)
        if not main: raise ValueError("This does not look like a Word .docx file. Old .doc files must be saved as .docx first.")
        self.rels = self.load_rels(main)
        self.styles, self.nums, self.count, self.notes = {}, {}, {}, {}
        if "word/styles.xml" in self.names:
            for s in self.xml("word/styles.xml").iter(W + "style"):
                b, n = s.find(W + "basedOn"), s.find(W + "name")
                self.styles[s.get(W + "styleId")] = (n.get(W + "val", "") if n is not None else "", b.get(W + "val") if b is not None else None, s)
        if "word/numbering.xml" in self.names: self.load_nums(self.xml("word/numbering.xml"))
        for kind in ("footnote", "endnote"):
            if f"word/{kind}s.xml" in self.names:
                for n in self.xml(f"word/{kind}s.xml").iter(W + kind): self.notes[kind, n.get(W + "id")] = n
        self.used_notes = []
        for n in sorted(self.names):
            if re.fullmatch(r"word/(header|footer)\d*\.xml", n):
                t = "".join(x.text or "" for x in self.xml(n).iter(W + "t")).strip()
                if t: rep.add(rep.missed, f"Page {n[5:11]} text was left out: \"{t[:80]}\"")
        self.blocks = self.body(self.xml(main).find(W + "body"))
        if self.used_notes:
            self.blocks.append(dict(k="heading", level=3, items=[("text", "Notes", "")]))
            for i, el in enumerate(self.used_notes):
                bl = self.body(el)
                if bl and "items" in bl[0]: bl[0]["items"].insert(0, ("text", f"{i + 1} ", ""))
                self.blocks += bl

    def xml(self, name): return ET.fromstring(self.z.read(name))

    def load_rels(self, part):
        d, f = posixpath.split(part); p = f"{d}/_rels/{f}.rels"
        if p not in self.names: return {}
        return {r.get("Id"): r.get("Target")[1:] if r.get("Target").startswith("/") else posixpath.normpath(posixpath.join(d, r.get("Target")))
                for r in self.xml(p) if r.get("TargetMode") != "External"}

    def load_nums(self, x):
        abst = {a.get(W + "abstractNumId"): {int(l.get(W + "ilvl")): l for l in a.findall(W + "lvl")} for a in x.iter(W + "abstractNum")}
        for n in x.findall(W + "num"):
            aid = n.find(W + "abstractNumId").get(W + "val"); lv, start = dict(abst.get(aid, {})), {}
            for o in n.findall(W + "lvlOverride"):
                i = int(o.get(W + "ilvl"))
                if o.find(W + "lvl") is not None: lv[i] = o.find(W + "lvl")
                if o.find(W + "startOverride") is not None: start[i] = int(o.find(W + "startOverride").get(W + "val"))
            self.nums[n.get(W + "numId")] = (aid, lv, start)

    def style_chain(self, sid):
        seen = []
        while sid in self.styles and sid not in seen:
            seen.append(sid); yield self.styles[sid]; sid = self.styles[sid][1]

    def label(self, num, lvl):
        if num not in self.nums or lvl not in self.nums[num][1]: return ""
        aid, lv, over = self.nums[num]
        get = lambda l, t, d: l.find(W + t).get(W + "val") if l.find(W + t) is not None else d
        c = self.count.setdefault((aid, num) if over else aid, {})
        for i in [i for i in c if i > lvl]: del c[i]
        for i in range(lvl + 1):
            if i in lv and i not in c: c[i] = over.get(i, int(get(lv[i], "start", "1"))) - (i == lvl)
        c[lvl] += 1
        if get(lv[lvl], "numFmt", "decimal") == "bullet": return "• "

        def f(m):
            i = int(m.group(1)) - 1; n = c.get(i, 1); k = get(lv[i], "numFmt", "decimal") if i in lv else "decimal"
            ab = chr(97 + (n - 1) % 26) * ((n - 1) // 26 + 1)
            known = {"decimal": str(n), "lowerLetter": ab, "upperLetter": ab.upper(), "lowerRoman": roman(n), "upperRoman": roman(n).upper(), "decimalZero": f"{n:02d}", "none": ""}
            if k not in known: self.rep.add(self.rep.check, f"List numbering style '{k}' was written as 1, 2, 3.")
            return known.get(k, str(n))
        s = re.sub(r"%(\d)", f, get(lv[lvl], "lvlText", "%1."))
        return s + " " if s else ""

    def body(self, el):
        out = []
        for c in el:
            if c.tag == W + "p": out += self.para(c)
            elif c.tag == W + "tbl": out.append(self.table(c))
            elif c.tag == W + "sdt" and c.find(W + "sdtContent") is not None: out += self.body(c.find(W + "sdtContent"))
            elif c.tag in (W + "ins", W + "customXml", W + "moveTo"): out += self.body(c)
            elif c.tag == M + "oMathPara": out += self.mathpara(c)
        return out

    def mathpara(self, el): return [dict(k="equation", items=[("math", self.math(m))]) for m in el.iter(M + "oMath")]

    def para(self, p):
        pr = p.find(W + "pPr"); find = lambda e, t: e.find(t) if e is not None else None
        sid = find(pr, W + "pStyle"); chain = list(self.style_chain(sid.get(W + "val"))) if sid is not None else []
        names, level = [c[0].lower() for c in chain], 0
        for n in names:
            m = re.match(r"heading (\d)", n)
            level = int(m.group(1)) if m else 1 if n == "title" else 2 if n == "subtitle" else 0
            if level: break
        num = lvl = None
        for src in [find(pr, W + "numPr")] + [find(find(c[2], W + "pPr"), W + "numPr") for c in chain]:
            if src is not None:
                a, b = src.find(W + "numId"), src.find(W + "ilvl")
                if num is None and a is not None: num = a.get(W + "val")
                if lvl is None and b is not None: lvl = int(b.get(W + "val"))
        lab = self.label(num, lvl or 0) if num and num != "0" else ""
        kind = "heading" if level else "caption" if names and names[0] == "caption" else "para"
        ctx = dict(items=[]); self.inline(p, ctx, "")
        blocks, cur, first = [], [], True

        def flush():
            nonlocal cur, first
            if text_of(cur).strip() or any(i[0] == "math" for i in cur):
                m = [i for i in cur if not (i[0] == "text" and not i[1].strip()) and i[0] not in ("br", "tab")]
                k = "equation" if len(m) == 1 and m[0][0] == "math" and not (lab and first) else kind
                b = dict(k=k, items=m if k == "equation" else cur, level=level, indent=(lvl or 0) + 1 if num and num != "0" and not level else 0)
                if lab and first: b["label"] = lab; first = False
                blocks.append(b)
            cur = []
        for i in ctx["items"]:
            if i[0] == "block": flush(); blocks.extend(i[1])
            else: cur.append(i)
        flush()
        if lab and first and lab != "• ": self.rep.add(self.rep.check, f"List item \"{lab.strip()}\" has a number but no text of its own, so the number was not written.")
        return blocks

    def inline(self, el, ctx, script):
        it, rep = ctx["items"], self.rep
        for c in el:
            t = c.tag
            if t == W + "r": self.run(c, ctx, script)
            elif t == M + "oMath": it.append(("math", self.math(c)))
            elif t == M + "oMathPara": it.append(("block", self.mathpara(c)))
            elif t in (W + "del", W + "moveFrom"):
                s = "".join(x.text or "" for x in c.iter(W + "delText")).strip()
                if s: rep.add(rep.info, f"Tracked change: deleted text was left out: \"{s[:60]}\"")
            elif t == W + "sdt" and c.find(W + "sdtContent") is not None: self.inline(c.find(W + "sdtContent"), ctx, script)
            elif t in [W + n for n in ("hyperlink", "ins", "smartTag", "customXml", "moveTo", "fldSimple", "dir", "bdo")]: self.inline(c, ctx, script)

    def run(self, r, ctx, script):
        it, rep = ctx["items"], self.rep; pr = r.find(W + "rPr"); font, caps = "", False
        if pr is not None:
            on = lambda n: pr.find(W + n) is not None and pr.find(W + n).get(W + "val") not in ("0", "false")
            v, f = pr.find(W + "vertAlign"), pr.find(W + "rFonts"); caps = on("caps")
            if v is not None: script = {"superscript": "sup", "subscript": "sub"}.get(v.get(W + "val"), "")
            if f is not None: font = f.get(W + "ascii") or ""
            if on("vanish"):
                s = "".join(x.text or "" for x in r.iter(W + "t"))
                if s.strip(): rep.add(rep.info, f"Hidden text was left out: \"{s[:60]}\"")
                return
            if on("strike"): rep.add(rep.check, "Some text is crossed out in your file; it is written normally here.")
        for c in r:
            t = c.tag
            if t == W + "instrText" and re.match(r"\s*EQ\s", c.text or ""): rep.add(rep.missed, f"An old-style EQ field equation could not be read: \"{c.text.strip()[:60]}\"")
            elif t == W + "t" and c.text:
                s = symbol_font(c.text, font, rep) if font.lower() == "symbol" or "wingdings" in font.lower() else c.text
                it.append(("text", s.upper() if caps else s, script))
            elif t in (W + "tab", W + "ptab"): it.append(("tab",))
            elif t in (W + "br", W + "cr"):
                if c.get(W + "type") not in ("page", "column"): it.append(("br",))
            elif t == W + "noBreakHyphen": it.append(("text", "-", script))
            elif t == W + "sym": it.append(("text", symbol_font(chr(int(c.get(W + "char"), 16)), c.get(W + "font") or "Symbol", rep), script))
            elif t in (W + "footnoteReference", W + "endnoteReference"):
                n = self.notes.get((t[len(W):-9], c.get(W + "id")))
                if n is not None: self.used_notes.append(n); it.append(("text", str(len(self.used_notes)), "sup"))
            elif t == MC + "AlternateContent":
                ch = c.find(MC + "Choice"); self.picture(ch if ch is not None else c.find(MC + "Fallback"), ctx)
            elif t in (W + "drawing", W + "pict", W + "object"): self.picture(c, ctx)

    def picture(self, el, ctx):
        it, rep, found = ctx["items"], self.rep, False
        if el is None: return
        for tx in el.iter(W + "txbxContent"):
            found = True; b = self.body(tx)
            if b: it.append(("block", b)); rep.add(rep.check, f"A text box was moved into the normal text: \"{text_of(b[0])[:50]}\"")
        ext = next(el.iter(WP + "extent"), None); d = next(el.iter(WP + "docPr"), None)
        size = (int(ext.get("cx")) / 36000, int(ext.get("cy")) / 36000) if ext is not None else None
        alt = (d.get("descr") or d.get("name") or "") if d is not None else ""
        blips = [(b.get(R + "embed"), b) for b in el.iter(A + "blip")] + [(b.get(R + "id"), None) for b in el.iter(V + "imagedata")]
        if found and blips: rep.add(rep.check, "A drawing mixes pictures and text boxes; check that its labels still make sense.")
        pics = {id(b): p for p in el.iter() if p.tag.endswith("}pic") for b in p.iter(A + "blip")}
        for rid, b in blips:
            found = True; name = self.rels.get(rid)
            try:
                im = Image.open(io.BytesIO(self.z.read(name)))
                if im.format in ("WMF", "EMF"): raise ValueError(im.format)
                im.load(); im = ImageOps.exif_transpose(im); pic = pics.get(id(b))
                if pic is not None:
                    s, x = next(pic.iter(A + "srcRect"), None), next(pic.iter(A + "xfrm"), None)
                    if s is not None:
                        l, t, r, bt = (max(0, int(s.get(k, 0)) / 1e5) for k in "ltrb"); w, h = im.size
                        im = im.crop((round(l * w), round(t * h), round((1 - r) * w), round((1 - bt) * h)))
                    if x is not None:
                        if x.get("flipH") in ("1", "true"): im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                        if x.get("flipV") in ("1", "true"): im = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                        if int(x.get("rot", 0)): im = im.convert("RGBA").rotate(-int(x.get("rot")) / 60000, expand=True)
                it.append(("block", [dict(k="image", im=im, size=size if len(blips) == 1 else None, alt=alt)]))
            except Exception:
                ole = any(x.tag.endswith("}OLEObject") for x in el.iter()); f = posixpath.basename(name or "linked picture")
                rep.add(rep.missed, f"{'An old MathType / Equation Editor equation' if ole else 'A picture'} ({f}) is in a format that cannot be opened here. An empty box marks the place. "
                                    "Fix: in Word, retype the equation or save the picture as PNG.")
                it.append(("block", [dict(k="missing", size=size, name=f)]))
        if not found:
            what = "chart" if any("/chart" in x.tag for x in el.iter()) else "drawing or shape"
            rep.add(rep.missed, f"A Word {what} \"{alt}\" could not be copied. An empty box marks the place. Fix: copy it in Word and use Paste Special > PNG.")
            it.append(("block", [dict(k="missing", size=size, name=alt or what)]))

    def table(self, t):
        def kids(e, tag):
            for c in e:
                if c.tag == W + tag: yield c
                elif c.tag in (W + "sdt", W + "sdtContent", W + "ins", W + "customXml"): yield from kids(c, tag)
        rows = []
        for tr in kids(t, "tr"):
            row = []; pr = tr.find(W + "trPr"); gb = pr.find(W + "gridBefore") if pr is not None else None
            if gb is not None: row.append(dict(span=int(gb.get(W + "val")), blocks=[], cont=False))
            for tc in kids(tr, "tc"):
                p = tc.find(W + "tcPr"); sp = p.find(W + "gridSpan") if p is not None else None; vm = p.find(W + "vMerge") if p is not None else None
                cont = vm is not None and vm.get(W + "val") != "restart"
                row.append(dict(span=int(sp.get(W + "val")) if sp is not None else 1, blocks=[] if cont else self.body(tc), cont=cont))
            rows.append(row)
        return dict(k="table", rows=rows)

    # Word equations (OMML) -> small tree
    def math(self, el):
        out, rep = [], self.rep
        for c in el:
            t = c.tag[len(M):] if c.tag.startswith(M) else ""
            g = lambda n: self.math(c.find(M + n)) if c.find(M + n) is not None else None

            def pr(p, n, d=None):
                e = c.find(f"{M}{p}/{M}{n}")
                return d if e is None else e.get(M + "val", "")
            if t == "r":
                s = "".join(x.text or "" for x in c.findall(M + "t")); rp = c.find(W + "rPr"); f = rp.find(W + "rFonts") if rp is not None else None
                if f is not None and (f.get(W + "ascii") or "").lower() == "symbol": s = symbol_font(s, "Symbol", rep)
                for y in c.iter(W + "sym"): s += symbol_font(chr(int(y.get(W + "char"), 16)), y.get(W + "font") or "Symbol", rep)
                if s: out.append(("t", s))
                if c.find(W + "br") is not None: out.append(("br",))
            elif t == "f":
                ty = pr("fPr", "type", "bar")
                out += [("stack", g("num"), g("den"))] if ty == "noBar" else [*g("num"), ("t", "/"), *g("den")] if ty == "lin" else [("frac", g("num"), g("den"))]
            elif t == "sSup": out.append(("script", g("e"), None, g("sup")))
            elif t == "sSub": out.append(("script", g("e"), g("sub"), None))
            elif t == "sSubSup": out.append(("script", g("e"), g("sub"), g("sup")))
            elif t == "sPre": out += [("script", [], g("sub"), g("sup")), *g("e")]
            elif t == "rad": out.append(("rad", None if pr("radPr", "degHide", "0") in ("1", "on", "true", "") else g("deg"), g("e")))
            elif t == "nary":
                op = pr("naryPr", "chr", "∫") or "∫"; loc = pr("naryPr", "limLoc", "subSup" if op in "∫∬∭∮" else "undOvr")
                out.append(("nary", op, g("sub"), g("sup"), g("e"), loc))
            elif t == "d":
                sep, es = pr("dPr", "sepChr", "|"), []
                for i, e in enumerate(c.findall(M + "e")): es += ([("t", sep)] if i and sep else []) + self.math(e)
                out.append(("delim", pr("dPr", "begChr", "("), es, pr("dPr", "endChr", ")")))
            elif t == "acc": out.append(("acc", pr("accPr", "chr", "\u0302") or "\u0302", g("e")))
            elif t == "bar": out.append(("acc", "\u0305" if pr("barPr", "pos", "bot") == "top" else "\u0332", g("e")))
            elif t == "groupChr":
                low, ch = pr("groupChrPr", "pos", "bot") != "top", pr("groupChrPr", "chr", "\u23df") or "\u23df"
                if ch in "→←⇒↔": out.append(("limit", [("t", ch)], g("e"), "upp" if low else "low"))
                else: out.append(("acc", "\u0332" if low else "\u0305", g("e"))); rep.add(rep.check, "A curly brace above or below an equation was drawn as a plain line.")
            elif t == "func": out += [*g("fName"), ("t", " "), *g("e")]
            elif t == "limLow": out.append(("limit", g("e"), g("lim"), "low"))
            elif t == "limUpp": out.append(("limit", g("e"), g("lim"), "upp"))
            elif t == "m": out.append(("matrix", [[self.math(e) for e in r.findall(M + "e")] for r in c.findall(M + "mr")]))
            elif t == "eqArr": out.append(("rows", [self.math(e) for e in c.findall(M + "e")]))
            elif t == "borderBox": out.append(("boxed", g("e")))
            elif t in ("box", "phant"): out += g("e")
            elif t == "oMath": out += self.math(c)
            elif c.tag in (W + "ins", W + "sdt", W + "sdtContent", W + "smartTag"): out += self.math(c)
            elif c.tag == W + "r":
                s = "".join(x.text or "" for x in c.findall(W + "t"))
                if s: out.append(("t", s))
            elif t and not t.endswith("Pr"):
                rep.add(rep.missed, f"Part of a Word equation ('{t}') is not supported: \"{''.join(x.text or '' for x in c.iter(M + 't'))[:60]}\"")
        return out


# ================================================================ PDF
SCAN = ("This PDF is a scan: its pages are pictures with no text inside, so there is nothing to read. "
        "Use the original Word file, or a PDF saved from Word (not photographed or scanned).")
START = re.compile(r"^\s*(\(?[A-Z]?\d{1,2}[.)]\s|\[[\d.+]+[^\]]*marks?\]|\(?[a-zA-Z][.)]\s|\(?[ivx]{1,4}[.)]\s|[•▪○–-]\s|step\s*\d|given|find\b|solution|ans)", re.I)
mid = lambda c: (c["x0"] + c["x1"]) / 2
ink = lambda cs: [c for c in cs if c["c"].strip()]
PREFIX = set("self co non long short well cross semi ex high low half multi pre post anti quasi end first second third one two three four mid sub inter so thin thick steady free fixed simply".split())


TEXMI = dict(zip("®¯°±²³´µ¶·¸¹º»¼½¾¿ÀÁÂÃ", "αβγδεζηθικλμνξπρστυφχψ")); TEXSY = dict(zip("¡¢£¤¥§¨·¸»¼!10", "−·×∗÷±∓≤≥∼≈→∞′"))


class Pdf:
    """A PDF only knows where each character sits, so lines, fractions and tables are rebuilt from positions."""
    BIG = set("∑∏∫∬∭∮⋃⋂")

    def __init__(self, data, rep):
        import pymupdf
        pymupdf._layout_enabled = False                            # its AI table finder needs extra packages that Colab and the .exe do not have
        self.fz, self.rep, self.blocks = pymupdf, rep, []
        doc = pymupdf.open(stream=data, filetype="pdf")
        if doc.needs_pass: raise ValueError("This PDF has a password. Save a copy without one first.")
        n = sum(len(p.get_text().strip()) for p in doc)
        if not n or (n < 5 * len(doc) and any(p.get_images() for p in doc)): raise ValueError(SCAN)
        rep.add(rep.check, "You used a PDF. Order, tables and equations are worked out from positions on the page, so compare everything once. Word .docx is safer.")
        import unicodedata
        flow = unicodedata.normalize("NFKC", re.sub(r"[A-Za-z]+-\s*\n\s*[A-Za-z]+", " ", "\n".join(p.get_text() for p in doc)))
        self.vocab, self.last = {w.lower() for w in re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*", flow)}, None
        pages = [self.elements(p, i + 1) for i, p in enumerate(doc)]
        self.furniture(pages, doc)
        sizes = Counter(round(c["s"] * 2) / 2 for els in pages for e in els if e["k"] == "line" for c in e["ch"])
        self.body = sizes.most_common(1)[0][0] if sizes else 11
        for els in pages: self.join(els)

    def characters(self, page, no):
        fz, out = self.fz, []
        raw = page.get_text("rawdict", flags=fz.TEXT_PRESERVE_WHITESPACE | fz.TEXT_PRESERVE_LIGATURES)
        for b in raw["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    f = s["font"].lower()
                    for c in s["chars"]:
                        ch = c["c"]
                        if "Cmmi" in s["font"]: ch = TEXMI.get(ch, ch)
                        elif "Cmsy" in s["font"]: ch = TEXSY.get(ch, ch)
                        if 0xF000 <= ord(ch) <= 0xF0FF or ("symbol" in f and "segoe" not in f and ch.isascii() and ch.isalpha()):
                            ch = symbol_font(ch, "Wingdings" if "ding" in f else "Symbol", self.rep)
                        out.append(dict(c=ch, x0=c["bbox"][0], x1=c["bbox"][2], y0=c["bbox"][1], y1=c["bbox"][3], y=c["origin"][1], ox=c["origin"][0], d=l["dir"], col=s["color"], s=s["size"],
                                        b=bool(s["flags"] & 16) or "bold" in f, m="math" in f or bool(re.search(r"(cm|lm)(mi|sy|ex|r)\w*\d|italic|oblique|slanted", f)), i=bool(s["flags"] & 2), seen=0))
        for k in range(1, len(out)):
            a, b = out[k - 1], out[k]
            if b["x1"] - b["x0"] < .01 and b["c"].strip() and a["c"].strip() and abs(a["x1"] - b["x0"]) < .05 and abs(a["y"] - b["y"]) < .05:
                j = k - 1
                while j > 0 and out[j]["x1"] - out[j]["x0"] < .01: j -= 1
                x0, x1 = out[j]["x0"], out[j]["x1"]; n = k - j + 1
                for q in range(n): out[j + q].update(x0=x0 + (x1 - x0) * q / n, x1=x0 + (x1 - x0) * (q + 1) / n)
        slant = lambda c: ((c["i"] or c["m"]) and c["c"].isalpha()) or c["c"] in "∗*"
        return [c for k, c in enumerate(out) if c["c"].strip() or not (0 < k < len(out) - 1 and slant(out[k - 1]) and slant(out[k + 1]) and (abs(out[k - 1]["y"] - out[k + 1]["y"]) < .1 or out[k + 1]["c"] in "∗*")
                                                                       and 0 <= out[k + 1]["x0"] - out[k - 1]["x1"] < .24 * c["s"])]

    def elements(self, page, no):
        rep, Rect = self.rep, self.fz.Rect; els, gone = [], []
        chars, draws = self.characters(page, no), page.get_drawings(); self.page_chars = chars; area = page.rect.width * page.rect.height
        imgs = [r for r in (Rect(i["bbox"]) & page.rect for i in page.get_image_info()) if r.width > 12 and r.height > 12]
        if not ink(chars):
            if imgs: rep.add(rep.missed, f"Page {no} is a scan with no text. It is included as a picture, not as handwriting.")
            return [dict(k="image", y=0, x=0, r=page.rect, page=no, **self.crop(page, page.rect))] if imgs or draws else []
        inside = lambda c, r: r.x0 - 1 <= mid(c) <= r.x1 + 1 and r.y0 - 1 <= (c["y0"] + c["y1"]) / 2 <= r.y1 + 1
        draws = [d for d in draws if not (d["rect"] & page.rect).get_area() > .8 * area or d["type"] == "s"]                   # a page-sized background would glue every graph into one
        alike = lambda a, b: all(abs(p - q) < 4 for p, q in zip(a, b)); flat = lambda q: q.height < 2.2 or q.width < 2.2
        frames = []
        for d in draws:                                           # a coloured or outlined frame that only holds text
            r = d["rect"]
            if r.width > 80 and 12 < r.height < 330 and r.width * r.height < .6 * area and len(ink([c for c in chars if inside(c, r)])) > 12 and not any(r.intersects(i) for i in imgs) \
               and all(alike(q["rect"], r) or flat(q["rect"]) or not q["rect"].intersects(r) or r in q["rect"] or (q["rect"] in r and q["rect"].height < 45 and q["type"] == "s" and len(q["items"]) == 1 and q["items"][0][0] == "re") for q in draws): frames.append(r)
        draws = [d for d in draws if not any(alike(d["rect"], f) for f in frames)]
        rules = []
        for d in draws:
            r = d["rect"]
            if r.height < 2.2 and r.width > 3 and not any(abs(r.y0 - o.y0) < .7 and abs(r.x0 - o.x0) < 1 and abs(r.x1 - o.x1) < 1 for o in rules):
                rules.append(Rect(r.x0, r.y0, r.x1, max(r.y1, r.y0 + .1)))
        uprights = [d["rect"] for d in draws if d["rect"].width < 2.2 and d["rect"].height > 5]
        self.boxes = [d["rect"] for d in draws if len(d["items"]) == 1 and d["items"][0][0] == "re" and 5 < d["rect"].height < 60 and d["rect"].width > 5 and d["type"] == "s"]
        for a in rules:                                           # four lines around an answer
            for b in rules:
                if 5 < b.y0 - a.y0 < 60 and abs(a.x0 - b.x0) < 1.5 and abs(a.x1 - b.x1) < 1.5 and all(any(abs(u.x0 - x) < 1.5 and u.y0 < a.y0 + 2 and u.y1 > b.y0 - 2 for u in uprights) for x in (a.x0, a.x1)):
                    self.boxes.append(Rect(a.x0, a.y0, a.x1, b.y1))
        self.boxes = [b for b in self.boxes if not any(o is not b and not alike(o, b) and (o + (-1, -1, 1, 1)).intersects(b) for o in self.boxes)]      # boxes that touch are the cells of a table
        boxed = lambda q: any(q.x0 > b.x0 - 2 and q.x1 < b.x1 + 2 and q.y0 > b.y0 - 2 and q.y1 < b.y1 + 2 and (flat(q) and min(abs(q.y0 - b.y0), abs(q.y1 - b.y1), abs(q.x0 - b.x0) + 9 * (q.width > 3), abs(q.x1 - b.x1) + 9 * (q.width > 3)) < 1.5 or alike(q, b)) for b in self.boxes)
        drawn = [d["rect"] for d in draws if not flat(d["rect"]) and any(i[0] == "c" or (i[0] == "l" and abs(i[1].x - i[2].x) > 3 and abs(i[1].y - i[2].y) > 3) for i in d["items"])]     # curves and slanted lines: a graph, not a table
        for r in self.ruled(rules, chars, inside):                # tables with only horizontal lines
            if any(r.intersects(i) for i in imgs) or any(q.intersects(r) for q in drawn) or any(u in r + (-2, -2, 2, 2) and u.x0 > r.x0 + 4 and u.x1 < r.x1 - 4 for u in uprights): continue
            own = self.open_table([c for c in chars if inside(c, r)], [h for h in rules if h in r + (-2, -2, 2, 2)], r, page, no)
            if own:
                self.boxes = [b for b in self.boxes if b not in r]; els.append(dict(k="table", y=r.y0, x=r.x0, r=r, rows=own, page=no)); gone.append(r); rep.add(rep.check, f"Page {no}: a table with {len(own)} rows was read. Check each cell.")
        for t in getattr(page.find_tables(paths=[d for d in draws if not boxed(d["rect"])]), "tables", None) or []:                       # tables with drawn lines
            r = Rect(t.bbox); tc = [c for c in chars if inside(c, r)]
            if any((r & g).get_area() > .2 * r.get_area() for g in gone) or any(q.intersects(r + (3, 3, -3, -3)) for q in drawn): continue
            if t.row_count * t.col_count < 2 or any(r in i for i in imgs) or not ink(tc): continue
            own = None if any(u in r + (-2, -2, 2, 2) and u.x0 > r.x0 + 4 and u.x1 < r.x1 - 4 for u in uprights) else self.open_table(tc, [h for h in rules if h in r + (-2, -2, 2, 2)], r, page, no)
            if own:
                self.boxes = [b for b in self.boxes if b not in r]; els.append(dict(k="table", y=r.y0, x=r.x0, r=r, rows=own, page=no)); gone.append(r)
                rep.add(rep.check, f"Page {no}: a table with {len(own)} rows was read. Check each cell."); continue
            self.boxes = [b for b in self.boxes if not b.intersects(r)]; xs = []
            for x in sorted(c[0] for row in t.rows for c in row.cells if c):
                if not xs or x - xs[-1] > 2: xs.append(x)
            rows, seen = [], set()
            for row in t.rows:
                cells = []
                for cb in row.cells:
                    if cb is None: continue
                    cr = Rect(cb); cc = [c for c in tc if inside(c, cr) and id(c) not in seen]; seen |= {id(c) for c in cc}; items = []
                    for ln in self.lines(cc, [h for h in rules if h.intersects(cr) and h.width < cr.width * .93], no):
                        items += ([("br",)] if items else []) + self.items(ln, page, no)
                    cells.append(dict(span=max(1, sum(cb[0] - 1 <= x < cb[2] - 1 for x in xs)), cont=False, blocks=[dict(k="para", indent=0, items=items)] if items else []))
                rows.append(cells)
            if len(seen) != len(tc) or any(sum(c["span"] for c in q) != len(xs) for q in rows):
                rep.add(rep.missed, f"Page {no}: a table was too irregular to read safely, so it is kept as a picture.")
                els.append(dict(k="image", y=r.y0, x=r.x0, r=r, page=no, **self.crop(page, r)))
            else:
                els.append(dict(k="table", y=r.y0, x=r.x0, r=r, rows=rows, page=no)); rep.add(rep.check, f"Page {no}: a table with {len(rows)} rows was read. Check each cell.")
            gone.append(r)
        rules = [h for h in rules if not boxed(h)]; draws = [d for d in draws if not boxed(d["rect"])]
        for r in (page.cluster_drawings(drawings=draws) if draws else []):   # line diagrams
            if r.width > 30 and r.height > 30 and r.width * r.height < .85 * area and not any((r & g).get_area() > .3 * r.get_area() for g in gone) \
               and any(d["rect"].intersects(r) and (d.get("color") or (d.get("fill") and min(d["fill"]) < .97)) for d in draws): imgs.append(Rect(r))
        i = 0
        while i < len(imgs):                                      # overlapping parts are one picture
            j = next((j for j in range(len(imgs)) if j != i and (imgs[i] + (-3, -3, 3, 3)).intersects(imgs[j])), None)
            if j is None: i += 1
            else: imgs[i] = imgs[i] | imgs[j]; del imgs[j]; i = 0
        imgs = [self.with_labels(r, chars, gone + [q for q in imgs if q is not r]) if any(q in r + (-1, -1, 1, 1) for q in drawn) else r for r in imgs]
        for r in imgs:
            if any(r in g for g in gone): continue
            lab = "".join(c["c"] for c in chars if inside(c, r)).strip()
            if lab: rep.add(rep.info, f"Page {no}: text inside a picture stays printed, as it is in the picture: \"{lab[:50]}\"")
            els.append(dict(k="image", y=r.y0, x=r.x0, r=r, page=no, art=self.art(page, r, chars, no), **self.crop(page, r))); gone.append(r)
        left = [c for c in chars if not any(inside(c, g) for g in gone)]; rules = [h for h in rules if not any(h.intersects(g) for g in gone)]
        if any(abs(c["d"][1]) > .1 for c in ink(left)): rep.add(rep.check, f"Page {no}: some text is turned sideways.")
        m = page.rect.width / 2; side = lambda f: len({round(c["y"]) for c in ink(left) if f(c)})
        self.boxes = [b for b in self.boxes if not any(b.intersects(g) for g in gone)]
        lost = [q for q in drawn if not any((q & g).get_area() > .5 * q.get_area() for g in gone) and q.width * q.height > 150]
        if lost: rep.add(rep.missed, f"Page {no}: a drawing or graph could not be copied ({len(lost)} curves or slanted lines). Add it by hand, or paste it into Word as a picture.")
        two = side(lambda c: c["x0"] < m + 3 and c["x1"] > m - 3) <= 1 and side(lambda c: c["x1"] < m) >= 10 and side(lambda c: c["x0"] > m) >= 10
        if two: rep.add(rep.check, f"Page {no} has two columns; the left column is written first.")
        for e in els: e["col"] = int(two and e["r"].x0 > m - 5)
        for col in range(1 + two):
            pick = lambda x: not two or (x > m) == bool(col)
            for ln in self.lines([c for c in left if pick(mid(c))], [h for h in rules if pick((h.x0 + h.x1) / 2)], no):
                els.append(dict(ln, k="line", col=col, page=no, items=self.items(ln, page, no), frame=next((i + 1 for i, f in enumerate(frames) if f.y0 < ln["y"] - .3 * ln["size"] < f.y1 and f.x0 < ln["x"] < f.x1), 0)))
        lost, twice = [c for c in ink(left) if not c["seen"]], [c for c in ink(left) if c["seen"] > 1]
        if lost: rep.add(rep.missed, f"Page {no}: {len(lost)} characters could not be placed and are MISSING: \"{''.join(c['c'] for c in lost)[:60]}\"")
        if twice: rep.add(rep.missed, f"Page {no}: {len(twice)} characters were written twice: \"{''.join(c['c'] for c in twice)[:60]}\"")
        return sorted(els, key=lambda e: (e["col"], e["y"], e["x"]))

    def art(self, page, r, chars, no):
        """The lines, areas and labels of a graph made of real lines, so it can be drawn by hand. None: it must stay a picture."""
        if any((self.fz.Rect(i["bbox"]) & r).get_area() > 1 for i in page.get_image_info()): return None
        lines, areas, clips = [], [], []; box = r + (-1, -1, 1, 1)
        for g in page.get_drawings(extended=True):
            lv = g.get("level", 0); clips = [c for c in clips if c[0] < lv]
            if g["type"] == "clip": clips.append((lv, g["scissor"])); continue
            q = g["rect"]                                          # straight lines have no height or width, so .intersects() would miss them
            if g["type"] == "group" or q.x1 < box.x0 or q.x0 > box.x1 or q.y1 < box.y0 or q.y0 > box.y1: continue
            cut = self.fz.Rect(box)
            for _, c in clips: cut &= c
            if cut.is_empty: continue
            paths, cur, end = [], [], None
            for i in g["items"]:
                if i[0] in ("re", "qu"):
                    q = i[1].quad if i[0] == "re" else i[1]; paths.append([tuple(q.ul), tuple(q.ur), tuple(q.lr), tuple(q.ll), tuple(q.ul)]); continue
                if end is None or abs(i[1].x - end.x) + abs(i[1].y - end.y) > .02: cur = [tuple(i[1])]; paths.append(cur)
                if i[0] == "l": cur.append(tuple(i[2]))
                else: cur += [tuple(sum(w * v for w, v in zip(((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3), xy)) for xy in zip(*i[1:5])) for t in (.125, .25, .375, .5, .625, .75, .875, 1)]
                end = i[2] if i[0] == "l" else i[4]
            if g.get("closePath"): [p.append(p[0]) for p in paths if p[0] != p[-1]]
            dash = [float(v) for v in re.findall(r"[\d.]+", (g.get("dashes") or "").split("]")[0])]; key = g["rect"]
            if g.get("fill") and (g.get("fill_opacity") or 1) > .02 and not (min(g["fill"]) > .96 and not g.get("color")):
                o = g.get("fill_opacity") or 1; areas.append(dict(p=[q for q in (cut_area(p, cut) for p in paths) if len(q) > 2], c=tuple(1 - o * (1 - v) for v in g["fill"]), edge=bool(g.get("color")), r=tuple(key & cut)))
            if g.get("color") and min(g["color"]) < .97:
                for p in paths: lines += [dict(p=q, c=tuple(g["color"]), w=g.get("width") or 1, dash=dash) for q in cut_line(p, cut)]
        if not lines or len(lines) + len(areas) > 700: return None
        labels, turned = [], []; mine = [c for c in chars if r.x0 - 1 <= mid(c) <= r.x1 + 1 and r.y0 - 1 <= (c["y0"] + c["y1"]) / 2 <= r.y1 + 1]
        for c in mine:
            if abs(c["d"][1]) < .1: continue
            if abs(c["d"][0]) > .1: return None                    # slanted text: leave the printed picture
            up = c["d"][1] < 0; turned.append((up, dict(c, x0=-c["y1"] if up else c["y0"], x1=-c["y0"] if up else c["y1"], y0=c["x0"] if up else -c["x1"], y1=c["x1"] if up else -c["x0"], y=c["ox"] if up else -c["ox"])))
        keep = getattr(self, "boxes", []); self.boxes = []
        for turn, cs in ((0, [c for c in mine if abs(c["d"][1]) < .1]), (1, [c for u, c in turned if u]), (-1, [c for u, c in turned if not u])):
            for l in self.lines(cs, [], no) if ink(cs) else []:
                part = []; row = sorted(l["ch"], key=lambda c: c["x0"])
                for k, c in enumerate(row + [None]):
                    if part and (c is None or c["x0"] - max(q["x1"] for q in part) > .75 * l["size"]):
                        q = ink(part)
                        if q:
                            x0, x1 = min(v["x0"] for v in q), max(v["x1"] for v in q); y = l["y"]; pos = (x0, y) if not turn else (y, -x0) if turn > 0 else (-y, x0)
                            labels.append(dict(items=self.plain(part, y, l["size"]), at=pos, w=x1 - x0, s=l["size"], turn=turn, c=tuple((q[0]["col"] >> v & 255) / 255 for v in (16, 8, 0))))
                        part = []
                    if c is not None: part.append(c)
        self.boxes = keep
        return dict(lines=lines, areas=areas, labels=labels, r=tuple(r))

    def with_labels(self, r, chars, others):
        """A graph together with its own labels: tick numbers, axis titles and sideways text that sit right beside it."""
        free = [c for c in ink(chars) if not any(o.x0 <= mid(c) <= o.x1 and o.y0 <= (c["y0"] + c["y1"]) / 2 <= o.y1 for o in others)]
        for _ in range(4):
            out = [c for c in free if not (r.x0 <= mid(c) <= r.x1 and r.y0 <= (c["y0"] + c["y1"]) / 2 <= r.y1)]; new = self.fz.Rect(r); cx, w = (r.x0 + r.x1) / 2, r.width; rows = {}
            for c in out:
                if abs(c["d"][1]) > .1:                            # sideways: a title along the upright axis
                    if r.y0 - 5 < (c["y0"] + c["y1"]) / 2 < r.y1 + 5 and max(r.x0 - c["x1"], c["x0"] - r.x1) < 1.6 * c["s"]: new |= self.fz.Rect(c["x0"], c["y0"], c["x1"], c["y1"])
                else: rows.setdefault(round(c["y"] / 2), []).append(c)
            for q in rows.values():
                q.sort(key=lambda c: c["x0"]); bits = [[q[0]]]
                for a, b in zip(q, q[1:]): bits.append([b]) if b["x0"] - a["x1"] > .9 * b["s"] else bits[-1].append(b)
                R = [self.fz.Rect(min(c["x0"] for c in b), min(c["y0"] for c in b), max(c["x1"] for c in b), max(c["y1"] for c in b)) for b in bits]; size = q[0]["s"]; y = q[0]["y"] - .3 * size; words = "".join(c["c"] for c in q)
                for k, (b, t) in enumerate(zip(bits, R)):          # numbers beside the upright axis, names at the ends of curves
                    if r.y0 - 4 < y < r.y1 + 4 and len(b) <= 28 and (0 <= r.x0 + 2 - t.x1 < 1.3 * size + 2 or 0 <= t.x0 - r.x1 + 2 < 1.3 * size + 2): new |= t
                near = min(abs(q[0]["y"] - .75 * size - r.y1), abs(r.y0 - q[0]["y"] - .2 * size)) < .95 * size
                if near and all(t.x0 > r.x0 - 25 and t.x1 < r.x1 + 25 for t in R):
                    ticks = len(R) >= 3 and all(t.width < .28 * w for t in R); title = len(R) == 1 and abs((R[0].x0 + R[0].x1) / 2 - cx) < .14 * w and R[0].width < .8 * w and not re.match(r"(fig|table)", words, re.I)
                    if ticks or title:
                        for t in R: new |= t
            if new == r: break
            r = new
        return r

    def ruled(self, rules, chars, inside):
        """Areas between horizontal lines of the same width that hold at least two rows: tables without upright lines."""
        out, left = [], sorted((h for h in rules if h.width > 90), key=lambda h: h.y0)
        while left:
            a = left.pop(0); same = [a]
            for h in list(left):
                if abs(h.x0 - a.x0) < 2.5 and abs(h.x1 - a.x1) < 2.5 and h.y0 - same[-1].y0 < 420: same.append(h); left.remove(h)
            if len(same) < 2: continue
            r = self.fz.Rect(a.x0, a.y0, a.x1, same[-1].y1); wide = [c for c in ink(chars) if r.y0 < c["y"] < r.y1 and not r.x0 - 2 < mid(c) < r.x1 + 2 and abs(mid(c) - (r.x0 + r.x1) / 2) < r.width]
            if len({round(c["y"]) for c in ink(chars) if inside(c, r)}) >= 2 and not (len(same) == 2 and wide): out.append(r)
        return out

    def open_table(self, chars, rules, r, page, no):
        """A table with only horizontal lines: columns are the gaps that every row shares."""
        lines = self.lines(chars, [h for h in rules if h.width < .8 * r.width], no); spans = []
        if len(lines) < 2: return None
        size = lines[0]["size"]
        for a, b in sorted((c["x0"], c["x1"]) for c in ink(chars)):
            if spans and a - spans[-1][1] < .8 * size: spans[-1][1] = max(spans[-1][1], b)
            else: spans.append([a, b])
        if len(spans) < 2: return None
        rows = []
        for l in lines:
            row = []
            for a, b in spans:
                pick = [c for c in l["ch"] if a - .5 <= mid(c) <= b + .5]
                row.append(dict(span=1, cont=False, blocks=[dict(k="para", indent=0, items=self.items(self.part(l, pick, a, b), page, no))] if ink(pick) else []))
            rows.append(row)
        return rows

    def part(self, l, pick, a, b):
        q = [c for c in ink(pick) if c["s"] > .85 * l["size"]]
        return dict(l, ch=pick, rules=[v for v in l["rules"] if a - 2 <= v["r"].x0 and v["r"].x1 <= b + 2], boxes=[v for v in l["boxes"] if a - 6 <= v.x0 and v.x1 <= b + 6], size=l["size"] if q else max(c["s"] for c in ink(pick)))

    def crop(self, page, r, others=()):
        px = page.get_pixmap(clip=r + (-1, -1, 1, 1), dpi=220); im = Image.frombytes("RGB", (px.width, px.height), px.samples); k = 220 / 72
        for c in others:                                          # blank out pieces of the neighbouring lines
            im.paste("white", tuple(int(v) for v in ((c["x0"] - r.x0 + 1) * k, (c["y"] - c["s"] - r.y0 + 1) * k, (c["x1"] - r.x0 + 1) * k + 1, (c["y"] + .3 * c["s"] - r.y0 + 1) * k)))
        return dict(im=im, size=(r.width * 25.4 / 72, r.height * 25.4 / 72), alt="")

    def lines(self, chars, rules, no):
        """Characters -> lines of text. A stacked fraction stays on the line it belongs to."""
        solid, bars = ink(chars), []
        for h in rules:
            on = [c for c in solid if h.x0 - 1.5 <= mid(c) <= h.x1 + 1.5 and not (c["c"] in "()[]{}" and c["y1"] - c["y0"] > 1.9 * c["s"])]
            root = next((c for c in solid if c["c"] == "√" and abs(c["x1"] - h.x0) < 3 and c["y0"] - 4 < h.y0 < c["y1"]), None)
            if root: bars.append(dict(r=h, k="rad", s=root)); continue

            def side(cs, dist, reach):                             # only the row next to the bar, with its own small raised / lowered signs
                cs = sorted((c for c in cs if dist(c) >= -.6), key=dist); got = [c for c in cs[:1] if dist(c) < reach * c["s"]]
                for c in cs[1:] if got else []:
                    if min(abs(c["y"] - g["y"]) / max(c["s"], g["s"]) for g in got) < (.12 if c["s"] > .85 * max(g["s"] for g in got) and got[0]["s"] > .85 * c["s"] else .62): got.append(c)
                return got
            up, dn = side([c for c in on if c["y"] <= h.y0 + .6], lambda c: h.y0 - c["y"], 1.25), side([c for c in on if c["y"] > h.y1 + 1], lambda c: c["y"] - h.y1, 1.45)
            wide = lambda row: any(abs(c["y"] - row[0]["y"]) < 1 and 1.5 < max(h.x0 - mid(c), mid(c) - h.x1) < 9 and not any(g is not h and g.x0 - 1.5 <= mid(c) <= g.x1 + 1.5 and 0 < c["y"] - g.y1 < 1.45 * c["s"] for g in rules) for c in solid)
            if up and dn and not wide(dn): bars.append(dict(r=h, k="frac", s=max(c["s"] for c in up + dn), up={id(c) for c in up}, dn={id(c) for c in dn}, inner=[]))
        fr = sorted((b for b in bars if b["k"] == "frac"), key=lambda b: b["r"].width); within = set()
        for i, b in enumerate(fr):                                 # a fraction inside a fraction
            for q in fr[:i]:
                if id(q) not in within and b["r"].x0 - 1 <= q["r"].x0 and q["r"].x1 <= b["r"].x1 + 1:
                    for a, z in (("up", "dn"), ("dn", "up")):
                        if b[a] & (q["up"] | q["dn"]): b[a] |= q["up"] | q["dn"]; b["inner"] += [q] + q["inner"]; within.add(id(q)); break
        tops, owner = [b for b in fr if id(b) not in within], {}
        for b in tops:
            for c in solid:
                if id(c) in b["up"] | b["dn"]: owner.setdefault(id(c), b)
        big = [c for c in solid if c["c"] in "()[]{}" and c["y1"] - c["y0"] > 1.35 * c["s"] and id(c) not in owner]; lines = []
        for c in sorted((c for c in solid if id(c) not in owner), key=lambda c: (-round(c["s"], 1), c["y"], c["x0"])):
            near = [l for l in lines if abs(c["y"] - l["y"]) < (.12 if c["s"] > .85 * l["size"] else .62) * l["size"]]
            if near: min(near, key=lambda l: abs(c["y"] - l["y"]))["ch"].append(c)
            else: lines.append(dict(y=c["y"], size=c["s"], ch=[c], bars=[]))
        for b in tops:
            y = b["r"].y0; near = [l for l in lines if abs(l["y"] - .27 * l["size"] - y) < .34 * l["size"] and not all(c["c"] in "()[]{}" for c in l["ch"])]
            if near: l = min(near, key=lambda l: abs(l["y"] - .27 * l["size"] - y))
            else: l = dict(y=y + .27 * b["s"], size=b["s"], ch=[], bars=[]); lines.append(l)
            l["ch"] += [c for c in solid if owner.get(id(c)) is b]; l["bars"] += [b] + b["inner"]
        for l in [l for l in lines if l["ch"] and all(c["c"] in "()[]{}" for c in l["ch"])]:       # tall brackets have a baseline of their own
            for c in list(l["ch"]):
                cy = (c["y0"] + c["y1"]) / 2; to = [q for q in lines if q is not l and q["ch"] and any(d["c"] not in "()[]{}" for d in q["ch"]) and min(d["x0"] for d in q["ch"]) - 12 < mid(c) < max(d["x1"] for d in q["ch"]) + 12]
                q = min(to, key=lambda q: min(abs(q["y"] - .27 * q["size"] - v) for v in (cy, c["y"], c["y"] - .27 * c["s"])), default=None)
                if q and min(abs(q["y"] - .27 * q["size"] - v) for v in (cy, c["y"], c["y"] - .27 * c["s"])) < 1.3 * q["size"]: l["ch"].remove(c); q["ch"].append(c); c.update(y=q["y"], s=q["size"])
        for l in [l for l in lines if any(c["c"] in self.BIG for c in l["ch"])]:      # limits above / below a sum or integral
            for op in [c for c in l["ch"] if c["c"] in self.BIG]:
                for q in lines:
                    s = ink(q["ch"])
                    if q is not l and q["ch"] and q["size"] < .85 * l["size"] and len(s) <= 14 and -2.4 * l["size"] < q["y"] - l["y"] < 1.9 * l["size"]:
                        near = [c for c in s if op["x0"] - 14 < mid(c) < op["x1"] + 16]
                        if near: l["ch"] += near; q["ch"] = [c for c in q["ch"] if not any(c is n for n in near)]
        lines = [l for l in lines if ink(l["ch"])]
        for l in lines:
            s = ink(l["ch"]); ids = {id(c) for c in s}
            l.update(x=min(c["x0"] for c in s), x1=max(c["x1"] for c in s), bold=all(c["b"] for c in s))
            l["ch"] += [c for c in chars if not c["c"].strip() and abs(c["y"] - l["y"]) < 1 and l["x"] < mid(c) < l["x1"]]
            l["rules"] = l["bars"] + [b for b in bars if b["k"] == "rad" and id(b["s"]) in ids]
            l["boxes"] = [b for b in getattr(self, "boxes", []) if any(b.x0 < mid(c) < b.x1 and b.y0 < c["y"] - .27 * c["s"] < b.y1 for c in s)]
        return sorted(lines, key=lambda l: (l["y"], l["x"]))

    def items(self, ln, page, no):
        ch, s = ln["ch"], ink(ln["ch"])
        for c in s: c["seen"] += 1
        if not (ln["rules"] or ln["boxes"] or any(c["c"] in self.BIG or c["c"] == "√" for c in ch)): return self.plain(ch, ln["y"], ln["size"])
        for b in ln["rules"]: b.pop("used", None)
        try:
            used = []; tree = self.tree(ch, ln["rules"], used, ln["boxes"])
            if sorted(map(id, used)) != sorted(map(id, s)) or any("used" not in b for b in ln["rules"]): raise ValueError("lost")
            if ln["rules"]: self.rep.add(self.rep.check, f"Page {no}: equation rebuilt from its position on the page: \"{re.sub(' +', ' ', text_of(tree)).strip()[:70]}\"")
            out = []
            for n in tree:                                         # ordinary words in the line stay text, so they can wrap
                if n == ("t", "\t"): out.append(("tab",))
                elif n[0] == "t" and out and out[-1][0] == "text": out[-1] = ("text", out[-1][1] + n[1], "")
                else: out.append(("text", n[1], "") if n[0] == "t" else ("math", [n]))
            return out
        except ValueError:
            r = self.fz.Rect(min(c["x0"] for c in s) - 1, min(c["y"] - c["s"] for c in s) - 1, max(c["x1"] for c in s) + 1, max(c["y"] + c["s"] * .35 for c in s) + 1)
            self.rep.add(self.rep.missed, f"Page {no}: this line has an equation that could not be read safely, so it stays printed, in your pen colour: \"{''.join(c['c'] for c in s)[:60]}\"")
            return [("picture", self.crop(page, r, [c for c in self.page_chars if c["c"].strip() and not any(c is q for q in s) and r.x0 - 1 < mid(c) < r.x1 + 1 and r.y0 - 9 < c["y"] < r.y1 + 9]))]

    def plain(self, ch, base, size):
        out, prev = [], None
        for c in sorted(ch, key=lambda c: c["x0"]):
            sc = "" if c["s"] > .85 * size else "sup" if c["y"] < base - .12 * size else "sub" if c["y"] > base + .05 * size else ""
            s = c["c"] if c["c"].strip() else " "
            if prev and s != " " and prev["c"].strip():
                g = c["x0"] - prev["x1"]
                if g > 2.5 * size: out.append(("tab",))
                elif g > (.27 if c["m"] and prev["m"] and c["c"].isalpha() and prev["c"].isalpha() else .22) * size: s = " " + s
            if out and out[-1][0] == "text" and out[-1][2] == sc: out[-1] = ("text", out[-1][1] + s, sc)
            else: out.append(("text", s, sc))
            prev = c
        even = lambda t: re.sub(r"(?<=[A-Z0-9)]) ([−+])(?=[A-Za-z0-9(])", r" \1 ", t)
        return [("text", even(i[1]), i[2]) if i[0] == "text" else i for i in out]

    def tree(self, ch, rules, used, boxes=()):
        atoms, taken = [], set()
        for b in boxes:                                            # a box drawn around an answer
            cs = [c for c in ch if id(c) not in taken and b.x0 < mid(c) < b.x1 and b.y0 - 1 < c["y"] - .27 * c["s"] < b.y1 + 1]
            if not ink(cs): continue
            rs = [q for q in rules if "used" not in q and b.x0 <= q["r"].x0 and q["r"].x1 <= b.x1]
            atoms.append(dict(x0=b.x0, x1=b.x1, n=("boxed", self.tree(cs, rs, used)), s=max(c["s"] for c in cs))); taken |= {id(c) for c in cs}
        for b in sorted(rules, key=lambda b: -b["r"].width):
            r = b["r"]
            if "used" in b: continue
            here = [c for c in ch if id(c) not in taken and r.x0 - 1.5 <= mid(c) <= r.x1 + 1.5]
            inner = [q for q in rules if q is not b and "used" not in q and q["r"].x0 >= r.x0 - 1.5 and q["r"].x1 <= r.x1 + 1.5]
            if b["k"] == "frac":
                up, dn = ([c for c in ch if id(c) in b[k]] for k in ("up", "dn")); here = up + dn
                if not ink(up) or not ink(dn): raise ValueError("half a fraction")
                b["used"] = 1
                n = ("frac", self.tree(up, [q for q in inner if q["r"].y0 < r.y0], used), self.tree(dn, [q for q in inner if q["r"].y0 > r.y0], used))
                atoms.append(dict(x0=r.x0, x1=r.x1, n=n, s=b["s"])); taken |= {id(c) for c in here}
            else:
                if id(b["s"]) in taken or not any(c is b["s"] for c in ch): continue
                b["used"] = 1; body = [c for c in here if c is not b["s"] and c["y"] > r.y0]
                if not ink(body): raise ValueError("empty root")
                used.append(b["s"]); n = ("rad", None, self.tree(body, [q for q in inner if q["r"].y0 > r.y0], used))
                atoms.append(dict(x0=b["s"]["x0"], x1=r.x1, n=n, s=max(c["s"] for c in body))); taken |= {id(c) for c in body} | {id(b["s"])}
        rest = [c for c in ink(ch) if id(c) not in taken]; blanks = [c for c in ch if not c["c"].strip()]
        if any(c["c"] == "√" for c in rest): raise ValueError("root")
        full = max([a["s"] for a in atoms] + [c["s"] for c in rest if c["c"] not in self.BIG], default=0)
        big = [c for c in rest if c["s"] > .85 * full and c["c"] not in self.BIG]
        base = Counter(round(c["y"]) for c in big).most_common(1)[0][0] if big else None
        for op in [c for c in rest if c["c"] in self.BIG]:
            stop = min([c["x0"] for c in big if c["x0"] > op["x1"] - 2] + [a["x0"] for a in atoms if a["x0"] > op["x1"] - 2], default=1e9)
            start = max([c["x1"] for c in big if c["x1"] < op["x0"] + 2] + [a["x1"] for a in atoms if a["x1"] < op["x0"] + 2], default=-1e9)
            lim = [c for c in rest if c["s"] <= .85 * full and c["c"] not in self.BIG and max(start, op["x0"] - 14) < mid(c) < min(stop, op["x1"] + 16)]
            axis = (base if base is not None else op["y"]) - .3 * full; hi, lo = [c for c in lim if c["y"] < axis], [c for c in lim if c["y"] > axis + .3 * full]
            if len(hi) + len(lo) != len(lim): raise ValueError("limits")
            side = op["c"] in "∫∬∭∮"; n = ("nary", op["c"], self.tree(lo, [], used) if lo else None, self.tree(hi, [], used) if hi else None, [], "subSup" if side else "undOvr")
            atoms.append(dict(x0=op["x0"], x1=max([op["x1"]] + [c["x1"] for c in lim]) if side else op["x1"], n=n, s=full)); used.append(op)
            rest = [c for c in rest if c is not op and not any(c is q for q in lim)]
        for c in rest:
            sc = ""
            if c["s"] <= .85 * full:
                if base is None: raise ValueError("no baseline")
                sc = "sup" if c["y"] < base - .12 * full else "sub" if c["y"] > base + .05 * full else ""
            elif base is None or abs(c["y"] - base) > .16 * full: raise ValueError("stacked")
            atoms.append(dict(x0=c["x0"], x1=c["x1"], n=("t", c["c"]), sc=sc, s=c["s"], c=c["c"])); used.append(c)
        atoms.sort(key=lambda a: a["x0"]); out, prev = [], None
        for a in atoms:
            sc = a.get("sc", "")
            if prev:
                if a["x0"] < prev["x1"] - .4 * min(a["x1"] - a["x0"], prev["x1"] - prev["x0"]) - .5 and not (sc and prev.get("sc") and sc != prev["sc"]): raise ValueError("overlap")
                if a["x0"] - prev["x1"] > 2.5 * full: out.append(("t", "\t"))
                elif not sc and (a["x0"] - prev["x1"] > .235 * full or (a["x0"] - prev["x1"] > .1 * full and any(prev["x1"] - 1 < mid(c) < a["x0"] + 1 for c in blanks))): out.append(("t", " "))
            if sc:
                i = 3 if sc == "sup" else 2
                if prev is None: raise ValueError("script with no base")
                if prev.get("sc"):
                    q = list(out[-1])
                    if q[i] and a["x0"] - prev["x1"] > .2 * a["s"]: q[i] = q[i] + [("t", " ")]
                    q[i] = (q[i] or []) + [a["n"]]; out[-1] = tuple(q)
                else: out.append(("script", [out.pop()], *([a["n"]], None)[::1 if sc == "sub" else -1]))
            else: out.append(a["n"])
            prev = a
        op = lambda n: n[0] == "t" and n[1] in "+−×=<>≤≥≈⇒·"; i = 1; gap = ("t", " ")
        while i < len(out) - 1:                                    # the same space on both sides of + − = ...
            if op(out[i]):
                a = out[i - 1] == gap; before = out[i - 2] if a and i > 1 else out[i - 1]
                if not op(before) and before not in (("t", "("), ("t", "["), ("t", ","), ("t", ":"), gap) and (a or out[i + 1] == gap):
                    if not a: out.insert(i, gap); i += 1
                    if out[i + 1] != gap: out.insert(i + 1, gap)
            i += 1
        i = 0
        while i < len(out):                                        # brackets around a fraction become one tall pair
            if out[i] in (("t", "("), ("t", "[")):
                deep = 0
                for j in range(i, len(out)):
                    deep += (out[j] == out[i]) - (out[j] == ("t", ")" if out[i][1] == "(" else "]"))
                    if not deep: break
                if not deep and any(n[0] == "frac" for n in out[i + 1:j]): out[i:j + 1] = [("delim", out[i][1], out[i + 1:j], out[j][1])]
            i += 1
        return out

    def furniture(self, pages, doc):
        """Repeated headers and footers, and bare page numbers."""
        out, seen = {}, Counter(); key = lambda e: re.sub(r"\d+", "#", text_of(e["items"]).strip())
        edge = lambda e, p: e["k"] == "line" and (e["y"] < .075 * p.rect.height or e["y"] > .935 * p.rect.height)
        for els, p in zip(pages, doc): seen.update({key(e) for e in els if edge(e, p)})
        for els, p in zip(pages, doc):
            for e in list(els):
                if edge(e, p) and (seen[key(e)] > 1 or re.fullmatch(r"(page\s*)?#(\s*(of|/)\s*#)?", key(e), re.I)):
                    els.remove(e); out.setdefault(key(e), []).append((e["page"], re.sub(r"\s+", " ", text_of(e["items"])).strip()))
        for v in out.values(): self.rep.add(self.rep.info, f"Page headers, footers and page numbers are left out ({len(v)} page{'s' * (len(v) > 1)}), for example: \"{v[0][1][:60]}\"")

    def join(self, els):
        """Lines -> paragraphs, headings, captions and equations."""
        ls = [e for e in els if e["k"] == "line"]; right, left = max((e["x1"] for e in ls), default=0), min((e["x"] for e in ls), default=0); prev = self.last if els and els[0]["k"] == "line" else None; self.last = None
        for e in els:
            if e["k"] == "table" and e is els[0] and self.blocks and self.blocks[-1]["k"] == "table" and sum(c["span"] for c in e["rows"][0]) == sum(c["span"] for c in self.blocks[-1]["rows"][0]):
                self.blocks[-1]["rows"] += e["rows"]; prev = None; self.rep.add(self.rep.check, "A table that runs over two PDF pages was joined into one."); continue
            if e["k"] != "line":
                self.blocks.append({k: v for k, v in e.items() if k in ("k", "im", "size", "alt", "rows", "art", "page")}); prev = self.last = None; continue
            s = text_of(e["items"]).strip(); size = Counter(round(c["s"], 1) for c in ink(e["ch"])).most_common(1)[0][0]
            words = len(re.findall(r"[A-Za-z]{4,}", s)); mathy = e["rules"] or all(c["m"] for c in ink(e["ch"])) or e["items"][0][0] == "picture"
            kind = "caption" if re.match(r"(fig(ure)?|table)\.?\s*\d", s, re.I) and len(s) < 160 and (prev is None or e["x"] > left + 20) else \
                   "equation" if mathy and words < 3 and not START.match(s) else "heading" if size > 1.12 * self.body or (e["bold"] and len(s) < 90 and re.search("[A-Za-z]{3}", s) and not START.match(s)) else "para"
            cont = False; e["kind"] = kind; first = s.split(" ")[0]
            if prev and prev["kind"] == kind and kind != "equation" and e["col"] == prev["col"]:
                full = prev["x1"] + e["size"] * (.5 * len(first) + .3) > right - .02 * (right - left)
                over = prev["page"] != e["page"]               # a sentence that runs on to the next page
                cont = full and (s[:1].islower() if over else e["y"] - prev["y"] < 1.75 * max(e["size"], prev["size"]) + (14 if e["rules"] or prev["rules"] else 0)) and not (START.match(s) and not re.match(r"\s*[–-]\s", s) and not (e["frame"] and s[0] != "["))
                cont = cont and (over or e["frame"] == prev["frame"])      # a framed question never runs into its answer
            if cont:
                it = self.blocks[-1]["items"]; t = text_of(it)
                if t.endswith("\u00ad"): it[-1] = ("text", it[-1][1][:-1], it[-1][2])
                elif re.search(r"[A-Za-z]-$", t) and re.match("[a-z]", s):
                    a, b = re.search(r"([A-Za-z]+)-$", t)[1], re.match("[A-Za-z]+", s)[0]; low = lambda w: w.lower() in self.vocab
                    keep = low(f"{a}-{b}") or not low(a + b) and (a.lower() in PREFIX or (len(a) > 2 and len(b) > 2 and low(a) and low(b)))
                    if b in ("and", "or", "to"): it.append(("text", " ", ""))
                    elif keep: self.rep.add(self.rep.check, f"Page {e['page']}: a word was split across lines. Its hyphen was kept: \"{a}-{b}\"")
                    else:
                        self.rep.add(self.rep.info, f"Page {e['page']}: a split word was joined: \"{a}{b}\"")
                        if it[-1][0] == "text": it[-1] = ("text", it[-1][1].rstrip()[:-1], it[-1][2])
                else: it.append(("text", " ", ""))
                it += e["items"]
            else:
                self.blocks.append(dict(k=kind, items=list(e["items"]), level=1 if size > 1.35 * self.body else 2, indent=min(3, round((e["x"] - left) / 18)) if kind == "para" else 0, page=e["page"]))
            prev = self.last = e


def cut_line(p, r):
    """The parts of a line that lie inside a rectangle."""
    out, cur = [], []
    for (x0, y0), (x1, y1) in zip(p, p[1:]):
        a, b, dx, dy = 0., 1., x1 - x0, y1 - y0
        for d, q in ((-dx, x0 - r.x0), (dx, r.x1 - x0), (-dy, y0 - r.y0), (dy, r.y1 - y0)):
            if abs(d) < 1e-9: a = 2. if q < -.01 else a
            elif d < 0: a = max(a, q / d)
            else: b = min(b, q / d)
        if a > b:
            if len(cur) > 1: out.append(cur)
            cur = []; continue
        if a > 0 or not cur:
            if len(cur) > 1: out.append(cur)
            cur = [(x0 + a * dx, y0 + a * dy)]
        cur.append((x0 + b * dx, y0 + b * dy))
        if b < 1: out.append(cur); cur = []
    return out + ([cur] if len(cur) > 1 else [])


def cut_area(p, r):
    """The part of a filled shape that lies inside a rectangle."""
    for ax, lim, sign in ((0, r.x0, 1), (0, r.x1, -1), (1, r.y0, 1), (1, r.y1, -1)):
        out = []
        for a, b in zip(p, p[1:] + p[:1]):
            ia, ib = (a[ax] - lim) * sign >= 0, (b[ax] - lim) * sign >= 0
            if ia: out.append(a)
            if ia != ib: t = (lim - a[ax]) / (b[ax] - a[ax]); out.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
        p = out
        if not p: return []
    return p


def read_answers(name, data, rep):
    low = name.lower()
    if low.endswith(".docx"): return Docx(data, rep).blocks
    if low.endswith(".pdf"): return Pdf(data, rep).blocks
    raise ValueError("Please upload a .docx or .pdf file." + (" Open the old .doc file in Word and save it as .docx." if low.endswith(".doc") else ""))
