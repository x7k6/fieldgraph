"""Build Fieldgraph's deterministic, fictional Meridian Field Network vault.

    python data/generate_sample.py [--output DIRECTORY]

A rerun leaves identical files untouched. A name collision with different
content (including a symlink) fails before writing; unrelated files are kept.
No network, third-party packages, or generated programs are needed.
"""

import argparse
import csv
import io
import json
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from statistics import median


DEFAULT_OUTPUT = Path(__file__).resolve().parent / "sample_vault"
NETWORK = "Meridian Field Network"


@dataclass(frozen=True)
class Station:
    name: str
    basin: str
    instrument: str
    variable: str
    column: str
    unit: str
    baseline: int  # Hundredths of the stated unit
    step: int
    question: str
    crosscheck: str

    @property
    def slug(self):
        return self.name.removesuffix(" Observatory").lower().replace(" ", "-")


STATIONS = (
    Station("Alder Creek Observatory", "Juniper Basin", "Solstice Weir",
            "stream discharge", "discharge_m3_s", "m3/s", 264, 7,
            "How long does the snowmelt pulse persist below the shaded tributary?",
            "Compare the staff gauge with the surveyed brass notch on the weir."),
    Station("Reed Marsh Observatory", "Juniper Basin", "Sedge Well",
            "water table depth", "depth_cm", "cm", 3190, -48,
            "Does the sedge terrace store runoff after the main channel recedes?",
            "Lower the reference tape from the same mark on the well casing."),
    Station("Copper Tarn Observatory", "Cirque Basin", "Moraine Chain",
            "lake temperature", "temperature_deg_c", "deg C", 520, 32,
            "When does the shallow inlet warm relative to the central lake?",
            "Read the reference thermometer at the same depth as the chain."),
    Station("Larch Ridge Observatory", "Cirque Basin", "Summit Pillow",
            "snow water equivalent", "snow_water_mm", "mm", 22100, -405,
            "How much water remains in the north-facing snow patch?",
            "Compare the pillow reading with the nearby marked snow course."),
    Station("Kestrel Sound Observatory", "Estuary Basin", "Beacon Float",
            "tidal range", "tidal_range_m", "m", 175, 4,
            "How different are daily tidal ranges at the sheltered pier?",
            "Check the float against the pier staff at the turning tide."),
    Station("Willow Fen Observatory", "Estuary Basin", "Peat Lysimeter",
            "seepage", "seepage_mm", "mm", 690, 14,
            "Does the peat margin retain water after a freshwater pulse?",
            "Compare the sealed collector with the duplicate on the boardwalk."),
    Station("Ochre Bluff Observatory", "Mesa Basin", "Terrace Radiometer",
            "shortwave irradiance", "irradiance_w_m2", "W/m2", 38100, 605,
            "How does passing cloud change light received by the upland terrace?",
            "Level the sensor head and inspect the reference panel for dust."),
    Station("Glass Dune Observatory", "Mesa Basin", "Dune Probe",
            "soil moisture", "moisture_pct", "%", 1760, -23,
            "How quickly does the dune surface dry after a rain pulse?",
            "Compare the probe with the marked quadrat on the sheltered slope."),
)

# A reproducible seasonal curve and eight fixed observation days per visit.
ROUNDS = ((3, "March", 0), (4, "April", 1), (5, "May", 3), (6, "June", 5),
          (7, "July", 4), (8, "August", 2), (9, "September", 1))
DAYS = (2, 5, 9, 12, 16, 19, 23, 26)
DEVIATIONS = (-2, 0, 1, -1, 2, 0, 1, -1)


def bundle_names(site, month_name):
    stem = f"{site.slug}-{month_name.lower()}"
    return (f"{stem}-field-note.md", f"{stem}-readings.csv",
            f"{stem.replace('-', '_')}_summary.py", f"{stem}-review.js")


