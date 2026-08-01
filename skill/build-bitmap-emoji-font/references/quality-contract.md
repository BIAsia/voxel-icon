# Bitmap emoji font quality contract

## Manifest

Require:

- `family`: font family name.
- `canvas_size`: transparent master size, normally 512.
- `target_extent_ratio`: longest visible subject edge divided by canvas size,
  normally 0.75.
- `safe_margin_ratio`: minimum margin on the longest dimension, normally 0.125.
- `demo_font_size`: largest CSS font size used by the validation page.
- `demo_device_scale`: validation device pixel ratio, normally 2.
- `pale_outline`: `luminance_threshold`, pixel `radius`, and `opacity`.
- `glyphs`: `emoji`, `unicode`, `slug`, `label`, and repository-relative
  `source`; optional `scale`, `x_offset`, and `y_offset` are optical corrections.

`unicode` is an array of hexadecimal code points. Preserve variation selectors
and ZWJ sequences instead of reducing them to the first character.
For a sequence ending in `U+FE0F`, also compile the same artwork at its base
codepoint. Require both the base `cmap` mapping and the sequence `GSUB` data so
renderers remain compatible whether they preserve or discard the selector.

## Visual normalization

Use alpha bounds after background extraction and pale-component outlining.
Scale the longest bound to:

`canvas_size × target_extent_ratio × glyph.scale`

Center the result, then apply small explicit optical offsets. Record every
source bound, scale factor, final bound, and margin in `report.json`.

Reject a glyph when:

- its source touches the source canvas edge;
- no subject remains after background extraction;
- the normalized subject crosses the safe margin;
- a clean corner is not fully transparent;
- the bitmap strike is smaller than the validation display's device pixels;
- a Unicode mapping or required color-font table is missing.

Run the Chromium contact-sheet validation with GPU rendering enabled.
Software-only CBDT rendering can partially clip the second occurrence of a
bitmap glyph even when the font metrics and glyph image are correct.

## Background removal

Sample the outer border and use the median as the detected flat background.
Flood-fill only candidate background pixels connected to the canvas border.
Do not remove enclosed white regions merely because their color resembles the
background.

Decontaminate semi-transparent edge pixels with nearby foreground color before
resampling. Add a subtle keyline only around exposed pale pixels so white
components remain legible without placing an opaque tile behind the glyph.

## Font outputs

- Use CBDT/CBLC with the largest square strike that also keeps its signed 8-bit
  bearings valid. With ascender 950, descender -250, and a 1200-unit line
  height, the safe maximum is 160 px.
- Use sbix with one strike at `canvas_size` for Apple rendering.
- Use a smaller CSS display size for CBDT on high-density screens:
  `font_size × device_scale <= cbdt_resolution`.

For larger display artwork, use the transparent master image or build an
SVG/COLRv1 font. Do not upscale a low-resolution CBDT strike.
