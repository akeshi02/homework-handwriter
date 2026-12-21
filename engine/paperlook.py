"""Adds a phone-photo real-paper look to a finished PDF. Pure numpy, OpenCV and PyMuPDF."""
import os
import cv2
import numpy as np
import pymupdf

A4 = pymupdf.paper_rect("a4")
PEN = np.array([0.93, 0.87, 0.50], dtype=np.float32)              # what the blue pen takes away from white

# Three code-generated paper and lighting presets (never built from user photos).
STYLES = {
    "notebook": dict(base=(195.0, 190.0, 184.0), falloff=0.28, vign=0.04, shadow=0.14, ink=(0.36, 0.40, 0.55), sigma=0.80, noise=1.75, header=False),
    "pink":     dict(base=(205.0, 200.0, 197.0), falloff=0.18, vign=0.06, shadow=0.16, ink=(0.38, 0.41, 0.54), sigma=0.75, noise=1.55, header=True),
    "cool":     dict(base=(193.0, 197.0, 201.0), falloff=0.18, vign=0.08, shadow=0.15, ink=(0.37, 0.42, 0.56), sigma=0.90, noise=1.80, header=False),
}


def _smooth_field(rng, h, w, gh, gw, lo, hi):
    grid = rng.uniform(lo, hi, (gh, gw)).astype(np.float32)
    return cv2.resize(grid, (w, h), interpolation=cv2.INTER_CUBIC)


