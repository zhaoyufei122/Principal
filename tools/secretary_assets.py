#!/usr/bin/env python3
"""Turn the secretary's art pack into what the APP shows. Never changes how she looks: only cleans and frames.

    python3 tools/secretary_assets.py [--pack <素材包目录>]

  1. --pack: copy the pack's PNGs, untouched, into assets/secretary/source/ under plain names (once per new pack).
  2. Clean each picture: specks the background removal left behind are dropped, and the faint halo on the
     outline is tightened. Colors and drawing are left alone.
  3. Frame the eight states alike: the pictures share one canvas and scale, and each is nudged (a few pixels)
     so the head sits in the same place in every state; switching states then does not make her jump.
  4. Write small WebP files to app/src/assets/secretary/ (states/, cores/, alt/) and manifest.json.

Needs numpy, scipy and Pillow (the system Python has them; the APP itself does not).
"""

import argparse
import json
import shutil
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "assets/secretary/source"
OUT = ROOT / "app/src/assets/secretary"

# plain name -> where it is in the pack (logs/principal_logo/secretary)
PACK = {
    "states/idle.png": "Status/IDLE/Chibi Lavender Tech Idol with Tablet.png",
    "states/thinking.png": "Status/Thinking/Lavender Chibi Tech Assistant.png",
    "states/working.png": "Status/Working/Chibi Lavender Tech Desk Girl.png",
    "states/searching.png": "Status/Searching/Chibi Lavender Detective Researcher.png",
    "states/delegating.png": "Status/Delivery/Chibi Lavender Office Mascot with Documents.png",
    "states/waiting_approval.png": "Status/Wait/Chibi Secretary Holding Approval Document.png",
    "states/completed.png": "Status/Complete/Chibi Lavender Tech Star Cheerleader.png",
    "states/error.png": "Status/Confusion/Chibi Lavender-Haired Tech Girl in Confusion.png",
    # second takes, kept but not used: one has a Claude core painted in (the APP draws the core itself),
    # the other's "?" bubble would read like the error state
    "alt/idle-with-core.png": "Status/IDLE/Chibi Tech Academy Girl with Floating Orb.png",
    "alt/thinking-bubble.png": "Status/Thinking/Lavender Chibi Girl Thinking with Tablet.png",
    "cores/claude.png": "Status/Agent_Logo/Futuristic Orange Starburst Gadget.png",
    "cores/chatgpt.png": "Status/Agent_Logo/Futuristic Teal AI Device Icon.png",
    "cores/gemini.png": "Status/Agent_Logo/Neon Starship Tech Badge.png",
    "cores/deepseek.png": "Status/Agent_Logo/Neon Whale Cyber Badge.png",
    "cores/kimi.png": "Status/Agent_Logo/Futuristic Illuminated K-Tech Module.png",
    "sheets/character-sheet.png": "Principal AI Assistant Character Sheet.png",
    "sheets/core-board.png": "Status/Agent_Logo/Principal AI Core Concept Board.png",
}
STATE_SIZE = (480, 720)  # 2:3 like the art; about 2x the largest size the APP shows
CORE_SIZE = 256
SPECK = 50               # separate bits smaller than this many pixels are leftovers, not drawing
HEAD = (40, 520)         # rows (of 1536) holding the hair and face: what the states are aligned on


def clean(im: Image.Image) -> Image.Image:
    a = np.array(im.convert("RGBA"))
    alpha = a[..., 3].astype(np.float32)
    alpha[alpha < 10] = 0
    labels, n = ndimage.label(alpha > 0)
    if n > 1:
        sizes = ndimage.sum(alpha > 0, labels, range(1, n + 1))
        alpha[np.isin(labels, np.nonzero(sizes < SPECK)[0] + 1)] = 0
    alpha = np.clip((alpha - 12) * 255 / (255 - 12), 0, 255)  # the faint halo goes; the antialiasing stays
    a[..., 3] = alpha.round().astype(np.uint8)
    a[a[..., 3] == 0, :3] = 0
    return Image.fromarray(a, "RGBA")


def resize(im: Image.Image, size: tuple[int, int]) -> Image.Image:
    return im.convert("RGBa").resize(size, Image.LANCZOS).convert("RGBA")  # premultiplied: no dark or light rims


def head_shift(im: Image.Image, ref: np.ndarray) -> tuple[int, int]:
    """The few pixels that put this picture's head where the reference's is."""
    m = (np.array(im.getchannel("A"))[HEAD[0]:HEAD[1]:4, ::4] > 128).astype(np.float32)
    best, shift = -1.0, (0, 0)
    for dy in range(-8, 9):
        for dx in range(-8, 9):
            score = float((np.roll(np.roll(m, dy, 0), dx, 1) * ref).sum())
            if score > best:
                best, shift = score, (dx * 4, dy * 4)
    return shift


def webp(im: Image.Image, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "WEBP", quality=90, alpha_quality=100, method=6)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pack", type=Path, help="素材包目录（含 Status/ 的那一层）")
    args = ap.parse_args()
    if args.pack:
        for name, rel in PACK.items():
            (SOURCE / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(args.pack / rel, SOURCE / name)
        print(f"copied {len(PACK)} originals to {SOURCE.relative_to(ROOT)}")

    manifest = {"states": {}, "alt": {}, "cores": {}}
    ref_im = clean(Image.open(SOURCE / "states/idle.png"))
    ref = (np.array(ref_im.getchannel("A"))[HEAD[0]:HEAD[1]:4, ::4] > 128).astype(np.float32)
    for name in PACK:
        kind, file = name.split("/")
        if kind not in ("states", "alt"):
            continue
        im = clean(Image.open(SOURCE / name))
        dx, dy = head_shift(im, ref)
        framed = Image.new("RGBA", im.size)
        framed.paste(im, (dx, dy))  # negative offsets clip; nothing wraps around
        out = OUT / kind / file.replace(".png", ".webp")
        webp(resize(framed, STATE_SIZE), out)
        manifest[kind][file[:-4]] = {"file": f"{kind}/{out.name}", "source": PACK[name], "shift": [dx, dy]}
        print(f"{name:32} shift {dx:+d},{dy:+d}  {out.stat().st_size // 1024} KB")
    for name in PACK:
        kind, file = name.split("/")
        if kind != "cores":
            continue
        im = clean(Image.open(SOURCE / name))
        box = im.getchannel("A").getbbox()
        im = im.crop(box)
        side = int(max(im.size) * 1.06)  # a little room for the glow's soft edge
        square = Image.new("RGBA", (side, side))
        square.alpha_composite(im, ((side - im.size[0]) // 2, (side - im.size[1]) // 2))
        out = OUT / "cores" / file.replace(".png", ".webp")
        webp(resize(square, (CORE_SIZE, CORE_SIZE)), out)
        manifest["cores"][file[:-4]] = {"file": f"cores/{out.name}", "source": PACK[name]}
        print(f"{name:32} {out.stat().st_size // 1024} KB")
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
