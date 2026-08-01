#!/usr/bin/env python3
"""Normalize raster artwork and build validated CBDT and sbix emoji fonts."""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFilter


FONT_ASCENDER = 950
FONT_DESCENDER = -250
FONT_LINE_HEIGHT = FONT_ASCENDER - FONT_DESCENDER
CBDT_SIGNED_OFFSET_MAX = 127


@dataclass(frozen=True)
class GlyphSpec:
    emoji: str
    codepoints: tuple[int, ...]
    slug: str
    label: str
    source: Path
    scale: float = 1.0
    x_offset: int = 0
    y_offset: int = 0

    @property
    def glyph_name(self) -> str:
        return "emoji_u" + "_".join(f"{value:x}" for value in self.codepoints)

    @property
    def variation_base_glyph_name(self) -> Optional[str]:
        if len(self.codepoints) > 1 and self.codepoints[-1] == 0xFE0F:
            return "emoji_u" + "_".join(
                f"{value:x}" for value in self.codepoints[:-1]
            )
        return None

    @property
    def unicode_label(self) -> str:
        return " ".join(f"U+{value:04X}" for value in self.codepoints)


def sample_border(array: np.ndarray, width: int) -> np.ndarray:
    height, image_width = array.shape[:2]
    width = max(1, min(width, height // 4, image_width // 4))
    return np.concatenate(
        (
            array[:width, :, :].reshape(-1, 3),
            array[-width:, :, :].reshape(-1, 3),
            array[width:-width, :width, :].reshape(-1, 3),
            array[width:-width, -width:, :].reshape(-1, 3),
        ),
        axis=0,
    )


def connected_background(candidate: np.ndarray) -> np.ndarray:
    mask = Image.fromarray(
        np.where(candidate, 255, 0).astype(np.uint8)
    ).copy()
    for corner in (
        (0, 0),
        (mask.width - 1, 0),
        (0, mask.height - 1),
        (mask.width - 1, mask.height - 1),
    ):
        if mask.getpixel(corner) == 255:
            ImageDraw.floodfill(mask, corner, 128, thresh=0)
    return np.asarray(mask) == 128


def build_matte(
    rgb: np.ndarray,
    detected_background: np.ndarray,
    tolerance: int,
    feather_limit: int,
) -> tuple[np.ndarray, np.ndarray]:
    delta = np.max(
        np.abs(rgb.astype(np.int16) - detected_background.astype(np.int16)),
        axis=2,
    )
    background = connected_background(delta <= tolerance)
    alpha = np.full(delta.shape, 255, dtype=np.uint8)
    alpha[background] = 0

    dilated = Image.fromarray(background.astype(np.uint8) * 255).filter(
        ImageFilter.MaxFilter(5)
    )
    edge_ring = (np.asarray(dilated) > 0) & ~background
    padded = np.pad(rgb, ((2, 2), (2, 2), (0, 0)), mode="edge")
    foreground_hint = rgb.copy()
    best_delta = delta.copy()
    for y_offset in range(5):
        for x_offset in range(5):
            neighbor = padded[
                y_offset : y_offset + rgb.shape[0],
                x_offset : x_offset + rgb.shape[1],
            ]
            neighbor_delta = np.max(
                np.abs(
                    neighbor.astype(np.int16)
                    - detected_background.astype(np.int16)
                ),
                axis=2,
            )
            replace = neighbor_delta > best_delta
            best_delta[replace] = neighbor_delta[replace]
            foreground_hint[replace] = neighbor[replace]

    denominator = np.maximum(best_delta.astype(np.float32), feather_limit)
    edge_alpha = np.clip(delta / denominator * 255, 0, 255).astype(np.uint8)
    alpha[edge_ring] = np.minimum(alpha[edge_ring], edge_alpha[edge_ring])
    return alpha, foreground_hint


def extract_transparent_subject(source_path: Path) -> tuple[Image.Image, dict[str, Any]]:
    source = Image.open(source_path).convert("RGB")
    rgb = np.asarray(source)
    border = sample_border(rgb, 24)
    detected = np.median(border, axis=0).round().astype(np.uint8)
    border_delta = np.max(
        np.abs(border.astype(np.int16) - detected.astype(np.int16)),
        axis=1,
    )
    border_p95 = float(np.percentile(border_delta, 95))
    border_max = int(np.max(border_delta))
    if border_p95 > 4 or border_max > 8:
        raise RuntimeError(
            f"{source_path}: border is not flat "
            f"(p95={border_p95:.1f}, max={border_max})"
        )

    alpha, foreground_hint = build_matte(
        rgb,
        detected,
        tolerance=max(3, border_max),
        feather_limit=12,
    )
    cleaned = rgb.copy()
    semi = (alpha > 0) & (alpha < 255)
    cleaned[semi] = foreground_hint[semi]
    cleaned[alpha == 0] = 0
    rgba = Image.fromarray(np.dstack((cleaned, alpha)))

    bbox = rgba.getchannel("A").getbbox()
    if bbox is None:
        raise RuntimeError(f"{source_path}: no subject remained")
    if (
        bbox[0] == 0
        or bbox[1] == 0
        or bbox[2] == source.width
        or bbox[3] == source.height
    ):
        raise RuntimeError(f"{source_path}: extracted subject touches source edge")

    return rgba, {
        "source_size": list(source.size),
        "detected_background": [int(value) for value in detected],
        "border_p95": border_p95,
        "border_max": border_max,
        "extracted_bbox": list(bbox),
    }


def add_pale_outline(
    subject: Image.Image,
    luminance_threshold: int,
    radius: int,
    opacity: int,
) -> Image.Image:
    if radius <= 0 or opacity <= 0:
        return subject

    rgba = np.asarray(subject.convert("RGBA"))
    luminance = (
        rgba[:, :, 0].astype(np.float32) * 0.2126
        + rgba[:, :, 1].astype(np.float32) * 0.7152
        + rgba[:, :, 2].astype(np.float32) * 0.0722
    )
    pale_alpha = np.where(
        (luminance >= luminance_threshold) & (rgba[:, :, 3] > 0),
        rgba[:, :, 3],
        0,
    ).astype(np.uint8)
    filter_size = radius * 2 + 1
    expanded = Image.fromarray(pale_alpha).filter(
        ImageFilter.MaxFilter(filter_size)
    )
    subject_alpha = rgba[:, :, 3]
    exposed = np.clip(
        np.asarray(expanded).astype(np.int16) - subject_alpha.astype(np.int16),
        0,
        opacity,
    ).astype(np.uint8)
    outline = Image.new("RGBA", subject.size, (58, 58, 58, 0))
    outline.putalpha(Image.fromarray(exposed))
    return Image.alpha_composite(outline, subject)


def normalize_visual_size(
    subject: Image.Image,
    canvas_size: int,
    target_extent_ratio: float,
    safe_margin_ratio: float,
    scale_correction: float,
    x_offset: int,
    y_offset: int,
) -> tuple[Image.Image, dict[str, Any]]:
    alpha_bbox = subject.getchannel("A").getbbox()
    if alpha_bbox is None:
        raise RuntimeError("No alpha bounds available for normalization")
    cropped = subject.crop(alpha_bbox)

    target_extent = round(canvas_size * target_extent_ratio * scale_correction)
    safe_margin = round(canvas_size * safe_margin_ratio)
    if target_extent > canvas_size - safe_margin * 2:
        raise RuntimeError(
            f"Target extent {target_extent} exceeds safe area "
            f"{canvas_size - safe_margin * 2}"
        )

    scale_factor = target_extent / max(cropped.size)
    normalized_size = (
        max(1, round(cropped.width * scale_factor)),
        max(1, round(cropped.height * scale_factor)),
    )
    resized = cropped.resize(normalized_size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    origin = (
        (canvas_size - resized.width) // 2 + x_offset,
        (canvas_size - resized.height) // 2 + y_offset,
    )
    canvas.alpha_composite(resized, origin)

    final_bbox = canvas.getchannel("A").getbbox()
    if final_bbox is None:
        raise RuntimeError("Normalized subject is empty")
    margins = [
        final_bbox[0],
        final_bbox[1],
        canvas_size - final_bbox[2],
        canvas_size - final_bbox[3],
    ]
    if min(margins) < safe_margin - 1:
        raise RuntimeError(
            f"Normalized subject violates {safe_margin}px safe margin: {margins}"
        )
    if any(canvas.getpixel(point)[3] != 0 for point in (
        (0, 0),
        (canvas_size - 1, 0),
        (0, canvas_size - 1),
        (canvas_size - 1, canvas_size - 1),
    )):
        raise RuntimeError("Normalized canvas corner is not transparent")

    return canvas, {
        "measured_bbox": list(alpha_bbox),
        "target_extent": target_extent,
        "scale_factor": scale_factor,
        "normalized_size": list(normalized_size),
        "origin": list(origin),
        "final_bbox": list(final_bbox),
        "margins": margins,
    }


def write_svg_wrapper(png_path: Path, svg_path: Path, size: int) -> None:
    encoded = base64.b64encode(png_path.read_bytes()).decode("ascii")
    svg_path.write_text(
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'viewBox="0 0 {size} {size}" width="{size}" height="{size}">'
            f'<image width="{size}" height="{size}" '
            f'href="data:image/png;base64,{encoded}"/>'
            "</svg>"
        ),
        encoding="utf-8",
    )


def run_nanoemoji(
    nanoemoji: Path,
    root: Path,
    family: str,
    svg_paths: list[Path],
    output_path: Path,
    color_format: str,
    bitmap_resolution: int,
    build_dir: Path,
) -> None:
    command = [
        str(nanoemoji),
        f"--family={family}",
        f"--color_format={color_format}",
        f"--output_file={output_path}",
        f"--build_dir={build_dir}",
        "--upem=1024",
        "--width=1024",
        f"--ascender={FONT_ASCENDER}",
        f"--descender={FONT_DESCENDER}",
        "--linegap=0",
        "--keep_glyph_names",
        "--nouse_pngquant",
        "--nouse_zopflipng",
        f"--bitmap_resolution={bitmap_resolution}",
        *(str(path) for path in svg_paths),
    ]
    environment = os.environ.copy()
    environment["PATH"] = (
        f"{nanoemoji.resolve().parent}{os.pathsep}{environment.get('PATH', '')}"
    )
    subprocess.run(command, cwd=root, env=environment, check=True)


def inspect_font(
    font_path: Path,
    expected_tables: tuple[str, ...],
    glyphs: tuple[GlyphSpec, ...],
    root: Path,
) -> dict[str, Any]:
    font = TTFont(font_path)
    tables = sorted(font.keys())
    missing_tables = [table for table in expected_tables if table not in tables]
    if missing_tables:
        raise RuntimeError(f"{font_path}: missing tables {missing_tables}")

    cmap = font.getBestCmap() or {}
    mappings: dict[str, Any] = {}
    for glyph in glyphs:
        if len(glyph.codepoints) == 1:
            mapped = cmap.get(glyph.codepoints[0])
            if mapped is None:
                raise RuntimeError(
                    f"{font_path}: missing {glyph.unicode_label}"
                )
            mappings[glyph.unicode_label] = mapped
        else:
            if "GSUB" not in tables:
                raise RuntimeError(
                    f"{font_path}: sequence {glyph.unicode_label} lacks shaping data"
                )
            if glyph.variation_base_glyph_name is not None:
                base_mapping = cmap.get(glyph.codepoints[0])
                if base_mapping is None:
                    raise RuntimeError(
                        f"{font_path}: sequence {glyph.unicode_label} "
                        "lacks a base-codepoint fallback"
                    )
                mappings[glyph.unicode_label] = {
                    "base": base_mapping,
                    "sequence": "GSUB",
                }
            else:
                mappings[glyph.unicode_label] = {"sequence": "GSUB"}

    return {
        "path": str(font_path.relative_to(root)),
        "bytes": font_path.stat().st_size,
        "tables": tables,
        "mappings": mappings,
    }


def load_manifest(
    manifest_path: Path,
) -> tuple[dict[str, Any], tuple[GlyphSpec, ...], Path]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    root = manifest_path.resolve().parents[1]
    glyphs = tuple(
        GlyphSpec(
            emoji=item["emoji"],
            codepoints=tuple(int(value, 16) for value in item["unicode"]),
            slug=item["slug"],
            label=item["label"],
            source=(root / item["source"]).resolve(),
            scale=float(item.get("scale", 1.0)),
            x_offset=int(item.get("x_offset", 0)),
            y_offset=int(item.get("y_offset", 0)),
        )
        for item in manifest["glyphs"]
    )
    return manifest, glyphs, root


def write_demo(
    output_dir: Path,
    family: str,
    glyphs: tuple[GlyphSpec, ...],
    font_size: int,
) -> None:
    cards = "\n".join(
        (
            '<article class="card">'
            f'<div class="glyph-pair"><span class="glyph light">{glyph.emoji}</span>'
            f'<span class="glyph dark">{glyph.emoji}</span></div>'
            f"<strong>{glyph.label}</strong>"
            f"<code>{glyph.unicode_label}</code>"
            "</article>"
        )
        for glyph in glyphs
    )
    html = f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{family}</title>
<style>
@font-face {{
  font-family: "{family}";
  src: url("./fonts/PixelObjEmojiPoC-CBDT.ttf") format("truetype");
  font-display: block;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  min-height: 100vh;
  padding: 52px;
  color: #171717;
  background: #f4f4f4;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}}
h1 {{ margin: 0 0 8px; font-size: 32px; letter-spacing: -.03em; }}
p {{ margin: 0 0 32px; color: #666; }}
.grid {{
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 14px;
}}
.card {{
  display: grid;
  justify-items: center;
  gap: 10px;
  padding: 18px 12px 16px;
  background: white;
  border: 1px solid #d9d9d9;
  border-radius: 18px;
}}
.glyph-pair {{ display: flex; gap: 8px; }}
.glyph {{
  display: grid;
  width: 116px;
  height: 116px;
  place-items: center;
  overflow: visible;
  font-family: "{family}";
  font-size: {font_size}px;
  line-height: 1;
  border-radius: 12px;
}}
.light {{ background: #ededed; }}
.dark {{ background: #27272a; }}
strong {{ font-size: 15px; }}
code {{ color: #777; font-size: 12px; }}
.inline {{ margin-top: 30px; font-size: 28px; }}
.inline .emoji {{
  font-family: "{family}";
  font-size: 1em;
}}
</style>
<body>
  <h1>{family}</h1>
  <p>Visually normalized transparent glyphs on light and dark backgrounds.</p>
  <main class="grid">{cards}</main>
  <div class="inline">
    Inline:
    {" ".join(f'<span class="emoji">{glyph.emoji}</span>' for glyph in glyphs)}
  </div>
</body>
</html>
"""
    (output_dir / "demo.html").write_text(html, encoding="utf-8")


def resolve_chrome(explicit_path: Optional[Path]) -> Path:
    candidates = []
    if explicit_path is not None:
        candidates.append(explicit_path)
    candidates.extend(
        (
            Path(
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
            ),
            Path("/usr/bin/google-chrome"),
            Path("/usr/bin/chromium"),
        )
    )
    for command in ("google-chrome", "chromium", "chromium-browser"):
        resolved = shutil.which(command)
        if resolved:
            candidates.append(Path(resolved))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise RuntimeError(
        "Chrome or Chromium is required for visual validation; pass --chrome"
    )


def render_demo_screenshot(
    chrome: Path,
    output_dir: Path,
    device_scale: int,
    glyph_count: int,
) -> dict[str, Any]:
    screenshot = output_dir / "demo-chrome@2x.png"
    columns = 5
    rows = math.ceil(glyph_count / columns)
    viewport_width = 1600
    viewport_height = 360 + rows * 250
    if screenshot.exists():
        screenshot.unlink()
    with tempfile.TemporaryDirectory(
        prefix="pixel-obj-font-chrome-"
    ) as profile_dir:
        command = [
            str(chrome),
            "--headless=new",
            "--hide-scrollbars",
            "--allow-file-access-from-files",
            f"--force-device-scale-factor={device_scale}",
            f"--user-data-dir={profile_dir}",
            f"--window-size={viewport_width},{viewport_height}",
            "--virtual-time-budget=3000",
            f"--screenshot={screenshot}",
            (output_dir / "demo.html").resolve().as_uri(),
        ]
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        deadline = time.monotonic() + 20
        previous_size = -1
        stable_checks = 0
        while time.monotonic() < deadline:
            if screenshot.is_file():
                current_size = screenshot.stat().st_size
                if current_size > 0 and current_size == previous_size:
                    stable_checks += 1
                else:
                    stable_checks = 0
                previous_size = current_size
                if stable_checks >= 2:
                    break
            if process.poll() is not None and not screenshot.is_file():
                break
            time.sleep(0.1)
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=3)
        except ProcessLookupError:
            pass
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=3)
        if not screenshot.is_file() or stable_checks < 2:
            raise RuntimeError("Chrome visual validation failed")

    with Image.open(screenshot) as image:
        screenshot_size = list(image.size)
    expected_size = [
        viewport_width * device_scale,
        viewport_height * device_scale,
    ]
    if screenshot_size != expected_size:
        raise RuntimeError(
            f"Chrome screenshot size {screenshot_size} != {expected_size}"
        )
    return {
        "chrome": str(chrome),
        "path": str(screenshot),
        "device_scale": device_scale,
        "size": screenshot_size,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--nanoemoji",
        type=Path,
        default=Path("nanoemoji"),
    )
    parser.add_argument("--chrome", type=Path)
    args = parser.parse_args()

    manifest, glyphs, root = load_manifest(args.manifest.resolve())
    output_dir = args.output.resolve()
    glyph_dir = output_dir / "glyphs"
    svg_dir = output_dir / "svg"
    font_dir = output_dir / "fonts"
    build_dir = output_dir / "build"
    for directory in (glyph_dir, svg_dir, font_dir, build_dir):
        directory.mkdir(parents=True, exist_ok=True)

    canvas_size = int(manifest["canvas_size"])
    target_extent_ratio = float(manifest["target_extent_ratio"])
    safe_margin_ratio = float(manifest["safe_margin_ratio"])
    demo_font_size = int(manifest["demo_font_size"])
    demo_device_scale = int(manifest["demo_device_scale"])
    pale_outline = manifest["pale_outline"]
    cbdt_resolution = min(
        255,
        math.floor(
            CBDT_SIGNED_OFFSET_MAX
            * FONT_LINE_HEIGHT
            / FONT_ASCENDER
        ),
    )
    sbix_resolution = canvas_size
    required_demo_pixels = demo_font_size * demo_device_scale
    if required_demo_pixels > cbdt_resolution:
        raise RuntimeError(
            f"CBDT {cbdt_resolution}px strike is too small for "
            f"{demo_font_size}px at {demo_device_scale}x "
            f"({required_demo_pixels}px required)"
        )

    svg_paths: list[Path] = []
    glyph_report: list[dict[str, Any]] = []
    for glyph in glyphs:
        extracted, extraction_report = extract_transparent_subject(glyph.source)
        outlined = add_pale_outline(
            extracted,
            int(pale_outline["luminance_threshold"]),
            int(pale_outline["radius"]),
            int(pale_outline["opacity"]),
        )
        normalized, normalization_report = normalize_visual_size(
            outlined,
            canvas_size,
            target_extent_ratio,
            safe_margin_ratio,
            glyph.scale,
            glyph.x_offset,
            glyph.y_offset,
        )
        png_path = glyph_dir / f"{glyph.glyph_name}.png"
        svg_path = svg_dir / f"{glyph.glyph_name}.svg"
        normalized.save(png_path, optimize=True)
        write_svg_wrapper(png_path, svg_path, canvas_size)
        svg_paths.append(svg_path)
        variation_base_glyph_name = glyph.variation_base_glyph_name
        if variation_base_glyph_name is not None:
            base_svg_path = svg_dir / f"{variation_base_glyph_name}.svg"
            write_svg_wrapper(png_path, base_svg_path, canvas_size)
            svg_paths.append(base_svg_path)
        glyph_report.append(
            {
                "emoji": glyph.emoji,
                "unicode": glyph.unicode_label,
                "label": glyph.label,
                "source": str(glyph.source.relative_to(root)),
                "png": str(png_path.relative_to(root)),
                "variation_base_alias": variation_base_glyph_name,
                "extraction": extraction_report,
                "normalization": normalization_report,
            }
        )

    cbdt_path = font_dir / "PixelObjEmojiPoC-CBDT.ttf"
    sbix_path = font_dir / "PixelObjEmojiPoC-sbix.ttf"
    run_nanoemoji(
        args.nanoemoji,
        root,
        manifest["family"],
        svg_paths,
        cbdt_path,
        "cbdt",
        cbdt_resolution,
        build_dir / "cbdt",
    )
    run_nanoemoji(
        args.nanoemoji,
        root,
        manifest["family"],
        svg_paths,
        sbix_path,
        "sbix",
        sbix_resolution,
        build_dir / "sbix",
    )

    write_demo(
        output_dir,
        manifest["family"],
        glyphs,
        demo_font_size,
    )
    browser_validation = render_demo_screenshot(
        resolve_chrome(args.chrome),
        output_dir,
        demo_device_scale,
        len(glyphs),
    )
    browser_validation["path"] = str(
        Path(browser_validation["path"]).relative_to(root)
    )

    report = {
        "family": manifest["family"],
        "visual_contract": {
            "canvas_size": canvas_size,
            "target_extent_ratio": target_extent_ratio,
            "safe_margin_ratio": safe_margin_ratio,
            "demo_font_size": demo_font_size,
            "demo_device_scale": demo_device_scale,
            "required_demo_pixels": required_demo_pixels,
            "cbdt_resolution": cbdt_resolution,
            "sbix_resolution": sbix_resolution,
        },
        "glyphs": glyph_report,
        "fonts": [
            inspect_font(cbdt_path, ("CBDT", "CBLC"), glyphs, root),
            inspect_font(sbix_path, ("sbix",), glyphs, root),
        ],
        "browser_validation": browser_validation,
    }
    (output_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
