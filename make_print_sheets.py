"""Arrange edited card SVGs into one printable A4 landscape sheet per card."""

from __future__ import annotations

import argparse
import base64
import re
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parent
A4_WIDTH_MM = 297
A4_HEIGHT_MM = 210
MARGIN_MM = 5
GAP_MM = 2
COLUMNS = 4
ROWS = 2
SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_CANDIDATES = (
    Path(r"C:\Program Files\Inkscape\bin\inkscape.exe"),
    Path(r"C:\Program Files\Inkscape\inkscape.exe"),
)


def format_number(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


def svg_length_mm(value: str) -> float:
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]*)?|\.[0-9]+)\s*(mm|cm|in|pt|pc|px)?\s*", value)
    if match is None:
        raise ValueError(f"Unsupported SVG length: {value!r}")
    number = float(match.group(1))
    unit = match.group(2) or "px"
    factors = {
        "mm": 1,
        "cm": 10,
        "in": 25.4,
        "pt": 25.4 / 72,
        "pc": 25.4 / 6,
        "px": 25.4 / 96,
    }
    return number * factors[unit]


def card_dimensions(svg_path: Path) -> tuple[float, float]:
    try:
        root = ElementTree.parse(svg_path).getroot()
    except ElementTree.ParseError as error:
        raise ValueError(f"Invalid SVG {svg_path}: {error}") from error
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError(f"File is not an SVG document: {svg_path}")

    width = root.get("width")
    height = root.get("height")
    view_box = root.get("viewBox") or root.get("viewbox")
    if (width is None or height is None) and view_box:
        values = [float(value) for value in re.split(r"[\s,]+", view_box.strip())]
        if len(values) != 4 or values[2] <= 0 or values[3] <= 0:
            raise ValueError(f"Invalid SVG viewBox in {svg_path}")
        width = width or f"{values[2]}px"
        height = height or f"{values[3]}px"
    if width is None or height is None:
        raise ValueError(f"SVG must specify width and height: {svg_path}")

    width_mm = svg_length_mm(width)
    height_mm = svg_length_mm(height)
    if width_mm <= 0 or height_mm <= 0:
        raise ValueError(f"SVG dimensions must be positive: {svg_path}")
    return width_mm, height_mm


def crop_marks(x: float, y: float, width: float, height: float) -> str:
    gap = 0.4
    length = 1.2
    marks = []
    for x_direction in (-1, 1):
        for y_direction in (-1, 1):
            corner_x = x if x_direction < 0 else x + width
            corner_y = y if y_direction < 0 else y + height
            horizontal_start = corner_x + x_direction * gap
            horizontal_end = horizontal_start + x_direction * length
            vertical_start = corner_y + y_direction * gap
            vertical_end = vertical_start + y_direction * length
            marks.append(
                f"M {format_number(horizontal_start)} {format_number(corner_y)} "
                f"L {format_number(horizontal_end)} {format_number(corner_y)} "
                f"M {format_number(corner_x)} {format_number(vertical_start)} "
                f"L {format_number(corner_x)} {format_number(vertical_end)}"
            )
    return (
        f'<path d="{" ".join(marks)}" fill="none" stroke="#222" '
        'stroke-width="0.18" stroke-linecap="square"/>'
    )


def make_sheet_svg(card_path: Path, card_svg: bytes) -> str:
    card_width, card_height = card_dimensions(card_path)
    usable_width = A4_WIDTH_MM - 2 * MARGIN_MM
    usable_height = A4_HEIGHT_MM - 2 * MARGIN_MM
    cell_width = (usable_width - (COLUMNS - 1) * GAP_MM) / COLUMNS
    cell_height = (usable_height - (ROWS - 1) * GAP_MM) / ROWS
    scale = min(cell_width / card_width, cell_height / card_height)
    placed_width = card_width * scale
    placed_height = card_height * scale
    card_data = base64.b64encode(card_svg).decode("ascii")
    images = []
    marks = []

    for row in range(ROWS):
        for column in range(COLUMNS):
            cell_x = MARGIN_MM + column * (cell_width + GAP_MM)
            cell_y = MARGIN_MM + row * (cell_height + GAP_MM)
            x = cell_x + (cell_width - placed_width) / 2
            y = cell_y + (cell_height - placed_height) / 2
            images.append(
                f'<image x="{format_number(x)}" y="{format_number(y)}" '
                f'width="{format_number(placed_width)}" height="{format_number(placed_height)}" '
                f'preserveAspectRatio="none" '
                f'href="data:image/svg+xml;base64,{card_data}"/>'
            )
            marks.append(crop_marks(x, y, placed_width, placed_height))

    title = card_path.stem.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="{SVG_NS}" width="{A4_WIDTH_MM}mm" height="{A4_HEIGHT_MM}mm"
     viewBox="0 0 {A4_WIDTH_MM} {A4_HEIGHT_MM}" version="1.1">
  <title>A4 print sheet — {title}</title>
  <rect x="0" y="0" width="{A4_WIDTH_MM}" height="{A4_HEIGHT_MM}" fill="#fff"/>
  <g id="cards">
    {"".join(images)}
  </g>
  <g id="cut-marks">
    {"".join(marks)}
  </g>
