"""Outline the wordmark from Archivo, so the lockup files need no font.

    python scripts/outline_wordmark.py path/to/Archivo[wdth,wght].ttf

Archivo is under the SIL Open Font License (github.com/google/fonts, ofl/archivo). The script
shapes "ignition" at weight 800 and ".cafe" at weight 600, both at 125 percent width and with the
nav's tracking,
and writes their outlines in units of 1/1000 em to scripts/wordmark.json, which make_brand.py reads.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

RUNS = (("ignition", 800), (".cafe", 600))
WIDTH = 125
TRACKING = -10  # the nav sets letter-spacing: -.01em


def main() -> None:
    path = Path(sys.argv[1])
    blob = hb.Blob(path.read_bytes())
    font = TTFont(path)
    upem = font["head"].unitsPerEm
    k = 1000 / upem
    out, x = [], 0.0
    for text, weight in RUNS:
        loc = {"wght": weight, "wdth": WIDTH}
        hfont = hb.Font(hb.Face(blob))
        hfont.set_variations(loc)
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(hfont, buf, {"kern": True, "liga": True})
        glyphs = font.getGlyphSet(location=loc)
        order = font.getGlyphOrder()
        pen = SVGPathPen(glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            gx = x + pos.x_offset * k
            glyphs[order[info.codepoint]].draw(TransformPen(pen, (k, 0, 0, -k, gx, -pos.y_offset * k)))
            x += pos.x_advance * k + TRACKING
        out.append({"text": text, "weight": weight, "d": pen.getCommands()})
    target = Path(__file__).with_name("wordmark.json")
    target.write_text(json.dumps({"font": "Archivo", "width": WIDTH, "units": "1/1000 em, baseline at y = 0",
                                  "advance": round(x, 1), "runs": out}, indent=1) + "\n")
    print(f"wrote {target}, advance {x:.0f}")


if __name__ == "__main__":
    main()