def make_bundle(site, partner, round_info, site_number):
    month, month_name, seasonal = round_info
    note, table, analysis, view = bundle_names(site, month_name)
    station_dir = f"stations/{site.slug}"
    directory = f"{station_dir}/2025-{month:02}"
    reference = site.baseline + seasonal * site.step
    review_index = (site_number + month) % len(DAYS)
    values = [Decimal(reference + site.step * delta) / 100 for delta in DEVIATIONS]
    accepted = [value for i, value in enumerate(values) if i != review_index]
    table_buffer = io.StringIO(newline="")
    writer = csv.writer(table_buffer, lineterminator="\n")
    writer.writerow(("station", "basin", "date_utc", "instrument", site.column,
                     "unit", "quality", "field_remark"))
    for i, (day, value) in enumerate(zip(DAYS, values)):
        review = i == review_index
        remark = (f"Reference comparison, repeat before acceptance.\n{site.crosscheck}"
                  if review else "Reference comparison complete.")
        writer.writerow((site.name, site.basin, f"2025-{month:02}-{day:02}",
                         site.instrument, f"{value:.2f}", site.unit,
                         "review" if review else "accepted", remark))

    note_text = f"""# {site.name} · {month_name} field note

{site.name} uses the {site.instrument} to measure {site.variable} in {site.basin}.
The {NETWORK} log for {month_name} 2025 contains eight synthetic observation days.
Field question: {site.question}

## Observations

The median accepted {site.variable} was **{median(accepted):.2f} {site.unit}**.
The {month_name} {DAYS[review_index]} observation is flagged for review and is excluded from that median.
Reference check: {site.crosscheck}

## Evidence trail

- [Dated readings and quality flags]({table})
- [Reproduce the median]({analysis}) · [Build the review list]({view})
- [Station profile](../profile.md) · [Paired station: {partner.name}](../../{partner.slug}/profile.md)
"""
    python_text = f'''"""Accepted {site.variable} at {site.name}, {month_name} 2025.

{NETWORK} / {site.basin}. Input: {table}.
The review flag marks a pending comparison with the {site.instrument}.
"""

import csv
from decimal import Decimal
from pathlib import Path
from statistics import median


def accepted_median(directory: Path) -> Decimal:
    """Return the station median in {site.unit}; omit rows awaiting review."""
    with (directory / "{table}").open(encoding="utf-8", newline="") as stream:
        values = [Decimal(row["{site.column}"]) for row in csv.DictReader(stream)
                  if row["station"] == "{site.name}" and row["quality"] == "accepted"]
    if not values:
        raise ValueError("No accepted readings in this field round")
    return median(values)
'''
    js_text = f'''// Review ledger for {site.name} · {month_name} 2025 · {site.basin}.
// The {site.instrument} measures {site.variable}. Source: {table}
// Pass parsed measurement rows; retain the original observation date.
export function reviewLedger(readings) {{
  const station = {json.dumps(site.name)};
  return readings
    .filter(row => row.station === station && row.quality === "review")
    .map(row => ({{
      station,
      date: row.date_utc,
      value: Number(row.{site.column}),
      unit: {json.dumps(site.unit)},
      note: row.field_remark,
    }}));
}}
'''
    return {f"{directory}/{name}": text for name, text in
            ((note, note_text), (table, table_buffer.getvalue()),
             (analysis, python_text), (view, js_text))}


def documents():
    """Return relative POSIX paths and UTF-8 text for the complete vault."""
    files = {}
    guide = [f"# {NETWORK}: watershed atlas", "",
             "A fictional, reproducible 2025 field season across four watersheds.",
             "Each station pairs with another site in its basin. Follow a field note",
             "to the observations, the median calculation, and the review ledger.", "",
             "## Network directory", ""]
    for i, site in enumerate(STATIONS):
        partner = STATIONS[i ^ 1]
        station_dir = f"stations/{site.slug}"
        guide.append(f"- [{site.name}]({station_dir}/profile.md) — {site.basin}; {site.variable}.")
        profile = [f"# {site.name}", "",
                   f"{site.name} uses the {site.instrument} to measure {site.variable} in {site.basin}.",
                   f"Joint programme: {NETWORK}. Field question: {site.question}", "",
                   f"Paired site: [{partner.name}](../{partner.slug}/profile.md). "
                   f"Its {partner.variable} series provides a second view of the same basin.",
                   "", "## 2025 visits", ""]
        for month, month_name, seasonal in ROUNDS:
            note = bundle_names(site, month_name)[0]
            profile.append(f"- [{month_name} · field observations](2025-{month:02}/{note})")
            files.update(make_bundle(site, partner, (month, month_name, seasonal), i))
        files[f"{station_dir}/profile.md"] = "\n".join(profile + ["", "[Network atlas](../../atlas.md)", ""])
    files["atlas.md"] = "\n".join(guide) + "\n"
    return files


def generate(output: Path):
    root = output.absolute()
    files = {root / name: text.encode("utf-8") for name, text in documents().items()}
    directories = {root}
    for path in files:
        parent = path.parent
        while parent != root:
            directories.add(parent)
            parent = parent.parent
    # Validate the whole plan before creating even the first document. Do not
    # resolve a target symlink or use a manifest that could authorize deletions.
    ordered = sorted(directories, key=lambda path: (len(path.parts), path))
    for directory in ordered:
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise ValueError(f"directory conflict: {directory}")
    create = []
    for path, content in sorted(files.items()):
        if path.is_symlink():
            raise ValueError(f"refusing to follow symlink: {path}")
        if not path.exists():
            create.append(path)
        elif not (path.is_file() and path.stat().st_size == len(content) and path.read_bytes() == content):
            raise ValueError(f"refusing to overwrite existing file: {path}")
    for directory in ordered:
        directory.mkdir(parents=True, exist_ok=True)
    for path in create:
        # Exclusive creation also protects a file added since the preflight.
        with path.open("xb") as stream:
            stream.write(files[path])
    return len(create), len(files) - len(create)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help=f"vault directory (default: {DEFAULT_OUTPUT})")
    args = parser.parse_args(argv)
    try:
        created, unchanged = generate(args.output)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    print(f"{NETWORK}: {created} created, {unchanged} unchanged in {args.output}")


if __name__ == "__main__":
    sys.exit(main())