</svg>
'''


def find_inkscape(explicit_path: Path | None) -> Path | None:
    if explicit_path is not None:
        if not explicit_path.is_file():
            raise FileNotFoundError(f"Inkscape executable not found: {explicit_path}")
        return explicit_path
    on_path = shutil.which("inkscape")
    if on_path:
        return Path(on_path)
    for candidate in INKSCAPE_CANDIDATES:
        if candidate.is_file():
            return candidate
    return None


def export_sheet(
    inkscape: Path,
    sheet_path: Path,
    formats: tuple[str, ...],
    dpi: int,
) -> list[Path]:
    outputs = []
    for output_format in formats:
        output_path = sheet_path.with_suffix(f".{output_format}")
        command = [
            str(inkscape),
            str(sheet_path),
            f"--export-filename={output_path}",
        ]
        if output_format == "png":
            command.append(f"--export-dpi={dpi}")
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            details = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(
                f"Inkscape failed to export {output_path.name}: {details or 'unknown error'}"
            )
        outputs.append(output_path)
    return outputs


def generate_sheets(
    input_dir: Path,
    output_dir: Path,
    *,
    export: str = "both",
    inkscape_path: Path | None = None,
    dpi: int = 300,
) -> list[Path]:
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Edited-card folder not found: {input_dir}")
    cards = sorted(path for path in input_dir.glob("*.svg") if path.is_file())
    if not cards:
        raise ValueError(f"No SVG cards found in {input_dir}")
    formats_by_option = {
        "none": (),
        "pdf": ("pdf",),
        "png": ("png",),
        "both": ("pdf", "png"),
    }
    if export not in formats_by_option:
        raise ValueError(f"Unsupported export option: {export}")
    exporter = None
    if formats_by_option[export]:
        exporter = find_inkscape(inkscape_path)
        if exporter is None:
            raise FileNotFoundError(
                "Inkscape CLI was not found. Install Inkscape, add it to PATH, "
                "or pass --inkscape-path. Use --export none to create only A4 SVG sheets."
            )

    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = []
    for card_path in cards:
        card_svg = card_path.read_bytes()
        sheet_path = output_dir / f"{card_path.stem}_A4.svg"
        sheet_path.write_text(make_sheet_svg(card_path, card_svg), encoding="utf-8")
        outputs.append(sheet_path)
        if exporter is not None:
            formats = formats_by_option[export]
            outputs.extend(export_sheet(exporter, sheet_path, formats, dpi))
    return outputs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=ROOT / "cards")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "print_sheets")
    parser.add_argument(
        "--export",
        choices=("none", "pdf", "png", "both"),
        default="both",
        help="Also export the A4 SVG through Inkscape (default: both PDF and PNG).",
    )
    parser.add_argument("--inkscape-path", type=Path, default=None)
    parser.add_argument("--dpi", type=int, default=300, help="PNG export resolution.")
    args = parser.parse_args()
    if args.dpi <= 0:
        parser.error("--dpi must be a positive integer.")
    try:
        created = generate_sheets(
            args.input_dir,
            args.output_dir,
            export=args.export,
            inkscape_path=args.inkscape_path,
            dpi=args.dpi,
        )
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(2, f"error: {error}\n")
    for path in created:
        print(f"Created {path}")


if __name__ == "__main__":
    main()
