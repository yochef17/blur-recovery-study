# Can blurred, pixelated or redacted text be recovered? — a 480-case test

Data and code behind the DataBlur study **"We tried to recover blurred, pixelated and redacted text. Here's what came back."** (link added on publication).

## Result in one table

Known-font attacker (knows font, size, field charset, and the obfuscation), beam search over characters. 6 fields × 2 fonts (Arial, Menlo) × 2 sizes (14/20 px @2x) × 10 treatments × JPEG q80 on/off = 480 cases.

| Treatment | Mean CER | Exact recovery | After JPEG q80 |
|---|---|---|---|
| Transparent (20% opacity) | 0.00 | 100% | 0.00 / 100% |
| Blur σ 2 px | 0.00 | 100% | 0.00 / 100% |
| Blur σ 4 px | 0.03 | 92% | 0.10 / 88% |
| Pixelate 4 px | 0.11 | 71% | 0.11 / 71% |
| Pixelate 8 px | 0.49 | 8% | 0.49 / 8% |
| Blur σ 8 px | 0.57 | 21% | 0.64 / 17% |
| Pixelate 12 px | 0.63 | 21% | 0.63 / 21% |
| Pixelate 16 px | 0.83 | 0% | 0.84 / 0% |
| Blur σ 12 px | 0.84 | 4% | 0.87 / 0% |
| Solid redaction | 1.00 | 0% | 1.00 / 0% |

Rule of thumb from the data: blur σ or pixel block below ~0.3× the font size → text comes back; 0.4–0.6× → a third to a half of the characters still leak; ≥0.8× → near chance. JPEG recompression does not materially change recoverability. Only a solid box leaked nothing.

## Reproduce

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python experiment.py            # full matrix, ~25 min on a laptop → out/results.csv + out/*.png
python experiment.py --quick    # one font, one size, no JPEG, ~2 min
```

Fonts are read from macOS system paths (`Arial.ttf`, `Menlo.ttc`); on Linux/Windows point `FONTS` in `experiment.py` at local files. Results will differ slightly with different font files — the thresholds should not.

## Files

- `experiment.py` — render samples → apply treatments → known-font beam-search attack → CER/exact per case.
- `results.csv` — 480 rows: `field, font, size, theme, treatment, jpeg, truth, recovered, cer, exact`.
- `samples/` — the 480 treated images the attacker saw (`<field>-<font>-<size>-<treatment>[-jpg].png`).

## Method notes

- Treatments are applied to the rendered text at 2× device pixel ratio: gaussian blur (σ in CSS px), box pixelation (block in CSS px), 20% opacity over the background ("transparent"), solid foreground box ("redact"). JPEG q80 via Pillow.
- The attacker renders candidate strings with the same font/size/position, applies the same treatment, and compares mean-squared error against the target over the region the prefix determines (minus the blur halo). Beam width 6. This is the principled form of what Depix does for pixelation, generalised to blur and opacity.
- Redact is scored CER 1.0 by construction: every candidate renders to the same box.
- Limitations: known-font/known-treatment attacker (realistic for screenshots of common UIs); two fonts, two sizes, dark theme only; no screen-photo or video noise; simple beam search — a floor on what an attacker can do, not a ceiling.

## License

CC BY 4.0 — use it, cite it. Suggested citation: DataBlur (2026), *Can blurred, pixelated or redacted text be recovered? A 480-case test*, https://github.com/yochef17/blur-recovery-study

Questions, extensions, corrections: support@datablur.app
