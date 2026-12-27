"""Homework Handwriter: the window. Everything runs on this computer; nothing is sent anywhere.

python app.py            opens the window
python app.py --serve    only the local page, for testing in a browser (prints its address)
"""
if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()                               # in the .exe, helper processes start here and go no further
import io, json, os, re, secrets, sys, threading, traceback
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))); ENGINE = os.path.join(HERE, "engine")
sys.path[:0] = [p for p in (ENGINE, os.path.join(ENGINE, "pylib")) if os.path.isdir(p)]


def data_folder():
    """Next to the program when that can be written to, otherwise in the user's own app folder."""
    near = os.environ.get("HANDWRITER_DATA") or (os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else HERE); path = os.path.join(near, "work")
    try:
        os.makedirs(path, exist_ok=True); t = os.path.join(path, ".try"); open(t, "w").close(); os.remove(t); return path
    except OSError: path = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Homework Handwriter", "work"); os.makedirs(path, exist_ok=True); return path


DATA = data_folder()
if getattr(sys, "frozen", False) and sys.stderr is None: sys.stderr = sys.stdout = open(os.path.join(DATA, "log.txt"), "w", encoding="utf8", buffering=1)      # the .exe has no black window

import readers, sheet, writer
from symbols import GLYPHS, MARKS, SAME

PENS = {"blue": (.07, .13, .5), "black": (.08, .08, .1)}
OPTIONS = dict(style="mine", paper="ruled", pen="blue", size=2.3, neatness=.5, seed=1, graphs=True, colours=True, shade=False, uneven=True, tables=True, clear=False, real=False, amount=.5, paper_style="notebook", noise=1.0, crossed=0, spelling=0, slips=0)
TOKEN = secrets.token_urlsafe(18)


class Problem(Exception):
    """Something the person can fix; its text is shown in the window."""


def item_text(i, n):
    """One piece of a paragraph as editable text. Formulas stay whole, as [formula 1]."""
    if i[0] == "text": return i[1] if not i[2] else ("^{" if i[2] == "sup" else "_{") + i[1] + "}"
    if i[0] == "br": return "\n"
    if i[0] == "tab": return "\t"
    return f"[formula {n}]"


def formula(n):
    """A formula on one line that can be compared with the original: M^2/(2EI)."""
    if n is None: return ""
    if isinstance(n, list): return "".join(formula(x) for x in n)
    if isinstance(n, str): return n
    k = n[0]; wrap = lambda x: t if len(t := formula(x).strip()) < 2 or re.fullmatch(r"[\w.]+", t) else f"({t})"
    if k == "t": return n[1]
    if k in ("frac", "stack"): return f"{wrap(n[1])}/{wrap(n[2])}"
    if k == "script": return formula(n[1]) + (f"_{wrap(n[2])}" if n[2] else "") + (f"^{wrap(n[3])}" if n[3] else "")
    if k == "rad": return (f"{wrap(n[1])}" if n[1] else "") + f"√({formula(n[2])})"
    if k == "nary": return n[1] + (f"_{wrap(n[2])}" if n[2] else "") + (f"^{wrap(n[3])}" if n[3] else "") + " " + formula(n[4])
    if k == "delim": return (n[1] or "") + formula(n[2]) + (n[3] or "")
    if k == "acc": return formula(n[2]) + n[1]
    if k == "limit": return f"{formula(n[1])}_{wrap(n[2])}"
    if k == "matrix": return "[" + "; ".join(", ".join(formula(c) for c in r) for r in n[1]) + "]"
    if k == "rows": return "; ".join(formula(r).replace("&", "") for r in n[1])
    if k == "boxed": return f"[{formula(n[1])}]"
    return " "


