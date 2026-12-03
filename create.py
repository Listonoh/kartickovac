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
COST_DECORATION_UPPER = ROOT / "cost-decoration-upper.png"
COST_DECORATION_LOWER = ROOT / "cost-decoration-lower.png"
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
REFERENCE_WIDTH = 874
REFERENCE_HEIGHT = 1211
GRAPH_CENTER_X = 435
GRAPH_CENTER_Y = 411
GRAPH_RADIUS_X = 200
GRAPH_RADIUS_Y = 200
GRAPH_START_ANGLE = -112.5
GRAPH_SCORE_DISTANCE_PERCENTAGES = {
    0: 0,
    1: 26,
    2: 44,
    3: 61,
    4: 79,
    5: 100,
}
SVG_UNITS_PER_PT = REFERENCE_WIDTH / CARD_WIDTH_MM * 25.4 / 72

DIVIDER_CENTER_Y = 860
DIVIDER_CROP_HEIGHT = 64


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
        f'font-family="Merriweather, serif" '
        f'font-size="{font_size:.2f}" font-weight="{font_weight}" '
        f'font-style="{font_style}" fill="#343434" '
        f'data-max-width="{max_width:.2f}">'
        f'{"".join(tspans)}</text>'
    )


def validate_tea(tea: object, index: int) -> tuple[dict[str, object], str]:
    if not isinstance(tea, dict):
        raise ValueError(f"Tea entry {index} must be a JSON object.")

    required = (
        "jmeno",
        "titulek",
        "rok",
        "popis",
        "dovetek",
        "cena",
        "cena_miska",
        "nakoupeno_od",
    )
    for key in required:
        if key not in tea:
            raise ValueError(f"Tea entry {index} is missing the required field {key!r}.")

    for key in ("jmeno", "titulek", "popis", "dovetek", "nakoupeno_od"):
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
    if set(GRAPH_SCORE_DISTANCE_PERCENTAGES) != set(range(6)):
        raise ValueError(
            "GRAPH_SCORE_DISTANCE_PERCENTAGES must contain scores 0 through 5."
        )
    points = []
    for index, axis in enumerate(PROFILE_AXES):
        angle = math.radians(GRAPH_START_ANGLE + index * 45)
        distance_percentage = GRAPH_SCORE_DISTANCE_PERCENTAGES[profile[axis]]
        if type(distance_percentage) is not int or not 0 <= distance_percentage <= 100:
            raise ValueError(
                f"Graph distance percentage for score {profile[axis]} must be an integer from 0 to 100."
            )
        distance_ratio = distance_percentage / 100
        points.append(
            (
                center_x + math.cos(angle) * radius_x * distance_ratio,
                center_y + math.sin(angle) * radius_y * distance_ratio,
            )
        )
    return points


def polygon_path(points: list[tuple[float, float]]) -> str:
    if not points:
        return ""
    commands = [f"M {points[0][0]:.2f},{points[0][1]:.2f}"]
    commands.extend(f"L {x:.2f},{y:.2f}" for x, y in points[1:])
    commands.append("Z")
    return " ".join(commands)