def _make_paper(rng, h, w, amount, cfg=None):
    if amount <= 0:
        return None
    cfg = cfg or STYLES["notebook"]

    base_rgb = np.array(cfg["base"], dtype=np.float32) / 255.0
    base = 1.0 - amount * (1.0 - base_rgb)

    # Compute smooth light falloff, vignette and blotches at 1/4 res, then upscale.
    qh, qw = max(h // 4, 2), max(w // 4, 2)
    yy = np.linspace(0.0, 1.0, qh, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, qw, dtype=np.float32)[None, :]
    ang = rng.uniform(-0.35, 0.35)
    diag = np.cos(ang) * (0.55 * yy + 0.45 * xx) + np.sin(ang) * (xx - 0.5)
    diag = np.clip((diag - diag.min()) / max(diag.max() - diag.min(), 1e-6), 0.0, 1.0)
    falloff = 1.0 - amount * (cfg["falloff"] + rng.uniform(-0.04, 0.04)) * diag
    rad = (xx - 0.45) ** 2 + (yy - 0.42) ** 2
    rad /= max(rad.max(), 1e-6)
    light = falloff * (1.0 - amount * cfg["vign"] * rad)
    # Coarse blotches (leave gentle, ~0.5 spread in the 8/30 band).
    light *= 1.0 + amount * _smooth_field(rng, qh, qw, 14, 10, -0.015, 0.015)
    # Soft spine shadow included in the same light map (zero extra full-res pass).
    light = cv2.resize(light, (w, h), interpolation=cv2.INTER_LINEAR)

    # Soft grain at half size, then thin fibres and specks at full size.
    tex = cv2.resize(_smooth_field(rng, max(h // 2, 1), max(w // 2, 1), 260, 185, -0.016, 0.016), (w, h), interpolation=cv2.INTER_LINEAR)
    n = 2600
    at, turn = rng.uniform(0, (w, h), (n, 2)), rng.uniform(0.0, np.pi, n)
    along = np.c_[np.cos(turn), np.sin(turn)] * rng.uniform(4.0, 22.0, n)[:, None]
    bend = np.c_[-along[:, 1], along[:, 0]] * rng.uniform(-0.3, 0.3, n)[:, None]
    fibres = np.stack([at, at + along / 2 + bend, at + along], 1).astype(np.int32)
    for k, shade in enumerate((-0.12, -0.09, -0.07, -0.05, -0.05, -0.03, -0.03, 0.03, 0.05, 0.07)):
        cv2.polylines(tex, list(fibres[k::10]), False, shade, 1, cv2.LINE_AA)
    n = 9000
    tex[rng.integers(0, h, n), rng.integers(0, w, n)] += rng.uniform(-0.16, 0.06, n).astype(np.float32)
    tex = 1.0 + amount * cv2.GaussianBlur(tex, (3, 3), 0.6)

    light *= tex
    np.clip(light, 0.0, 1.0, out=light)
    return light, base


def _soften_and_warp_u8(rng, page_u8, amount, spine_left, cfg=None):
    if amount <= 0:
        return page_u8
    cfg = cfg or STYLES["notebook"]

    h, w, _ = page_u8.shape
    # Slight optical softness directly on uint8 (much faster).
    sigma = cfg["sigma"] * amount
    if sigma > 0.05:
        page_u8 = cv2.GaussianBlur(page_u8, (0, 0), sigma)

    # Map destination coordinates (dx, dy) -> source coordinates (sx, sy) at 1/4 res, then upscale.
    pad = 1.0 - 0.032 * amount
    angle = np.deg2rad(float(rng.uniform(-0.6, 0.6)) * amount)
    ca, sa = np.cos(angle), np.sin(angle)
    px = float(rng.uniform(-0.012, 0.012)) * amount
    py = float(rng.uniform(-0.008, 0.008)) * amount
    curve_amp = float(rng.uniform(0.004, 0.009)) * amount * h

    qh, qw = max(h // 4, 2), max(w // 4, 2)
    xs = np.linspace(-1.0, 1.0, qw, dtype=np.float32)[None, :]
    ys = np.linspace(-1.0, 1.0, qh, dtype=np.float32)[:, None]

    persp = 1.0 + px * xs + py * ys
    ux = (xs / persp) / pad
    uy = (ys / persp) / pad

    aspect = h / float(w)
    rx = ux * ca - (uy * aspect) * sa
    ry = (ux * sa + (uy * aspect) * ca) / aspect

    sx = (rx * 0.5 + 0.5) * (w - 1)
    sy = (ry * 0.5 + 0.5) * (h - 1)
    u_spine = np.clip((sx / max(w - 1, 1)) if spine_left else (1.0 - sx / max(w - 1, 1)), 0.0, 1.0)
    sy = sy - curve_amp * ((1.0 - u_spine) ** 3) * (ys * 0.5)

    sx = cv2.resize(sx.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    sy = cv2.resize(sy.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)

    # Replicate edge pixels so ruled and margin lines reach all four edges.
    return cv2.remap(
        page_u8, sx, sy,
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def _compose(rng, page_u8, paper, amount, spine_left, cfg=None, noise_scale=1.0):
    if amount <= 0:
        return cv2.cvtColor(page_u8, cv2.COLOR_RGB2BGR)
    cfg = cfg or STYLES["notebook"]

    light, base = paper
    h, w, _ = page_u8.shape

    # Apply soft spine shadow directly into the 2D light map.
    xs = np.linspace(0.0, 1.0, w, dtype=np.float32)
    dist = xs if spine_left else (1.0 - xs)
    shadow = 1.0 - amount * (cfg["shadow"] + rng.uniform(-0.02, 0.02)) * np.exp(-dist / 0.045)
    light *= shadow[None, :]

    # Only pixels with ink on them need work; everything else is bare paper.
    img = light[:, :, None] * base
    on = page_u8.min(axis=2) < 250
    ab = 1.0 - page_u8[on].astype(np.float32) * (1.0 / 255.0)       # what the ink takes away from white
    t = ab @ PEN / float(PEN @ PEN)
    size2 = (ab * ab).sum(1)
    off = np.sqrt(np.maximum(size2 - t * t * float(PEN @ PEN), 0.0) / np.maximum(size2, 1e-6))
    # Only the blue pen gets the preset's muted ink. Other blues, graph colours and ruled lines keep their own.
    pull = (amount * np.clip((0.07 - off) / 0.03, 0.0, 1.0))[:, None]
    var = 1.0 + amount * _smooth_field(rng, h, w, 32, 24, -0.13, 0.13)[on]
    muted = t[:, None] * (1.0 - np.array(cfg["ink"], dtype=np.float32))
    img[on] *= 1.0 - np.clip((ab * (1.0 - pull) + muted * pull) * var[:, None], 0.0, 1.0)

    # Fine sensor noise in float32 directly.
    noise_std = (cfg["noise"] * noise_scale / 255.0) * amount
    if noise_std > 0:
        img += rng.standard_normal((h, w, 1), dtype=np.float32) * noise_std
    np.clip(img, 0.0, 1.0, out=img)
    out_u8 = (img * 255.0 + 0.5).astype(np.uint8)
    return cv2.cvtColor(out_u8, cv2.COLOR_RGB2BGR)


def apply(src, out, amount=.5, seed=1, dpi=200, progress=print, style="notebook", noise=1.0, ruled=True):
    """Apply the real-paper look page by page and write an A4 PDF with JPEG quality 85."""
    amount = float(np.clip(amount, 0.0, 1.0))
    noise = float(np.clip(noise, 0.0, 2.0))
    seed = int(seed)
    dpi = int(dpi)
    scale = dpi / 72.0
    cfg = STYLES.get(style, STYLES["notebook"])

    src_doc = pymupdf.open(os.fspath(src))
    out_doc = pymupdf.open()
    try:
        n = len(src_doc)
        for i in range(n):
            rng = np.random.default_rng(seed + i * 10007)
            spine_left = (i % 2 == 0)

            pix = src_doc[i].get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False)
            page_u8 = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)

            if cfg["header"] and ruled and amount > 0:               # printed on the sheet, above the writing, so it bends with the page
                page_u8 = page_u8.copy()
                for mm in (19.0, 20.2):
                    y = int(mm / 25.4 * dpi)
                    page_u8[y:y + 2] = (page_u8[y:y + 2] * np.array([0.93, 0.62, 0.72])).astype(np.uint8)
            paper = _make_paper(rng, pix.height, pix.width, amount, cfg)
            page_u8 = _soften_and_warp_u8(rng, page_u8, amount, spine_left, cfg)
            bgr = _compose(rng, page_u8, paper, amount, spine_left, cfg, noise_scale=noise)

            ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if not ok:
                raise RuntimeError(f"JPEG encode failed on page {i + 1}")

            out_page = out_doc.new_page(width=A4.width, height=A4.height)
            out_page.insert_image(out_page.rect, stream=buf.tobytes())
            if progress:
                progress(f"Paper look: page {i + 1} of {n}")

        out_doc.save(os.fspath(out), deflate=True)
    finally:
        out_doc.close()
        src_doc.close()


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 3:
        amt = float(sys.argv[3]) if len(sys.argv) >= 4 else 0.5
        sd = int(sys.argv[4]) if len(sys.argv) >= 5 else 1
        apply(sys.argv[1], sys.argv[2], amount=amt, seed=sd)
    else:
        print("usage: paperlook.py <src.pdf> <out.pdf> [amount=0.5] [seed=1]")
