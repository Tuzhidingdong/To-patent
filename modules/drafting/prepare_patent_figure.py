#!/usr/bin/env python3
"""Prepare scientific source plots as high-contrast 300-DPI patent drawing assets."""
from __future__ import annotations

import argparse
import glob
import json
import math
import warnings
from pathlib import Path
from typing import Any, Sequence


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


def _resolve_box(box: Any, width: int, height: int, *, description: str) -> tuple[int, int, int, int]:
    """Accept pixel coordinates or coordinates normalized to the 0..1 image extent."""
    if isinstance(box, str):
        values = [part.strip() for part in box.split(",")]
    else:
        try:
            values = list(box)
        except TypeError as exc:
            raise ValueError(f"{description} must contain x1,y1,x2,y2.") from exc
    if len(values) != 4:
        raise ValueError(f"{description} must contain exactly four coordinates.")
    try:
        coordinates = [float(value) for value in values]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{description} coordinates must be numeric.") from exc
    if not all(math.isfinite(value) for value in coordinates):
        raise ValueError(f"{description} coordinates must be finite.")
    if all(0.0 <= value <= 1.0 for value in coordinates):
        x1, y1, x2, y2 = (
            round(coordinates[0] * width),
            round(coordinates[1] * height),
            round(coordinates[2] * width),
            round(coordinates[3] * height),
        )
    else:
        x1, y1, x2, y2 = (round(value) for value in coordinates)
    if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
        raise ValueError(
            f"{description} {x1,y1,x2,y2} is outside the {width}x{height} source image "
            "or has zero/negative area."
        )
    return x1, y1, x2, y2