def render_card(
    tea: dict[str, object],
    image_data: str,
    graph_data: str,
    divider_data: str,
    cost_decoration_upper_data: str,
    cost_decoration_lower_data: str,
    divider_width: int,
    divider_height: int,
    width: int,
    height: int,
) -> str:
    scale_x = width / REFERENCE_WIDTH
    scale_y = height / REFERENCE_HEIGHT
    points = graph_points(tea["chutovy_profil"], width, height)
    markers = "\n".join(
        f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{5 * scale_x:.2f}" '
        'fill="#282828cc" filter="url(#brush-dot)"/>'
        for x, y in points
    )
    profile_path = polygon_path(points)

    name = tea["jmeno"].strip()
    title = tea["titulek"].strip()
    heading = name
    name_size = 14 * SVG_UNITS_PER_PT * scale_x
    title_size = 10 * SVG_UNITS_PER_PT * scale_x

    body_x = 105.12 * scale_x
    body_width = 665 * scale_x
    body_text_size = 10 * SVG_UNITS_PER_PT * scale_x
    body_line_height = 42 * scale_x
    body_lines = wrap_text(tea["popis"], 40)
    note_lines = wrap_text(tea["dovetek"], 40)
    body_y = 794 * scale_y
    divider_y = body_y + (len(body_lines) - 1) * body_line_height + 42 * scale_y
    note_y = divider_y + 65 * scale_y
    note_line_height = 12.5 * SVG_UNITS_PER_PT * scale_x
    if note_y + (len(note_lines) - 1) * note_line_height > height * 0.95:
        raise ValueError(
            f"Text for {name!r} does not fit the card; shorten the description or note."
        )

    divider_scale = width / divider_width
    divider_crop_height = DIVIDER_CROP_HEIGHT * divider_height / REFERENCE_HEIGHT
    divider_crop_top = (
        DIVIDER_CENTER_Y * divider_height / REFERENCE_HEIGHT - divider_crop_height / 2
    )
    divider_display_height = divider_crop_height * divider_scale
    card_height_mm = CARD_WIDTH_MM * height / width

    return f'''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg"
     xmlns:xlink="http://www.w3.org/1999/xlink"
     width="{CARD_WIDTH_MM}mm" height="{card_height_mm:.4f}mm"
     viewBox="0 0 {width} {height}" version="1.1">
  <title>{escape(name)} — tea card</title>
  <defs>
    <clipPath id="taste-profile-cutout" clipPathUnits="userSpaceOnUse">
      <path d="{profile_path}"/>
    </clipPath>
    <filter id="brush-outline" x="-8%" y="-8%" width="116%" height="116%">
      <feTurbulence type="fractalNoise" baseFrequency="0.12" numOctaves="2"
                    seed="7" result="ink-grain"/>
      <feDisplacementMap in="SourceGraphic" in2="ink-grain" scale="1.8"
                         xChannelSelector="R" yChannelSelector="G"/>
    </filter>
    <filter id="brush-dot" x="-20%" y="-20%" width="140%" height="140%">
      <feTurbulence type="fractalNoise" baseFrequency="0.2" numOctaves="2"
                    seed="11" result="dot-grain"/>
      <feDisplacementMap in="SourceGraphic" in2="dot-grain" scale="1.4"
                         xChannelSelector="R" yChannelSelector="G"/>
    </filter>
  </defs>
  <image x="0" y="0" width="{width}" height="{height}"
         preserveAspectRatio="none"
         href="data:image/png;base64,{image_data}"
         xlink:href="data:image/png;base64,{image_data}"/>
  <g id="taste-profile">
    <path d="{profile_path}" fill="#777" fill-opacity="0.12"/>
    <image x="0" y="0" width="{width}" height="{height}"
           preserveAspectRatio="none"
           href="data:image/png;base64,{graph_data}"
           xlink:href="data:image/png;base64,{graph_data}"
           clip-path="url(#taste-profile-cutout)"/>
    <path d="{profile_path}" fill="none" stroke="#646464b4"
          stroke-width="{3.5 * scale_x:.2f}" stroke-linecap="round"
          stroke-linejoin="round"
          stroke-dasharray="{3.5 * scale_x:.2f} {7 * scale_x:.2f}"
          filter="url(#brush-outline)"/>
    {markers}
  </g>
  <g id="tea-heading" fill="#333333" font-family="Merriweather, serif"
     stroke="#1a1a1a" stroke-width="{1.18108 * scale_x:.2f}"
     stroke-linecap="butt" stroke-linejoin="round">
    <text x="{74.04 * scale_x:.2f}" y="{132.69 * scale_y:.2f}"
          font-size="{name_size:.2f}" font-weight="500">{escape(heading)}</text>
  </g>
  <g id="tea-prices" font-family="Merriweather, serif">
    <text x="{674.29 * scale_x:.2f}" y="{99.79 * scale_y:.2f}"
          font-size="{title_size:.2f}" fill="#333333" stroke="#1a1a1a"
          stroke-width="{scale_x:.2f}">{tea["cena"]}</text>
    <text x="{755.80 * scale_x:.2f}" y="{100.23 * scale_y:.2f}"
          font-size="{title_size:.2f}" fill="#323232" stroke="#1a1a1a"
          stroke-width="{scale_x:.2f}">Kč</text>
    <text x="{747.37 * scale_x:.2f}" y="{146.25 * scale_y:.2f}"
          text-anchor="end" font-size="{title_size:.2f}" fill="#808080">{tea["cena_miska"]}</text>
    <text x="{755.80 * scale_x:.2f}" y="{147.02 * scale_y:.2f}"
          font-size="{title_size:.2f}" fill="#808080">Kč</text>
  </g>
  <g id="cost-decorations">
    <image x="{587.20 * scale_x:.2f}" y="{40.86 * scale_y:.2f}"
           width="{86.91 * scale_x:.2f}" height="{86.91 * scale_y:.2f}"
           preserveAspectRatio="none"
           href="data:image/png;base64,{cost_decoration_upper_data}"
           xlink:href="data:image/png;base64,{cost_decoration_upper_data}"/>
    <image x="{635.76 * scale_x:.2f}" y="{103.73 * scale_y:.2f}"
           width="{59.74 * scale_x:.2f}" height="{59.74 * scale_y:.2f}"
           preserveAspectRatio="none" opacity="0.612472"
           href="data:image/png;base64,{cost_decoration_lower_data}"
           xlink:href="data:image/png;base64,{cost_decoration_lower_data}"/>
  </g>
  <g id="tea-title" fill="#4d4d4d" font-family="Merriweather, serif"
     font-weight="500">
    <text x="{62.25 * scale_x:.2f}" y="{690.12 * scale_y:.2f}"
          font-size="{title_size:.2f}">{escape(title)}</text>
    <text x="{803.64 * scale_x:.2f}" y="{693.86 * scale_y:.2f}"
          text-anchor="end" font-size="{title_size:.2f}">{tea["rok"]}</text>
  </g>
  <g id="tea-description">
    {svg_text_lines(body_lines, x=body_x, y=body_y, font_size=body_text_size, line_height=body_line_height, max_width=body_width)}
  </g>
  <svg id="note-divider" x="0" y="{divider_y - divider_display_height / 2:.2f}"
       width="{width}" height="{divider_display_height:.2f}"
       viewBox="0 {divider_crop_top:.2f} {divider_width} {divider_crop_height:.2f}"
       preserveAspectRatio="none">
    <image x="0" y="0" width="{divider_width}" height="{divider_height}"
           preserveAspectRatio="none"
           href="data:image/png;base64,{divider_data}"
           xlink:href="data:image/png;base64,{divider_data}"/>
  </svg>
  <g id="tea-note">
    {svg_text_lines(note_lines, x=body_x, y=note_y, font_size=body_text_size, line_height=note_line_height, max_width=body_width, font_style="italic")}
  </g>
  <g id="tea-source" font-family="Merriweather, serif" fill="#000000"
     opacity="0.612472" font-size="{25 * scale_x:.2f}" font-weight="500">
    <text x="{803.64 * scale_x:.2f}" y="{1185.21 * scale_y:.2f}"
          text-anchor="end">{escape(tea["nakoupeno_od"])}</text>
  </g>
</svg>
'''


