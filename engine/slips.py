"""Optional small mistakes: a wrong word crossed out with the right one after it, a misspelling left as it is, a slip of the pen.
Everything is decided before any drawing starts. Only plain words inside paragraphs are ever touched: never numbers, units, names, formulas, headings or tables."""
import re
import numpy as np

PAGE = 280                                                          # words on a full page: the settings count mistakes per page
COMMON = {k: v.split("/") for k, v in (p.split() for p in """
    receive recieve, believe beleive, achieve acheive, separate seperate, definitely definately, necessary neccessary/necesary, occurred occured, beginning begining, different diffrent,
    government goverment, environment enviroment, until untill, which wich, because becuase/becase, their thier, there ther, through throught, although altough, therefore therefor,
    important importent, difference diffrence, argument arguement, calendar calender, tomorrow tommorow, probably probaly, really realy, usually usualy, finally finaly, successful succesful,
    truly truely, writing writting, length lenght, strength strenght, height hieght, weight wieght, temperature temprature, equipment equiptment, maintenance maintainance, independent independant,
    knowledge knowlege, interest intrest, business buisness, experience experiance, existence existance, friend freind, between betwen, example exampel, people poeple, enough enought, where wher,
    should shoud, would woud, could coud, immediately immediatly, committee commitee, available availible, apparent apparant, recommend recomend, surprise suprise, together togather,
    difficult dificult, possible posible, process proces, supply suply, customer custumer, product prodcut, increase increse, decrease decrese, measure mesure, pressure presure""".split(","))}
VOWELS = "aeiou"; SOUND = [("er", "ar"), ("en", "an"), ("an", "en"), ("ar", "er"), ("or", "er"), ("el", "al"), ("al", "el")]; REAL = {"woman", "women", "human"}


def misspell(w, r):
    """A believable misspelling of w: a well-known one if there is one, else a lost letter or a vowel that sounds the same. None if nothing fits. The first letter always stays."""
    if w in COMMON: return COMMON[w][int(r.integers(len(COMMON[w])))]
    out = [w[:i] + w[i + 1:] for i in range(1, len(w)) if w[i] == w[i - 1] and w[i] not in VOWELS]                                                                            # one letter of a pair
    if not out: out = [w.replace("ie", "ei", 1)] * ("ie" in w) + [w.replace("ei", "ie", 1)] * ("ei" in w)
    if not out or len(w) > 6: out += [w[:i] + b + w[i + 2:] for i in range(3, len(w) - 1) for a, b in SOUND if w[i:i + 2] == a]                          # a vowel that sounds the same
    if len(w) > 7: out += [w[:i] + w[i + 1:] for i in range(3, len(w) - 3) if w[i] in "ei" and w[i - 1] not in VOWELS and w[i + 1] not in VOWELS]          # a vowel left out
    out = [o for o in out if o != w and o not in REAL]
    return out[int(r.integers(len(out)))] if out else None


def false_start(w, r):
    """The first part of the word, given up halfway."""
    return w[:int(r.integers(2, max(3, len(w) - 2)))]


def plan(blocks, crossed=0., spelling=0., slips=0., seed=1):
    """Returns the blocks with the mistakes put in, and the list of what was done. crossed, spelling and slips are numbers per full page."""
    if not (crossed or spelling or slips): return blocks, []
    r = np.random.default_rng([seed, 41]); spots, total = [], 0
    for n, b in enumerate(blocks):
        if b["k"] != "para" or not all(i[0] in ("text", "br", "tab", "math", "picture") for i in b["items"]): continue
        for j, i in enumerate(b["items"]):
            if i[0] != "text" or i[2]: continue
            total += len(i[1].split())
            for m in re.finditer(r"(?<!\S)[a-z]{4,14}(?=[\s,.;:!?]|$)", i[1]):
                if (m.start() == 0 and j) or (m.end() == len(i[1]) and j + 1 < len(b["items"])): continue                                                  # may be half of a word that goes on in the next piece
                spots.append((n, j, m.start(), m.end(), m[0]))
    order = [spots[k] for k in r.permutation(len(spots))]; taken, done, marks = {}, [], {}

    def number(rate): x = rate * total / PAGE; return int(x) + int(r.random() < x % 1)
    for kind, rate in (("crossed", crossed), ("spelling", spelling), ("slip", slips)):
        left = number(rate)
        for n, j, a, b, w in order:
            if not left: break
            if any(m == n and i == j and abs(a - x) < 25 for m, i, x in taken): continue                                                                      # never two close together
            if kind == "slip": new = w
            elif kind == "crossed" and r.random() < .3 and len(w) > 5: new = false_start(w, r)
            else: new = misspell(w, r)
            if not new: continue
            taken[n, j, a] = True; marks.setdefault((n, j), []).append((a, b, kind, new, w)); left -= 1
            if kind != "slip": done.append((kind, new, w))
    out = list(blocks)
    for n in {n for n, _ in marks}:
        items = []
        for j, i in enumerate(blocks[n]["items"]):
            at = 0
            for a, b, kind, new, w in sorted(marks.get((n, j), [])):
                items += [("text", i[1][at:a], "")] * (a > at); at = b
                items.append((kind, new, w))
            items += [i] if i[0] != "text" or not at else [("text", i[1][at:], i[2])] * (at < len(i[1]))
        out[n] = dict(blocks[n], items=items)
    return out, done
