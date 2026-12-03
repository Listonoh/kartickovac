# Tea Cards

Generate editable tea cards from structured data, adjust them in Inkscape, then prepare print sheets from the edited SVGs.

## Workflow

1. Generate one self-contained SVG per tea:

   ```powershell
   python create.py
   ```

   SVG files are written to `cards/`. The script refuses to overwrite existing SVGs so it cannot silently discard Inkscape edits. Use `--overwrite` only when you intend to regenerate them.

2. Edit the SVG cards in Inkscape. The background artwork, price illustrations, Merriweather text, graph fill, rough brush-like vector outline, and irregular score markers are included in each SVG. The generated layout follows `karta how it should look.png`: tea name and prices with two illustrations at the top, tea title and year in the divider band, then description and note separated by the leaf divider. The `nakoupeno_od` field appears in the bottom-right corner. Merriweather must be installed for the intended typography.

3. Generate one A4 landscape print sheet per edited card:

   ```powershell
   python make_print_sheets.py
   ```

   The script reads the SVGs in `cards/` and writes eight copies of each card, with cut marks, to `print_sheets/`. It does not regenerate or modify the edited card SVGs. By default it also uses the Inkscape command-line interface to export PDF and 300 DPI PNG versions.

   Useful options:

   ```powershell
   python create.py --output-dir cards
   python create.py --overwrite
   python create.py --divider "karty caj predel.png"
   python make_print_sheets.py --export none
   python make_print_sheets.py --input-dir cards --output-dir print_sheets
   python make_print_sheets.py --inkscape-path "C:\Program Files\Inkscape\bin\inkscape.exe"
   ```

   Use `--export none` to create only the A4 SVG sheets. PDF/PNG export requires Inkscape to be installed; the script checks `PATH` and common Windows install locations.

## Card data

Tea details are stored as an array of objects in `karty.json`. Each tea uses these fields:

- `jmeno`, `titulek`, `rok`
- `popis`, `dovetek`, `nakoupeno_od`
- `cena`, `cena_miska` (integer amounts displayed with `Kč`)
- `chutovy_profil` (a score from 0 to 5 for each named axis)

Taste profile axes:

- `květinovost`
- `listovost`
- `zemitost`
- `kouřovost`
- `kořeněnost`
- `oříškovost`
- `sladkost`
- `ovocnost`

The graph is generated from these named scores, so data entry does not depend on array order. Invalid or missing scores stop card generation with an error.

## Artwork and print size

Generated card SVGs are 74 mm wide, and their height follows the template PNG's aspect ratio so the artwork is never stretched. The current 874 × 1211 px template therefore produces cards about 74 × 102.53 mm (slightly shorter than A7). The A4 sheet uses four columns by two rows, scales cards to fit printable margins, and adds corner cut marks.