def generate(
    data_path: Path,
    template_path: Path,
    graph_path: Path,
    divider_path: Path,
    output_dir: Path,
    *,
    overwrite: bool = False,
) -> list[Path]:
    if not data_path.is_file():
        raise FileNotFoundError(f"Tea data file not found: {data_path}")
    if not template_path.is_file():
        raise FileNotFoundError(f"Template image not found: {template_path}")
    if not graph_path.is_file():
        raise FileNotFoundError(f"Graph image not found: {graph_path}")
    if not divider_path.is_file():
        raise FileNotFoundError(f"Divider image not found: {divider_path}")
    if not COST_DECORATION_UPPER.is_file():
        raise FileNotFoundError(f"Price illustration not found: {COST_DECORATION_UPPER}")
    if not COST_DECORATION_LOWER.is_file():
        raise FileNotFoundError(f"Price illustration not found: {COST_DECORATION_LOWER}")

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
    divider_width, divider_height = png_dimensions(divider_path)
    image_data = base64.b64encode(template_path.read_bytes()).decode("ascii")
    graph_data = base64.b64encode(graph_path.read_bytes()).decode("ascii")
    divider_data = base64.b64encode(divider_path.read_bytes()).decode("ascii")
    cost_decoration_upper_data = base64.b64encode(
        COST_DECORATION_UPPER.read_bytes()
    ).decode("ascii")
    cost_decoration_lower_data = base64.b64encode(
        COST_DECORATION_LOWER.read_bytes()
    ).decode("ascii")
    rendered = [
        (
            output_dir / f"{slug}.svg",
            render_card(
                tea,
                image_data,
                graph_data,
                divider_data,
                cost_decoration_upper_data,
                cost_decoration_lower_data,
                divider_width,
                divider_height,
                width,
                height,
            ),
        )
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
    parser.add_argument("--graph", type=Path, default=ROOT / "karty caj graf.png")
    parser.add_argument("--divider", type=Path, default=ROOT / "karty caj predel.png")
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
            args.graph,
            args.divider,
            args.output_dir,
            overwrite=args.overwrite,
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        parser.exit(2, f"error: {error}\n")
    for path in created:
        print(f"Created {path}")


if __name__ == "__main__":
    main()