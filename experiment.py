"""
Blur / pixelate / redact recovery experiment.

Question: which ways of hiding text on a screenshot are actually irreversible?

Threat model: "known-font attacker" — the attacker knows the font, size, and
roughly where the text sits (all true for a screenshot of a known UI), knows or
can guess the obfuscation (blur radius / pixel block / opacity), and has the
charset of the field (digits for a card number, etc.). They recover the text by
rendering candidate strings with the same pipeline and picking the candidates
whose obfuscated rendering best matches the target — a beam search over
characters. This is the principled form of what tools like Depix do for
pixelation, and it generalises to gaussian blur and transparency.

Outputs results.csv: one row per (sample × treatment × jpeg), with the recovered
string, character error rate (CER) and whether the recovery is exact.
"""
from __future__ import annotations
import csv, io, itertools, json, math, os, sys, time
from dataclasses import dataclass, asdict
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

OUT = os.path.join(os.path.dirname(__file__), "out")
os.makedirs(OUT, exist_ok=True)

# ----------------------------------------------------------------------------- samples
FIELDS = {
    "email":  ("anna.mueller@nordwind.de",      "abcdefghijklmnopqrstuvwxyz.@-_0123456789"),
    "card":   ("4242 4242 4242 4242",           "0123456789 "),
    "iban":   ("DE89 3704 0044 0532 0130 00",   "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 "),
    "phone":  ("+49 170 555 0148",              "+0123456789 "),
    "apikey": ("sk_live_51H8xQ2Ab9ZfK3mN7pL",   "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"),
    "name":   ("Anna Mueller",                  "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz "),
}
FONTS = {
    "arial": "/System/Library/Fonts/Supplemental/Arial.ttf",
    "menlo": "/System/Library/Fonts/Menlo.ttc",          # monospace
}
SIZES = [14, 20]
THEMES = {"dark": ((9, 9, 11), (250, 250, 250))}   # bg, fg — the DataBlur/Slack/IDE look
SCALE = 2                                         # retina screenshot
PAD = 12

def font_for(name, size):
    return ImageFont.truetype(FONTS[name], size * SCALE)

def render(text, font, theme, canvas=None):
    bg, fg = THEMES[theme]
    if canvas is None:
        w = int(font.getlength(text)) + 2 * PAD * SCALE
        h = int(font.size * 1.6)
        canvas = (w, h)
    img = Image.new("RGB", canvas, bg)
    ImageDraw.Draw(img).text((PAD * SCALE, int(font.size * 0.2)), text, font=font, fill=fg)
    return img

# ----------------------------------------------------------------------------- treatments
@dataclass
class Treatment:
    kind: str      # blur | pixelate | transparent | redact
    param: float   # sigma(px, on 1x scale) | block(px, 1x) | opacity | -
    def apply(self, img: Image.Image, theme: str) -> Image.Image:
        if self.kind == "blur":
            return img.filter(ImageFilter.GaussianBlur(self.param * SCALE))
        if self.kind == "pixelate":
            b = int(self.param * SCALE)
            w, h = img.size
            small = img.resize((max(1, w // b), max(1, h // b)), Image.BOX)
            return small.resize((w, h), Image.NEAREST)
        if self.kind == "transparent":
            bg = Image.new("RGB", img.size, THEMES[theme][0])
            return Image.blend(bg, img, self.param)
        if self.kind == "redact":
            bg = Image.new("RGB", img.size, THEMES[theme][1])
            return bg  # solid box over the whole field
        raise ValueError(self.kind)
    @property
    def label(self):
        return f"{self.kind}:{self.param:g}"

TREATMENTS = [
    *[Treatment("blur", s) for s in (2, 4, 8, 12)],
    *[Treatment("pixelate", b) for b in (4, 8, 12, 16)],
    Treatment("transparent", 0.2),
    Treatment("redact", 0),
]

def jpeg(img, q=80):
    buf = io.BytesIO(); img.save(buf, "JPEG", quality=q); buf.seek(0)
    return Image.open(buf).convert("RGB")

# ----------------------------------------------------------------------------- attack
def arr(img):
    return np.asarray(img.convert("L"), dtype=np.float32)

def beam_attack(target: Image.Image, font, theme, treatment: Treatment, charset: str,
                n_chars: int, beam=6, jpeg_target=False):
    """Known-font, known-treatment beam search. Returns best string."""
    T = arr(target)
    canvas = target.size
    beams = [("", 0.0)]
    for i in range(n_chars):
        cands = []
        for prefix, _ in beams:
            for c in charset:
                s = prefix + c
                r = treatment.apply(render(s, font, theme, canvas), theme)
                R = arr(r)
                # compare only the region the rendered prefix determines: up to its
                # right edge MINUS the halo the (unknown) next character would bleed
                # into. Including the halo penalised correct prefixes for blur.
                halo = int(1.5 * treatment.param * SCALE) if treatment.kind == "blur" else 0
                x_end = max(PAD * SCALE + 2, min(canvas[0], int(PAD * SCALE + font.getlength(s)) - halo))
                err = float(np.mean((R[:, :x_end] - T[:, :x_end]) ** 2))
                cands.append((s, err))
        cands.sort(key=lambda t: t[1])
        # keep distinct prefixes
        beams = cands[:beam]
    return beams[0][0]

def levenshtein(a, b):
    m, n = len(a), len(b)
    d = list(range(n + 1))
    for i in range(1, m + 1):
        prev, d[0] = d[0], i
        for j in range(1, n + 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (a[i - 1] != b[j - 1]))
            prev = cur
    return d[n]

# ----------------------------------------------------------------------------- run
def main(limit=None, fonts=None, sizes=None, treatments=None, jpegs=(False, True)):
    rows = []
    fonts = fonts or list(FONTS)
    sizes = sizes or SIZES
    treatments = treatments or TREATMENTS
    combos = list(itertools.product(FIELDS.items(), fonts, sizes, THEMES, treatments, jpegs))
    if limit: combos = combos[:limit]
    t0 = time.time()
    for k, ((field, (truth, charset)), fname, size, theme, tr, jp) in enumerate(combos, 1):
        font = font_for(fname, size)
        clean = render(truth, font, theme)
        treated = tr.apply(clean, theme)
        if jp: treated = jpeg(treated)
        if tr.kind == "redact":
            rec = ""  # no information: every candidate renders identically
        else:
            rec = beam_attack(treated, font, theme, tr, charset, len(truth), jpeg_target=jp)
        cer = levenshtein(rec, truth) / len(truth)
        rows.append(dict(field=field, font=fname, size=size, theme=theme, treatment=tr.label,
                         jpeg=int(jp), truth=truth, recovered=rec, cer=round(cer, 3), exact=int(rec == truth)))
        tag = f"{field}-{fname}-{size}-{tr.kind}{tr.param:g}{'-jpg' if jp else ''}"
        treated.save(os.path.join(OUT, tag + ".png"))
        print(f"[{k}/{len(combos)}] {tag:40} CER={cer:.2f} rec={rec!r} ({time.time()-t0:.0f}s)", flush=True)
    with open(os.path.join(OUT, "results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print("wrote", os.path.join(OUT, "results.csv"), len(rows), "rows")

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--quick", action="store_true", help="one font, one size, no jpeg")
    a = ap.parse_args()
    if a.quick:
        main(limit=a.limit, fonts=["menlo"], sizes=[14], jpegs=(False,))
    else:
        main(limit=a.limit)