class Desk:
    """The file that is open, what was read from it, and the pages written so far."""

    def __init__(self):
        self.lock, self.bank = threading.RLock(), json.load(open(os.path.join(ENGINE, "bank.json"), encoding="utf8"))
        self.name, self.data, self.blocks, self.report, self.version, self.pages, self.status, self.window = "", b"", [], None, 0, 0, "", None
        self.opt = dict(OPTIONS); os.makedirs(DATA, exist_ok=True); self.settings = os.path.join(DATA, "settings.json")
        try: self.opt.update({k: v for k, v in json.load(open(self.settings)).items() if k in OPTIONS})
        except (OSError, ValueError): pass
        self.hands = os.path.join(DATA, "handwriting"); os.makedirs(self.hands, exist_ok=True); self.names, self.pile, self.gone = {}, None, None
        for f in sorted(os.listdir(self.hands)):
            try: j = json.load(open(os.path.join(self.hands, f), encoding="utf8")); self.bank[j["id"]], self.names[j["id"]] = j["style"], j["name"]
            except (OSError, ValueError, KeyError): print("skipped a damaged handwriting file:", f, file=sys.stderr)
        self.order()
        if self.opt["style"] not in self.styles: self.opt["style"] = self.styles[0]
        self.out = os.path.join(DATA, "pages.pdf")

    # ---- someone's own handwriting, learned from the sheet
    def order(self): self.styles = [*self.names, *(s for s in ("mine", "f912z", "xq3p1") if s in self.bank)]

    def sheet(self):
        path = os.path.join(DATA, "handwriting sheet.pdf"); sheet.make_sheet(path); return self.keep(path, "handwriting sheet.pdf")

    def photo(self, name, data):
        """Adds one photo or scan of a filled sheet to the pile that is being checked."""
        with self.lock:
            self.status = "Reading your handwriting"
            try: pages = [sheet.read_page(im) for im in sheet.pictures(name, data)]
            except sheet.Unreadable as e: raise Problem(str(e))
            except Exception: traceback.print_exc(); raise Problem("This photo could not be read. Take it again in good light, with the whole page in view.")
            finally: self.status = ""
            p = self.pile = self.pile or dict(chars={}, pages={}, spacing=None)
            for g in pages:
                for c in sheet.PAGES[g["page"]][1]: p["chars"].pop(c, None)
                p["chars"].update({c: [dict(s=[q.tolist() for q in v], on=(c, k) not in g["off"]) for k, v in enumerate(vs)] for c, vs in g["chars"].items()}); p["pages"][g["page"]] = g["notes"]; p["spacing"] = g["spacing"] if g["page"] == 0 else p["spacing"]
            return self.piled()

    def piled(self):
        p = self.pile
        if not p: return dict(pages=[], all=[t for t, _ in sheet.PAGES])
        chars = [dict(c=c, page=n, v=p["chars"].get(c, [])) for n, (_, cs) in enumerate(sheet.PAGES) if n in p["pages"] for c in cs]; near = []
        try: near = sheet.alike(self.made())
        except sheet.Unreadable: pass
        return dict(all=[t for t, _ in sheet.PAGES], pages=sorted(p["pages"]), chars=chars, notes=[t for n in sorted(p["pages"]) for t in p["pages"][n]], alike=near, spacing=bool(p["spacing"] and p["spacing"].get("clear")))

    def made(self):
        import numpy as np
        p = self.pile; return sheet.build({c: v for c, vs in p["chars"].items() if (v := [[np.array(q) for q in x["s"]] for x in vs if x["on"]])}, p["spacing"], self.bank.get("f912z"))

    def pick(self, c, k, on):
        with self.lock:
            try: self.pile["chars"][c][k]["on"] = bool(on)
            except (TypeError, KeyError, IndexError): raise Problem("That letter is no longer there. Add the photos again.")
            return self.piled()

    def learn(self, name):
        with self.lock:
            name = re.sub(r"\s+", " ", str(name)).strip()[:40]
            if not self.pile: raise Problem("Add a photo of your filled sheet first.")
            if not name: raise Problem("Give this handwriting a name.")
            try: style = self.made()
            except sheet.Unreadable as e: raise Problem(str(e))
            i = next((k for k, v in self.names.items() if v.lower() == name.lower()), None) or "own-" + secrets.token_hex(4)
            style["_own"] = {k: (v if isinstance(v, (str, int, float)) else float(v)) for k, v in style["_own"].items()}
            with open(os.path.join(self.hands, i + ".json"), "w", encoding="utf8") as f: json.dump(dict(id=i, name=name, style=style), f, ensure_ascii=False, separators=(",", ":"))
            self.bank[i], self.names[i], self.pile = style, name, None; self.order(); self.set(dict(style=i)); return self.state()

    def forget(self, i):
        with self.lock:
            if i not in self.names: raise Problem("Only handwriting you added yourself can be deleted here.")
            os.remove(os.path.join(self.hands, i + ".json")); del self.names[i], self.bank[i]; self.order()
            if self.opt["style"] == i: self.set(dict(style=self.styles[0]))
            return self.state()

    # ---- reading
    def open(self, name, data):
        with self.lock:
            self.status = "Reading your file"; rep = readers.Report()
            try: blocks = readers.read_answers(name, data, rep)
            except ValueError as e: raise Problem(str(e))
            except Exception: traceback.print_exc(); raise Problem("This file could not be read. Open it in Word, save it again as .docx, and add that file.")
            finally: self.status = ""
            if not blocks: raise Problem("There is nothing to write in this file. Check that it has text in it.")
            self.name, self.data, self.blocks, self.report, self.pages = os.path.basename(name), data, blocks, rep, 0; self.version += 1
            return self.state()

    def editable(self, b): return b["k"] in ("para", "heading", "caption", "equation") and all(i[0] in ("text", "br", "tab", "math", "picture") for i in b["items"])

    def state(self):
        parts = []
        for n, b in enumerate(self.blocks):
            p = dict(n=n, kind=b["k"], page=b.get("page", 0))
            if "items" in b:
                f = [i for i in b["items"] if i[0] in ("math", "picture")]; k = 0; t = b.get("label") or ""; p["label"] = t; t = ""
                for i in b["items"]: k += i in f and i[0] in ("math", "picture"); t += item_text(i, k)
                p.update(text=t, formulas=[re.sub(r"\s+", " ", formula(i[1])).strip() if i[0] == "math" else "printed formula" for i in f])
            elif b["k"] == "table": p["rows"] = [[readers.text_of([x for x in c["blocks"]]) if c["blocks"] else "" for c in r] for r in b["rows"]]
            elif b["k"] == "image": p.update(lines=bool(b.get("art")), hand=b.get("hand"))
            parts.append(p)
        r = self.report
        return dict(name=self.name, parts=parts, options=self.opt, styles=self.styles, names=self.names, borrowed={i: self.bank[i]["_own"].get("borrowed", "") for i in self.names}, pages=self.pages, version=self.version, source=self.sources(),
                    report=dict(missed=r.missed, check=r.check, info=r.info) if r else None)

    def sources(self):
        if not self.name.lower().endswith(".pdf"): return 0
        import pymupdf
        with pymupdf.open(stream=self.data, filetype="pdf") as d: return len(d)

    def edit(self, n, text):
        """Puts corrected text back. Every formula must still be there once."""
        with self.lock:
            b = self.block(n)
            if not self.editable(b): raise Problem("This part cannot be edited here.")
            f = [i for i in b["items"] if i[0] in ("math", "picture")]; used = re.findall(r"\[formula (\d+)\]", text)
            if sorted(map(int, used)) != list(range(1, len(f) + 1)): raise Problem("Keep each [formula] marker once. They hold the place of the formulas.")
            out = []
            for p in re.split(r"(\[formula \d+\]|\^\{[^{}]*\}|_\{[^{}]*\}|\n|\t)", text):
                if not p: continue
                m = re.fullmatch(r"\[formula (\d+)\]", p)
                out.append(f[int(m[1]) - 1] if m else ("br",) if p == "\n" else ("tab",) if p == "\t" else ("text", p[2:-1], "sup" if p[0] == "^" else "sub") if re.fullmatch(r"[\^_]\{[^{}]*\}", p) else ("text", p, ""))
            if not readers.text_of(out).strip() and not f: raise Problem("This part would be empty. Use Leave out instead.")
            b["items"] = out; return self.state()

    def cell(self, n, r, c, text):
        with self.lock:
            q = self.block(n)["rows"][r][c]
            if any(i[0] != "text" and i[0] not in ("br", "tab") for x in q["blocks"] for i in x.get("items", [("other",)])): raise Problem("This cell holds a formula or picture, so it cannot be edited here.")
            q["blocks"] = [dict(k="para", indent=0, items=[("text", text, "")])] if text.strip() else []; return self.state()

    def drop(self, n):
        with self.lock: self.block(n); self.gone = (n, self.blocks.pop(n)); return self.state()

    def undrop(self):
        with self.lock:
            if getattr(self, "gone", None): self.blocks.insert(*self.gone); self.gone = None
            return self.state()

    def block(self, n):
        if not (isinstance(n, int) and 0 <= n < len(self.blocks)): raise Problem("That part is no longer there. Open the file again.")
        return self.blocks[n]

    # ---- writing
    def set(self, new):
        o = self.opt
        for k, v in new.items():
            if k not in OPTIONS: continue
            if isinstance(OPTIONS[k], bool): o[k] = bool(v)
            elif isinstance(OPTIONS[k], (int, float)): o[k] = type(OPTIONS[k])(min({"size": 2.7, "neatness": 1, "amount": 1, "noise": 2, "seed": 9999, "crossed": 8, "spelling": 6, "slips": 12}[k], max({"size": 1.9, "neatness": 0, "amount": 0, "noise": 0, "seed": 0, "crossed": 0, "spelling": 0, "slips": 0}[k], float(v))))
            elif v in {"style": self.styles, "paper": ("ruled", "plain"), "pen": tuple(PENS), "paper_style": ("notebook", "pink", "cool")}[k]: o[k] = v
        json.dump(o, open(self.settings, "w"))

    def look(self): o = self.opt; return dict(style=o["style"], paper=o["paper"], pen=PENS[o["pen"]], size=o["size"], neatness=o["neatness"], seed=o["seed"], graphs=o["graphs"], graph_colours=o["colours"], neat_tables=not o["tables"], shade=o["shade"], uneven_dashes=o["uneven"], letters_only=o["clear"], crossed=o["crossed"], spelling=o["spelling"], slips=o["slips"])

    def write(self, new, figures):
        with self.lock:
            if not self.blocks: raise Problem("Add a Word or PDF file first.")
            self.set(new)
            for n, v in (figures or {}).items():
                b = self.block(int(n))
                if v is None: b.pop("hand", None)
                else: b["hand"] = bool(v)
            rep = deepcopy(self.report); self.status = "Writing the pages"
            def say(t): self.status = t.strip() if "PenGPT" in t or " of " in t else "Writing the pages"
            try:
                writer.make_pdf(self.blocks, self.out, rep, self.bank, os.path.join(ENGINE, "pengpt"), os.path.join(ENGINE, "pengpt", "hand.npz"), progress=say, **self.look())
                if self.opt["real"]:
                    import paperlook
                    tmp = os.path.join(DATA, "pages.paper.pdf")
                    self.status = "Adding the paper look"
                    paperlook.apply(self.out, tmp, amount=self.opt["amount"], seed=self.opt["seed"], style=self.opt["paper_style"], noise=self.opt["noise"], ruled=self.opt["paper"] == "ruled", progress=lambda t: setattr(self, "status", t))
                    os.replace(tmp, self.out)
            except OSError: raise Problem("The pages could not be saved. Close any other program that has pages.pdf open, then try again.")
            finally: self.status = ""
            import pymupdf
            with pymupdf.open(self.out) as d: self.pages = len(d)
            self.version += 1; return dict(self.state(), report=dict(missed=rep.missed, check=rep.check, info=rep.info))

    def hand(self): o = self.look(); return writer.Hand(o["style"], self.bank, GLYPHS, MARKS, SAME, readers.Report(), "", "", o["size"], o["neatness"], o["seed"])

    def figure(self, n, by_hand):
        """One graph, printed or drawn by hand, as a picture for comparing."""
        b = self.block(n); f = io.BytesIO()
        if not by_hand or not b.get("art"): im = b["im"].convert("RGB"); im.thumbnail((1400, 1400)); im.save(f, "PNG"); return f.getvalue()
        import pymupdf
        w, h = b["size"]; k = min(1, 150 / w); w, h = w * k, h * k; p = writer.Pages(self.hand(), "plain", pen=PENS[self.opt["pen"]]); p.pages[0].put(self.sketch(p, b, w, h), 3, 3); path = os.path.join(DATA, f"figure{n}.pdf"); p.save(path)
        try:
          with pymupdf.open(path) as d: return d[0].get_pixmap(dpi=170, clip=pymupdf.Rect(0, 0, (w + 6) * 72 / 25.4, (h + 6) * 72 / 25.4)).tobytes("png")
        finally: os.remove(path)

    def sketch(self, p, b, w, h): return p.h.sketch(b["art"], w, h, None if self.opt["colours"] else p.pen, self.opt["shade"], self.opt["uneven"])

    def note(self, new, lines):
        """Words in the chosen handwriting, as SVG: the empty sheet is written with it."""
        old = dict(self.opt); self.opt.update({k: v for k, v in new.items() if k in ("style",) and v in self.styles}); h = self.hand(); h.gap = min(h.gap, 1.6); self.opt = old; out, y = [], 0
        p = writer.Pages(h, "plain")
        for t in lines[:6]:
            y += 8; ls = p.lines(p.pieces([("text", t[:90], "")], h.X, True), 400, h.X)
            for q, v in (ls[0].s if ls else []): out.append(f'<path d="M{" L".join(f"{a:.2f} {b + y:.2f}" for a, b in (q if len(q) > 1 else [*q, q[0] + .1]))}" stroke-width="{.4 * v:.2f}"/>')
        ink = "#122180" if self.opt["pen"] == "blue" else "#14141a"
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 81.6 {y + 4}" fill="none" stroke="{ink}" stroke-linecap="round" stroke-linejoin="round">{"".join(out)}</svg>'.encode()

    def picture(self, path, n, dpi=110):
        import pymupdf
        with (pymupdf.open(path) if path else pymupdf.open(stream=self.data, filetype="pdf")) as d:
            if not 0 <= n < len(d): raise Problem("That page does not exist.")
            return d[n].get_pixmap(dpi=dpi).tobytes("png")

    def save(self):
        if not self.pages: raise Problem("Write the pages first.")
        return self.keep(self.out, re.sub(r"\.\w+$", "", self.name) + " handwritten.pdf")

    def keep(self, path, name):
        """Asks where to save a finished PDF (in the window) or offers it as a download (in a browser)."""
        if not self.window: return dict(download=name)
        import webview
        where = self.window.create_file_dialog(getattr(getattr(webview, "FileDialog", None), "SAVE", 30), save_filename=name, file_types=("PDF (*.pdf)",))
        if not where: return dict(saved=None)
        where = where if isinstance(where, str) else where[0]; where += "" if where.lower().endswith(".pdf") else ".pdf"
        try: open(where, "wb").write(open(path, "rb").read())
        except OSError: raise Problem("The PDF could not be saved there. If it is open in another program, close it or choose a new name.")
        return dict(saved=where)


