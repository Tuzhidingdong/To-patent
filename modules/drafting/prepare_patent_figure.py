#!/usr/bin/env python3
"""Prepare scientific source plots as high-contrast 300-DPI patent drawing assets."""
from __future__ import annotations

import argparse
from pathlib import Path


def _otsu_threshold(image) -> int:
    histogram = image.histogram()
    total = sum(histogram)
    if not total:
        return 180
    weighted = sum(index * count for index, count in enumerate(histogram))
    background_weight = 0
    background_sum = 0
    best_variance = -1.0
    threshold = 180
    for value, count in enumerate(histogram):
        background_weight += count
        if background_weight == 0:
            continue
        foreground_weight = total - background_weight
        if foreground_weight == 0:
            break
        background_sum += value * count
        mean_background = background_sum / background_weight
        mean_foreground = (weighted - background_sum) / foreground_weight
        variance = background_weight * foreground_weight * (mean_background - mean_foreground) ** 2
        if variance > best_variance:
            best_variance = variance
            threshold = value
    return max(120, min(230, threshold))


def prepare_patent_figure(source: str | Path, output_dir: str | Path,
                          stem: str | None = None) -> dict[str, Path]:
    """Crop whitespace, suppress gray paper, and export L JPEG plus 1-bit TIFF."""
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise RuntimeError("Pillow is required to prepare source figures.") from exc
    source_path = Path(source)
    if not source_path.is_file():
        raise FileNotFoundError(f"Source image does not exist: {source_path}")
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    name = stem or source_path.stem
    paths = {key: target / f"{name}.{suffix}" for key, suffix in
             (("png", "png"), ("jpg", "jpg"), ("tif", "tif"))}
    with Image.open(source_path) as opened:
        if "A" in opened.getbands():
            rgba = opened.convert("RGBA")
            white = Image.new("RGBA", rgba.size, "white")
            gray = Image.alpha_composite(white, rgba).convert("L")
        else:
            gray = opened.convert("L")
        gray = ImageOps.autocontrast(gray, cutoff=0.5)
        ink = gray.point(lambda pixel: 255 if pixel < 246 else 0)
        bbox = ink.getbbox()
        if bbox:
            pad = 24
            gray = gray.crop((max(0, bbox[0]-pad), max(0, bbox[1]-pad),
                              min(gray.width, bbox[2]+pad), min(gray.height, bbox[3]+pad)))
        gray = gray.point(lambda pixel: 255 if pixel >= 246 else pixel, mode="L")
        max_width_px = int(16.5 * 300 / 2.54)
        max_height_px = int(24.5 * 300 / 2.54)
        scale = min(1.0, max_width_px / gray.width, max_height_px / gray.height)
        if scale < 1.0:
            gray = gray.resize((max(1, round(gray.width*scale)),
                                max(1, round(gray.height*scale))), Image.Resampling.LANCZOS)
        threshold = _otsu_threshold(gray)
        bilevel = gray.point(lambda pixel: 0 if pixel < threshold else 255, mode="1")
        gray.save(paths["png"], format="PNG", dpi=(300, 300), optimize=True)
        gray.save(paths["jpg"], format="JPEG", dpi=(300, 300), quality=96,
                  subsampling=0, optimize=True)
        bilevel.save(paths["tif"], format="TIFF", dpi=(300, 300), compression="tiff_lzw")
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--stem")
    args = parser.parse_args(argv)
    outputs = prepare_patent_figure(args.source, args.output_dir, args.stem)
    for key in ("png", "jpg", "tif"):
        print(outputs[key])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