def _find_chinese_font() -> str | None:
    """Prefer Windows Song/Hei fonts, then installed CJK serif/sans fonts."""
    candidates = [
        Path("C:/Windows/Fonts/simsun.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/System/Library/Fonts/STHeiti Medium.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        Path("/usr/share/fonts/truetype/arphic/uming.ttc"),
        Path("/usr/share/fonts/truetype/arphic/ukai.ttc"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    roots = [Path("/usr/share/fonts"), Path("/Library/Fonts"), Path("C:/Windows/Fonts")]
    preferred = (
        "simsun", "simhei", "msyh", "simfang", "fangsong", "notoserifcjk",
        "notosanscjk", "sourcehanserif", "sourcehansans", "droidsansfallback",
        "wqy", "ukai", "uming", "pingfang", "heiti", "songti",
    )
    discovered: list[str] = []
    for root in roots:
        if root.is_dir():
            for pattern in ("*.ttf", "*.ttc", "*.otf"):
                discovered.extend(glob.glob(str(root / "**" / pattern), recursive=True))
    # Never silently select a Latin-only fallback such as DejaVu or Liberation:
    # it would render replacement labels as missing-glyph boxes.
    discovered = [
        value for value in discovered
        if any(name in Path(value).name.lower() for name in preferred)
    ]
    discovered.sort(key=lambda value: (
        next((index for index, name in enumerate(preferred) if name in Path(value).name.lower()), len(preferred)),
        value.lower(),
    ))
    return discovered[0] if discovered else None


def _load_label_items(labels_json: str | Path | None) -> list[dict[str, Any]]:
    if labels_json is None:
        return []
    path = Path(labels_json)
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(payload, dict):
        payload = payload.get("labels", [])
    if not isinstance(payload, list):
        raise ValueError("labels-json must contain a JSON list or an object with a 'labels' list.")
    if not all(isinstance(item, dict) for item in payload):
        raise ValueError("Every labels-json item must be an object.")
    return payload


def _draw_chinese_labels(image, labels: Sequence[dict[str, Any]]) -> None:
    """White out original text, then redraw Chinese labels in black at the same source coordinates."""
    if not labels:
        return
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError("Pillow is required to redraw Chinese figure labels.") from exc
    font_path = _find_chinese_font()
    if font_path is None:
        raise RuntimeError(
            "No Chinese Song/Hei/CJK font was found. Install SimSun/SimHei or Noto CJK fonts."
        )
    for index, label in enumerate(labels, start=1):
        if "box" not in label or "text" not in label:
            raise ValueError(f"labels-json item {index} requires 'box' and 'text'.")
        text = str(label["text"]).strip()
        if not text:
            raise ValueError(f"labels-json item {index} has empty text.")
        x1, y1, x2, y2 = _resolve_box(
            label["box"], image.width, image.height, description=f"label {index} box"
        )
        rotate = int(label.get("rotate", 0))
        if rotate not in (0, 90):
            raise ValueError(f"labels-json item {index}: rotate must be 0 or 90.")
        align = str(label.get("align", "center")).lower()
        if align not in ("center", "left"):
            raise ValueError(f"labels-json item {index}: align must be 'center' or 'left'.")
        box_width, box_height = x2 - x1, y2 - y1
        work_width, work_height = (
            (box_height, box_width) if rotate == 90 else (box_width, box_height)
        )
        try:
            requested_size = int(label.get("font_size", max(10, round(min(work_width, work_height) * 0.55))))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"labels-json item {index}: font_size must be a positive integer.") from exc
        if requested_size <= 0:
            raise ValueError(f"labels-json item {index}: font_size must be a positive integer.")
        patch = Image.new("L", (work_width, work_height), 255)
        draw = ImageDraw.Draw(patch)
        chosen_font = None
        text_bounds = None
        for font_size in range(requested_size, 5, -1):
            candidate = ImageFont.truetype(font_path, font_size)
            bounds = draw.textbbox((0, 0), text, font=candidate)
            text_width, text_height = bounds[2] - bounds[0], bounds[3] - bounds[1]
            if text_width <= max(1, work_width - 4) and text_height <= max(1, work_height - 4):
                chosen_font, text_bounds = candidate, bounds
                break
        if chosen_font is None or text_bounds is None:
            chosen_font = ImageFont.truetype(font_path, 6)
            text_bounds = draw.textbbox((0, 0), text, font=chosen_font)
        text_width = text_bounds[2] - text_bounds[0]
        text_height = text_bounds[3] - text_bounds[1]
        text_x = 2 if align == "left" else max(0, (work_width - text_width) // 2)
        text_y = max(0, (work_height - text_height) // 2)
        draw.text(
            (text_x - text_bounds[0], text_y - text_bounds[1]),
            text, fill=0, font=chosen_font,
        )
        if rotate == 90:
            patch = patch.rotate(90, expand=True)
        image.paste(patch, (x1, y1))


def _crop_edge_hits(image, box: tuple[int, int, int, int],
                    band_px: int = 2, density_threshold: float = 0.08) -> list[str]:
    """Detect dense dark pixels within two pixels of each proposed crop boundary."""
    region = image.crop(box)
    width, height = region.size
    bands = {
        "left": region.crop((0, 0, min(band_px, width), height)),
        "right": region.crop((max(0, width - band_px), 0, width, height)),
        "top": region.crop((0, 0, width, min(band_px, height))),
        "bottom": region.crop((0, max(0, height - band_px), width, height)),
    }
    hits = []
    for edge, band in bands.items():
        total = band.width * band.height
        if total and sum(band.histogram()[:128]) / total >= density_threshold:
            hits.append(edge)
    return hits


def _write_crop_check(source_path: Path, output_path: Path,
                      box: tuple[int, int, int, int]) -> None:
    from PIL import Image, ImageDraw
    with Image.open(source_path) as opened:
        if "A" in opened.getbands():
            rgba = opened.convert("RGBA")
            background = Image.new("RGBA", rgba.size, "white")
            source = Image.alpha_composite(background, rgba).convert("RGB")
        else:
            source = opened.convert("RGB")
        preview = source.copy()
    x1, y1, x2, y2 = box
    thickness = max(2, round(min(preview.size) * 0.003))
    ImageDraw.Draw(preview).rectangle(
        (x1, y1, x2 - 1, y2 - 1), outline=(255, 0, 0), width=thickness
    )
    preview.save(output_path, format="PNG")


def prepare_patent_figure(
    source: str | Path,
    output_dir: str | Path,
    stem: str | None = None,
    *,
    crop: str | Sequence[float] | None = None,
    labels_json: str | Path | None = None,
) -> dict[str, Path]:
    """Crop/translate a source plot and export 300-DPI grayscale JPG and 1-bit TIFF."""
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
    paths: dict[str, Path] = {
        key: target / f"{name}.{suffix}"
        for key, suffix in (("png", "png"), ("jpg", "jpg"), ("tif", "tif"))
    }
    with Image.open(source_path) as opened:
        if "A" in opened.getbands():
            rgba = opened.convert("RGBA")
            white = Image.new("RGBA", rgba.size, "white")
            gray = Image.alpha_composite(white, rgba).convert("L")
        else:
            gray = opened.convert("L")
        gray = ImageOps.autocontrast(gray, cutoff=0.5)
        labels = _load_label_items(labels_json)
        _draw_chinese_labels(gray, labels)

        if crop is not None:
            crop_box = _resolve_box(crop, gray.width, gray.height, description="crop")
        else:
            ink = gray.point(lambda pixel: 255 if pixel < 246 else 0)
            bbox = ink.getbbox()
            if bbox:
                pad = 24
                crop_box = (
                    max(0, bbox[0] - pad), max(0, bbox[1] - pad),
                    min(gray.width, bbox[2] + pad), min(gray.height, bbox[3] + pad),
                )
            else:
                crop_box = (0, 0, gray.width, gray.height)

        # Always provide a source-image review, including automatic whitespace crops.
        crop_check = target / f"{name}_crop_check.png"
        _write_crop_check(source_path, crop_check, crop_box)
        paths["crop_check"] = crop_check

        edge_hits = _crop_edge_hits(gray, crop_box)
        if edge_hits:
            warnings.warn(
                "CROP_EDGE_TRUNCATION: dense dark pixels touch the proposed crop boundary "
                f"({', '.join(edge_hits)}); check for clipped axes, ticks, labels or neighbouring panels.",
                RuntimeWarning,
                stacklevel=2,
            )
        gray = gray.crop(crop_box)

        ink = gray.point(lambda pixel: 255 if pixel < 246 else 0)
        bbox = ink.getbbox()
        if bbox:
            pad = 24
            gray = gray.crop((
                max(0, bbox[0] - pad), max(0, bbox[1] - pad),
                min(gray.width, bbox[2] + pad), min(gray.height, bbox[3] + pad),
            ))
        gray = gray.point(lambda pixel: 255 if pixel >= 246 else pixel, mode="L")
        max_width_px = int(16.5 * 300 / 2.54)
        max_height_px = int(24.5 * 300 / 2.54)
        scale = min(1.0, max_width_px / gray.width, max_height_px / gray.height)
        if scale < 1.0:
            gray = gray.resize((
                max(1, round(gray.width * scale)),
                max(1, round(gray.height * scale)),
            ), Image.Resampling.LANCZOS)
        threshold = _otsu_threshold(gray)
        bilevel = gray.point(lambda pixel: 0 if pixel < threshold else 255, mode="1")
        gray.save(paths["png"], format="PNG", dpi=(300, 300), optimize=True)
        gray.save(
            paths["jpg"], format="JPEG", dpi=(300, 300), quality=96,
            subsampling=0, optimize=True,
        )
        bilevel.save(paths["tif"], format="TIFF", dpi=(300, 300), compression="tiff_lzw")
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--stem")
    parser.add_argument(
        "--crop", help="Crop box x1,y1,x2,y2 in pixels or normalized 0..1 coordinates."
    )
    parser.add_argument(
        "--labels-json", type=Path,
        help="JSON list of {box:[x1,y1,x2,y2], text, rotate, font_size, align} Chinese label replacements.",
    )
    args = parser.parse_args(argv)
    outputs = prepare_patent_figure(
        args.source, args.output_dir, args.stem,
        crop=args.crop, labels_json=args.labels_json,
    )
    for key, path in outputs.items():
        print(f"{key}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