desk = Desk()


class Web(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def send(self, body, kind="application/json; charset=utf-8", code=200, **more):
        body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode(); self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                     "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'", **more}.items(): self.send_header(k.replace("_", "-"), v)
        self.end_headers(); self.wfile.write(body)

    def handle_all(self, post):
        u = urlsplit(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}; path = unquote(u.path)
        body = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 120_000_000)) if post else b""
        if self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"): return self.send(dict(problem="Not allowed."), code=403)
        try:
            if path in ("/", "/style.css", "/app.js"):
                f = {"/": "index.html"}.get(path, path[1:]); t = open(os.path.join(HERE, "ui", f), "rb").read()
                return self.send(t.replace(b"%TOKEN%", TOKEN.encode()) if path == "/" else t, {"html": "text/html", "css": "text/css", "js": "text/javascript"}[f.rsplit(".")[-1]] + "; charset=utf-8")
            if not secrets.compare_digest(self.headers.get("X-Token") or q.get("t", ""), TOKEN): return self.send(dict(problem="Not allowed."), code=403)
            png = lambda b: self.send(b, "image/png"); j = json.loads(body or b"{}") if post and path not in ("/open", "/photo") else {}
            if post:
                if path == "/open": return self.send(desk.open(q["name"], body))
                if path == "/write": return self.send(desk.write(j.get("options", {}), j.get("figures")))
                if path == "/edit": return self.send(desk.edit(j["n"], j["text"]))
                if path == "/cell": return self.send(desk.cell(j["n"], j["r"], j["c"], j["text"]))
                if path == "/look":
                    with desk.lock: desk.set(j)
                    return self.send({})
                if path == "/drop": return self.send(desk.drop(j["n"]))
                if path == "/undrop": return self.send(desk.undrop())
                if path == "/save": return self.send(desk.save())
                if path == "/sheet": return self.send(desk.sheet())
                if path == "/photo": return self.send(desk.photo(q["name"], body))
                if path == "/pick": return self.send(desk.pick(j["c"], j["k"], j["on"]))
                if path == "/learn": return self.send(desk.learn(j.get("name", "")))
                if path == "/forget": return self.send(desk.forget(j.get("id")))
                if path == "/clear": desk.pile = None; return self.send(desk.piled())
            else:
                if path == "/state": return self.send(desk.state())
                if path == "/pile": return self.send(desk.piled())
                if path == "/sheet.pdf": return self.send(open(os.path.join(DATA, "handwriting sheet.pdf"), "rb").read(), "application/pdf", Content_Disposition="attachment; filename=handwriting-sheet.pdf")
                if path == "/status": return self.send(dict(status=desk.status))
                with desk.lock:                                    # one drawing at a time: the PDF tool is not made for several at once
                  if path == "/page": return png(desk.picture(desk.out, int(q["n"])))
                  if path == "/source": return png(desk.picture(None, int(q["n"]), 100))
                  if path == "/figure": return png(desk.figure(int(q["n"]), q.get("hand") == "1"))
                  if path == "/note": return self.send(desk.note(q, q.get("text", "").split("|")), "image/svg+xml")
                if path == "/pages.pdf": return self.send(open(desk.out, "rb").read(), "application/pdf", Content_Disposition=f"attachment; filename*=UTF-8''{quote(re.sub(chr(92) + '.' + chr(92) + 'w+$', '', desk.name))}%20handwritten.pdf")
            self.send(dict(problem="Not found."), code=404)
        except Problem as e: self.send(dict(problem=str(e)), code=400)
        except (KeyError, ValueError, IndexError): traceback.print_exc(); self.send(dict(problem="That did not work. Open the file again."), code=400)
        except (ConnectionError, BrokenPipeError): pass
        except Exception: traceback.print_exc(); self.send(dict(problem="Something went wrong while doing that. Try again, or open the file again."), code=500)

    def do_GET(self): self.handle_all(False)

    def do_POST(self): self.handle_all(True)


def main():
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 0
    server = ThreadingHTTPServer(("127.0.0.1", port), Web); server.daemon_threads = True; url = f"http://127.0.0.1:{server.server_address[1]}/"
    if "--serve" in sys.argv: print("Homework Handwriter is at", url, flush=True); return server.serve_forever()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try: import webview; window(webview, url)
    except Exception: traceback.print_exc()
    else:                                                          # the window is closed: tidy up temporary files, then leave at once
        import atexit
        atexit._run_exitfuncs(); os._exit(0)
    import webbrowser                                              # no WebView2 on this PC: use the normal browser instead
    desk.window = None; webbrowser.open(url)
    while True: threading.Event().wait(3600)


def window(webview, url):
    desk.window = webview.create_window("Homework Handwriter", url, width=1280, height=840, min_size=(860, 600), background_color="#1E5A4C")
    webview.start(gui="edgechromium", private_mode=True)


if __name__ == "__main__": main()
