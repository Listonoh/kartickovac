"""Generate editable, self-contained SVG tea cards from karty.json."""

from __future__ import annotations

import argparse
import base64
import json
import math
import re
import unicodedata
from pathlib import Path
from textwrap import wrap
from xml.sax.saxutils import escape


ROOT = Path(__file__).resolve().parent
PROFILE_AXES = (
    "květinovost",
    "listovost",
    "zemitost",
    "kouřovost",
    "kořeněnost",
    "oříškovost",
    "sladkost",
    "ovocnost",
)

CARD_WIDTH_MM = 74
CARD_HEIGHT_MM = 105
REFERENCE_WIDTH = 874
REFERENCE_HEIGHT = 1211
GRAPH_CENTER_X = 435
GRAPH_CENTER_Y = 411
GRAPH_RADIUS_X = 200
GRAPH_RADIUS_Y = 200
GRAPH_START_ANGLE = -112.5


def png_dimensions(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Template is not a valid PNG: {path}")
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def safe_slug(value: str, fallback: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_value).strip("-").lower()
    return slug or fallback


def wrap_text(value: str, max_characters: int) -> list[str]:
    return wrap(
        value.strip(),
        width=max_characters,
        break_long_words=False,
        break_on_hyphens=False,
    ) or [""]


def svg_text_lines(
    lines: list[str],
    *,
    x: float,
    y: float,
    font_size: float,
    line_height: float,
    max_width: float,
    font_weight: int = 400,
    font_style: str = "normal",
) -> str:
    tspans = []
    for index, line in enumerate(lines):
        dy = 0 if index == 0 else line_height
        tspans.append(
            f'<tspan x="{x:.2f}" dy="{dy:.2f}">{escape(line)}</tspan>'
        )
    return (
        f'<text x="{x:.2f}" y="{y:.2f}" text-anchor="start" '
        f'font-family="Georgia, \'Times New Roman\', serif" '
        f'font-size="{font_size:.2f}" font-weight="{font_weight}" '
        f'font-style="{font_style}" fill="#343434" '
        f'data-max-width="{max_width:.2f}">'
        f'{"".join(tspans)}</text>'
    )


def validate_tea(tea: object, index: int) -> tuple[dict[str, object], str]:
    if not isinstance(tea, dict):
        raise ValueError(f"Tea entry {index} must be a JSON object.")

    required = ("jmeno", "titulek", "rok", "popis", "dovetek", "cena", "cena_miska")
    for key in required:
        if key not in tea:
            raise ValueError(f"Tea entry {index} is missing the required field {key!r}.")

    for key in ("jmeno", "titulek", "popis", "dovetek"):
        if not isinstance(tea[key], str) or not tea[key].strip():
            raise ValueError(f"Tea entry {index} field {key!r} must be non-empty text.")

    for key in ("rok", "cena", "cena_miska"):
        if type(tea[key]) is not int or tea[key] < 0:
            raise ValueError(f"Tea entry {index} field {key!r} must be a non-negative integer.")

    profile = tea.get("chutovy_profil")
    if not isinstance(profile, dict):
        raise ValueError(
            f"Tea entry {index} field 'chutovy_profil' must map each taste axis to a score."
        )
    if set(profile) != set(PROFILE_AXES):
        missing = sorted(set(PROFILE_AXES) - set(profile))
        extra = sorted(set(profile) - set(PROFILE_AXES))
        raise ValueError(
            f"Tea entry {index} has an invalid taste profile; missing={missing}, extra={extra}."
        )
    for axis, score in profile.items():
        if type(score) is not int or not 0 <= score <= 5:
            raise ValueError(
                f"Tea entry {index} score for {axis!r} must be an integer from 0 to 5."
            )

    return tea, safe_slug(tea["jmeno"], f"tea-{index:03d}")


def graph_points(profile: dict[str, int], width: int, height: int) -> list[tuple[float, float]]:
    scale_x = width / REFERENCE_WIDTH
    scale_y = height / REFERENCE_HEIGHT
    center_x = GRAPH_CENTER_X * scale_x
    center_y = GRAPH_CENTER_Y * scale_y
    radius_x = GRAPH_RADIUS_X * scale_x
    radius_y = GRAPH_RADIUS_Y * scale_y
    points = []
    for index, axis in enumerate(PROFILE_AXES):
        angle = math.radians(GRAPH_START_ANGLE + index * 45)
        ratio = profile[axis] / 5
        points.append(
            (
                center_x + math.cos(angle) * radius_x * ratio,
                center_y + math.sin(angle) * radius_y * ratio,
            )
        )
    return points


def render_card(tea: dict[str, object], image_data: str, width: int, height: int) -> str:
    scale = width / REFERENCE_WIDTH
    points = graph_points(tea["chutovy_profil"], width, height)
    point_list = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
    markers = "\n".join(
        f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{5 * scale:.2f}" '
        f'fill="#171717" stroke="#fff" stroke-width="{1.4 * scale:.2f}"/>'
        for x, y in points
    )

    name = tea["jmeno"].strip()
    title = tea["titulek"].strip()
    name_size = min(58 * scale, 700 * scale / max(len(name) * 0.58, 1))
    title_size = min(31 * scale, 720 * scale / max(len(title) * 0.55, 1))
    metadata = (
        f'{tea["rok"]}  ·  {tea["cena"]} Kč  ·  miska {tea["cena_miska"]} Kč'
    )
    body_x = 82 * scale
    body_width = 710 * scale
    body_size = 32 * scale
    body_line_height = 40 * scale
    body_lines = wrap_text(tea["popis"], 46)
    note_lines = wrap_text(tea["dovetek"], 54)
    body_y = 777 * height / REFERENCE_HEIGHT
    note_y = body_y + len(body_lines) * body_line_height + 24 * scale
    note_line_height = 34 * scale
    if note_y + (len(note_lines) - 1) * note_line_height > height * 0.94:
        raise ValueError(
            f"Text for {name!r} does not fit the card; shorten the description or note."
        )

    return f'''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg"
     xmlns:xlink="http://www.w3.org/1999/xlink"
     width="{CARD_WIDTH_MM}mm" height="{CARD_HEIGHT_MM}mm"
     viewBox="0 0 {width} {height}" version="1.1">
  <title>{escape(name)} — tea card</title>
  <defs>
    <pattern id="graph-texture" width="8" height="8" patternUnits="userSpaceOnUse">
      <path d="M-2,2 L2,-2 M0,8 L8,0 M6,10 L10,6 M-2,6 L2,10 M0,0 L8,8 M6,-2 L10,2"
            fill="none" stroke="#555" stroke-width="0.75" opacity="0.58"/>
    </pattern>
  </defs>
  <image x="0" y="0" width="{width}" height="{height}"
         preserveAspectRatio="none"
         href="data:image/png;base64,{image_data}"
         xlink:href="data:image/png;base64,{image_data}"/>
  <g id="taste-profile">
    <polygon points="{point_list}" fill="#777" fill-opacity="0.12"/>
    <polygon points="{point_list}" fill="url(#graph-texture)"
             stroke="#333" stroke-width="{3 * scale:.2f}"
             stroke-linejoin="round"/>
    {markers}
  </g>
  <g id="tea-heading" text-anchor="middle" fill="#343434"
     font-family="Georgia, 'Times New Roman', serif">
    <text x="{width / 2:.2f}" y="{108 * scale:.2f}"
          font-size="{name_size:.2f}" font-weight="700">{escape(name)}</text>
    <text x="{width / 2:.2f}" y="{150 * scale:.2f}"
          font-size="{title_size:.2f}" font-style="italic">{escape(title)}</text>
  </g>
  <text id="tea-metadata" x="{width / 2:.2f}" y="{680 * height / REFERENCE_HEIGHT:.2f}"
        text-anchor="middle" font-family="Georgia, 'Times New Roman', serif"
        font-size="{29 * scale:.2f}" fill="#343434">{escape(metadata)}</text>
  <g id="tea-description">
    {svg_text_lines(body_lines, x=body_x, y=body_y, font_size=body_size, line_height=body_line_height, max_width=body_width)}
  </g>
  <g id="tea-note">
    {svg_text_lines(note_lines, x=body_x, y=note_y, font_size=27 * scale, line_height=note_line_height, max_width=body_width, font_style="italic")}
  </g>
</svg>
'''


def generate(
    data_path: Path,
    template_path: Path,
    output_dir: Path,
    *,
    overwrite: bool = False,
) -> list[Path]:
    if not data_path.is_file():
        raise FileNotFoundError(f"Tea data file not found: {data_path}")
    if not template_path.is_file():
        raise FileNotFoundError(f"Template image not found: {template_path}")

    raw_data = json.loads(data_path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw_data, list) or not raw_data:
        raise ValueError("Tea data must be a non-empty JSON array.")

    validated = []
    seen_slugs: set[str] = set()
    for index, raw_tea in enumerate(raw_data, start=1):
        tea, slug = validate_tea(raw_tea, index)
        if slug in seen_slugs:
            raise ValueError(f"Tea names produce a duplicate output filename: {slug}.svg")
        seen_slugs.add(slug)
        validated.append((tea, slug))

    width, height = png_dimensions(template_path)
    image_data = base64.b64encode(template_path.read_bytes()).decode("ascii")
    rendered = [
        (output_dir / f"{slug}.svg", render_card(tea, image_data, width, height))
        for tea, slug in validated
    ]
    existing = [path for path, _ in rendered if path.exists()]
    if existing and not overwrite:
        names = ", ".join(path.name for path in existing)
        raise FileExistsError(
            f"Refusing to overwrite existing card SVG(s): {names}. "
            "Use --overwrite only if you intend to replace your edits."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    for path, content in rendered:
        path.write_text(content, encoding="utf-8")
    return [path for path, _ in rendered]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "karty.json")
    parser.add_argument("--template", type=Path, default=ROOT / "karty caj.png")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "cards")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace existing SVGs (this can discard manual Inkscape edits).",
    )
    args = parser.parse_args()
    try:
        created = generate(
            args.data,
            args.template,
            args.output_dir,
            overwrite=args.overwrite,
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        parser.exit(2, f"error: {error}\n")
    for path in created:
        print(f"Created {path}")


if __name__ == "__main__":
    main()