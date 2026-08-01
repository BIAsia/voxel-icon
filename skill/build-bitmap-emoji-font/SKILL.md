---
name: build-bitmap-emoji-font
description: Convert flat-background icon or emoji images into visually normalized transparent glyph masters, then build and validate CBDT/CBLC and sbix bitmap color fonts. Use when creating an emoji font, replacing Unicode emoji with custom raster artwork, normalizing mixed icon images to one optical size, removing backgrounds safely, fixing clipped bitmap glyphs, or diagnosing blurry color-font rendering.
---

# Build Bitmap Emoji Font

Use the deterministic script in `scripts/build_bitmap_emoji_font.py`. Do not put
raw square source images directly into a font.

## Workflow

1. Create a JSON manifest using the contract in
   `references/quality-contract.md`.
2. Extract only border-connected flat background pixels. Preserve enclosed and
   near-white subject components.
3. Add the configured pale-component keyline before measuring bounds so white
   details remain visible on light UI backgrounds.
4. Measure the alpha bounds, crop the subject, scale its longest visible side
   to the manifest's common target extent, and center it on the canonical
   transparent canvas.
5. Require the normalized alpha bounds to remain inside the configured safe
   margin. Fail instead of silently clipping.
6. Derive the largest legal CBDT strike from its signed 8-bit bearing limit;
   with the default metrics this is 160 px. Build one full-master sbix strike.
7. Require the CBDT strike to contain at least
   `demo_font_size × demo_device_scale` pixels. Lower the demo size or use a
   different font format if the requirement exceeds the derived CBDT limit.
8. For sequences ending in `U+FE0F`, compile a direct base-codepoint alias as
   well as the full sequence. Some browser shaping paths remove the default-
   ignorable variation selector before substitution.
9. Inspect `cmap` and color-font tables, then review both light- and
   dark-background previews. A white-background-only preview is insufficient.
   Keep Chrome's GPU rendering enabled: software-only CBDT rendering can clip
   repeated bitmap glyphs and produce a false validation failure.

## Command

```sh
python scripts/build_bitmap_emoji_font.py \
  --manifest /absolute/path/to/manifest.json \
  --output /absolute/path/to/output \
  --nanoemoji /absolute/path/to/nanoemoji \
  --chrome "/absolute/path/to/Google Chrome"
```

Install the pinned dependencies from `scripts/requirements.txt` in a disposable
virtual environment. Do not add them to the host product's runtime dependencies
unless the user explicitly requests that integration.

Treat `report.json` and the browser screenshot as required build artifacts.
Do not call a font complete from table inspection alone.
