"""RADARSAT-2 acquisitions from the EODMS daily parquet files, with nothing opened or fetched.

A daily file ``rs2_<YYYY-MM-DD>.parquet`` holds one row per record of the EODMS RADARSAT-2 catalogue
acquired that day (filed by acquisition start). The catalogue is the RAW one
(``Radarsat2RawProducts``): it lists acquisitions, not processed products, so there is no GRD or
SLC to choose. Each record is one scene: its footprint (four corners, as for RCM), its
acquisition start and end, its beam (``position``, for example ``SCWA`` or ``U15W2``),
polarizations, pass direction and look side.

The EODMS title (``rsat2_20250928_N8145E11864``: the day and the rounded centre) is not unique, so
each scene is named from the catalogue fields, ending with its EODMS record id:

    RS2_20250928_235246_SCWA_HH_HV_RAW_33852123

The catalogue lists one acquisition segment several times (about 2.4% of the records repeat
another's beam, start, end and polarizations): one record per segment is kept, the lowest record
id, and the others are listed. Two records that start together but end apart are different cuts
of one datatake, and both are kept.

The local archive, when given, holds L1 products processed from some of these acquisitions
(mostly ScanSAR Wide SGF, a few SCF), filed ``<root>/<polarizations>/<YYYY>/<DOY>/<product>``,
for example ``VV_VH/2025/016/RS2_OK167503_PK1521143_DK1489202_SCWA_20250116_153113_VV_VH_SGF``.
The folder name does not name the record (its beam is ``XXXX`` on a fifth of the products), but
the ``product.xml`` beside the imagery does: its ``imageId`` is the catalogue's, the datatake.
The catalogue cuts a datatake into several records, so a product is paired with the record of
its ``imageId`` and polarizations that its zero-Doppler time span overlaps longest. A record can
have several archive products (one frame delivered under several orders, or cut differently):
the longest overlap wins, then a real order over the placeholder ``OK99999``, then the name.
"""

from datetime import datetime, timedelta
import fnmatch
import hashlib
import logging
import math
from pathlib import Path
import re

import pyarrow as pa
import pyarrow.parquet as pq
from shapely.errors import GEOSException

from .output import file_identity
from .rcm_parquet import _iso, footprint
from .sar_metadata import _utc
from .sar_parquet import _geometry, centre

logger = logging.getLogger(__name__)

SOURCE = "eodms_rs2_daily_parquet"
SCENE_MAPPING = "eodms_rs2_record_footprint_is_one_scene"
SCENE_TIME_SOURCE = "EODMS acquisitionStartDate / acquisitionEndDate"
PRODUCT_TYPE = "RAW"
COLUMNS = [
    "recordId", "title", "productType", "position", "polarization", "acquisitionStartDate",
    "acquisitionEndDate", "geometry",
]
# Read when present. incidenceAngle is one integer per beam (its far-edge incidence, rounded
# down): it anchors the incidence of a beam s1-geometry has no calibration for.
OPTIONAL_COLUMNS = [
    "orbitDirection", "lookOrientation", "segmentQuality", "thisRecordUrl", "imageId",
    "incidenceAngle",
]
_TIME_COLUMNS = ("acquisitionStartDate", "acquisitionEndDate")
_NAME = re.compile(
    r"RS2_(?P<date>\d{8})_(?P<time>\d{6})_(?P<beam>[A-Z0-9]+)_(?P<pols>[HV]{2}(?:_[HV]{2})*)"
    r"_(?P<producttype>RAW)_(?P<record>\d+)"
)
_POLARIZATION = re.compile(r"[HV]{2}")
# The fields of an archive product's product.xml used to pair it with a catalogue record.
_ANNOTATION = re.compile(
    r"<(imageId|polarizations|productType|zeroDopplerTimeFirstLine|zeroDopplerTimeLastLine)"
    r"(?:\s[^>]*)?>([^<]*)<"
)
# The order number of products delivered without one.
_PLACEHOLDER_ORDER = "_OK99999_"


def scene_name(row):
    """Return the scene name of a catalogue record (see the module docstring), or raise
    ValueError when its beam, polarizations or record id cannot be read."""
    beam, record = row.get("position"), row.get("recordId")
    if not isinstance(beam, str) or not re.fullmatch(r"[A-Z0-9]+", beam):
        raise ValueError(f"Unsupported RADARSAT-2 beam: {beam!r}")
    if not isinstance(record, str) or not record.isdigit():
        raise ValueError(f"Unsupported EODMS record id: {record!r}")
    channels = str(row.get("polarization") or "").split()
    if not channels or any(not _POLARIZATION.fullmatch(c) for c in channels):
        raise ValueError(f"Unsupported RADARSAT-2 polarization: {row.get('polarization')!r}")
    start = row["acquisitionStartDate"]
    if not isinstance(start, datetime):
        raise ValueError(f"Expected an acquisition timestamp: {start!r}")
    stamp = _iso(start)
    return (
        f"RS2_{stamp[:10].replace('-', '')}_{stamp[11:19].replace(':', '')}_{beam}_"
        f"{'_'.join(channels)}_{PRODUCT_TYPE}_{record}"
    )


def decode_rs2_name(name):
    """Return the beam (as the mode), polarizations and product type of an RS2 scene name.

    polarization is the first channel (HH for HH_HV), polarizations joins them all (HH+HV).
    Raises ValueError for any other name.
    """
    match = _NAME.fullmatch(name) if isinstance(name, str) else None
    if match is None:
        raise ValueError(f"Unsupported RADARSAT-2 scene name: {name!r}")
    channels = match["pols"].split("_")
    return {
        "mode": match["beam"],
        "polarization": channels[0],
        "polarizations": "+".join(channels),
        "producttype": match["producttype"],
        "mission": "RS2",
    }


def _read_day(path):
    """Return the rows of one daily file as dicts, reading only the columns used.

    Timestamps come back as UTC datetimes whatever the file's unit and zone.
    """
    names = pq.read_schema(path).names
    missing = [c for c in COLUMNS if c not in names]
    if missing:
        raise ValueError(f"EODMS RADARSAT-2 daily parquet file lacks the columns {missing}: {path}")
    table = pq.read_table(path, columns=[*COLUMNS, *(c for c in OPTIONAL_COLUMNS if c in names)])
    for column in _TIME_COLUMNS:
        if pa.types.is_timestamp(table.schema.field(column).type):
            converted = table[column].cast(pa.timestamp("us", tz="UTC"), safe=False)
            table = table.set_column(table.schema.get_field_index(column), column, converted)
    return table.to_pylist()


def _annotation(folder):
    """Return the pairing fields of an archive product (imageId, polarizations, product type and
    zero-Doppler time span), or None when its product.xml cannot be read or lacks them."""
    try:
        text = (folder / "product.xml").read_text(errors="replace")
    except OSError:
        return None
    fields = {}
    for key, value in _ANNOTATION.findall(text):
        fields.setdefault(key, value.strip())
    try:
        span = sorted(
            datetime.fromisoformat(fields[key].replace("Z", "+00:00"))
            for key in ("zeroDopplerTimeFirstLine", "zeroDopplerTimeLastLine")
        )
        return {
            "folder": folder,
            "image": fields["imageId"],
            "polarizations": set(fields["polarizations"].split()),
            "product_type": fields.get("productType"),
            "span": span,
        }
    except (KeyError, ValueError):
        return None


class _Archive:
    """The local RADARSAT-2 archive roots, each day folder listed once and each product's
    product.xml read once."""

    def __init__(self, roots):
        """Search the given roots (None: no archive)."""
        self.roots = None if roots is None else [Path(r) for r in roots]
        self._days = {}
        self.unreadable = []

    def _products(self, day):
        """Return the annotations of the archive products filed on a day, in every root and
        polarization folder."""
        if day not in self._days:
            found = []
            for root in self.roots:
                for polarizations in sorted(root.iterdir()) if root.is_dir() else []:
                    folder = polarizations / day.strftime("%Y/%j")
                    for product in sorted(folder.iterdir()) if folder.is_dir() else []:
                        annotation = _annotation(product)
                        if annotation is None:
                            self.unreadable.append(str(product))
                        else:
                            found.append(annotation)
            self._days[day] = found
        return self._days[day]

    def pair(self, records, first_day, last_day):
        """Pair each archive product filed from first_day to last_day with one catalogue record.

        records are (name, imageId, polarizations, start, end, record id) for every record read,
        selected or not, since consecutive records of a datatake overlap by a few seconds and a
        product belongs to the one it overlaps longest (then the lowest record id). Returns, per
        record name, its products as (folder, product type, overlap in seconds), the one to link
        first: the longest overlap, then a real order over the placeholder, then the name.
        """
        if self.roots is None:
            return {}
        by_image = {}
        for record in records:
            by_image.setdefault(str(record[1]), []).append(record)
        paired = {}
        day = first_day
        while day <= last_day:
            for product in self._products(day):
                best = None
                for name, _, channels, start, end, number in by_image.get(product["image"], []):
                    if not product["polarizations"] <= channels:
                        continue
                    overlap = (min(end, product["span"][1]) - max(start, product["span"][0]))
                    key = (-overlap.total_seconds(), number)
                    if overlap.total_seconds() > 0 and (best is None or key < best[0]):
                        best = (key, name)
                if best is not None:
                    paired.setdefault(best[1], []).append(
                        (product["folder"], product["product_type"], round(-best[0][0], 3))
                    )
            day += timedelta(days=1)
        for products in paired.values():
            products.sort(key=lambda p: (-p[2], _PLACEHOLDER_ORDER in p[0].name, p[0].name))
        return paired


def _choice(value, allowed):
    """Return a catalogue value in lower case when it is one of allowed, else None."""
    value = str(value or "").lower()
    return value if value in allowed else None


def _number(value):
    """Return a finite float, or None for a missing or non-numeric catalogue value."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _product(row, name, start, end):
    """Build the product record of one catalogue record (one scene), linked to its EODMS record
    until link_archive gives it an archive product."""
    corners, pieces = footprint(row["geometry"])
    direction = _choice(row.get("orbitDirection"), ("ascending", "descending"))
    link = row.get("thisRecordUrl")
    product_id = "eodms_" + hashlib.sha256(name.encode()).hexdigest()
    content = {"Start": start, "End": end}
    geometry = _geometry(pieces)
    scene = {
        # Independent of the archive, so a run with or without it gives the same Item ids.
        "Id": "eodms_" + hashlib.sha256((product_id + "/scene").encode()).hexdigest(),
        # A record names an acquisition, not a measurement file.
        "Name": None,
        "Title": row["title"],
        "index": 1,
        "ContentDate": content,
        "GeoFootprint": geometry,
        "Centre": centre(pieces),
        "href": link if isinstance(link, str) and link.startswith("https://") else row["title"],
        "available": True,
    }
    return {
        "Id": product_id,
        "Name": name,
        "ContentDate": content,
        "GeoFootprint": geometry,
        # The corners in continuous longitudes and the catalogue pass direction: with the beam,
        # all the angle model needs.
        "SceneRing": corners,
        "OrbitDirection": direction,
        "OrbitDirectionSource": "catalogue" if direction else None,
        # RADARSAT-2 looks right or left (a few percent of the catalogue): the look direction is
        # 90 degrees clockwise of the heading when right, counter-clockwise when left.
        "LookSide": _choice(row.get("lookOrientation"), ("right", "left")),
        "EodmsTitle": row["title"],
        "EodmsRecordId": row["recordId"],
        "EodmsImageId": None if row.get("imageId") is None else str(row["imageId"]),
        "SegmentQuality": row.get("segmentQuality"),
        "CatalogueIncidence": _number(row.get("incidenceAngle")),
        "ArchiveProducts": [],
        "Imagettes": [scene],
        "SkippedImagettes": [],
    }


def _link_archive(product, paired, searched):
    """Point a scene at the first of its archive products, keep them all on the product record,
    and say whether the archive (when searched) holds it."""
    scene = product["Imagettes"][0]
    product["ArchiveProducts"] = [
        {"folder": str(folder), "product_type": kind, "overlap_seconds": overlap}
        for folder, kind, overlap in paired
    ]
    if paired:
        scene["href"] = paired[0][0].as_uri()
        scene["Title"] = paired[0][0].name
    scene["available"] = not searched or bool(paired)


def discover_rs2(
    start: str,
    end: str,
    missions: tuple[str, ...],
    parquet_root: Path,
    archive_roots: tuple[Path, ...] | None = None,
    product_type: str = PRODUCT_TYPE,
    beams: tuple[str, ...] | None = None,
) -> tuple[list[dict], dict]:
    """Read the EODMS RADARSAT-2 daily files of the covered days and return the scenes to match.

    Keeps the RAW records whose beam matches one of the beams patterns (fnmatch; None keeps every
    beam) and whose acquisition overlaps [start, end), which must already include the time
    tolerance. With archive_roots, each scene is linked to the archive product processed from it
    (see the module docstring). Records that cannot be read, repeats of one acquisition segment
    and scenes absent from the archive are named in the returned provenance.
    """
    first, last = _utc(start), _utc(end)
    if first >= last:
        raise ValueError("start must precede end")
    if tuple(missions) != ("RS2",) or product_type != PRODUCT_TYPE:
        raise ValueError("RADARSAT-2 discovery reads the RS2 RAW catalogue only")
    archive = _Archive(archive_roots)
    provenance = {
        "source": SOURCE,
        "parquet_inputs": [],
        "scanned_files": [],
        "missing_files": [],
        "coverage": {"start": start, "end": end},
        "missions": ["RS2"],
        "product_type": product_type,
        "sar_parquet_root": str(parquet_root),
        "sar_archive_root": None if archive_roots is None else [str(r) for r in archive_roots],
        "sar_beams": None if beams is None else list(beams),
        "coverage_scope": "records listed in the selected daily parquet files",
        "safes_skipped": [],
        "duplicates_dropped": [],
        "imagettes_unavailable": [],
    }
    # Every record read, selected or not, for the archive pairing; and the selected scenes by
    # acquisition segment.
    records, segments, seen, count = [], {}, set(), 0
    first_day = day = first.date() - timedelta(days=1)
    while day <= last.date():
        path = parquet_root / f"rs2_{day.isoformat()}.parquet"
        provenance["scanned_files"].append(str(path))
        if not path.is_file():
            provenance["missing_files"].append(str(path))
            day += timedelta(days=1)
            continue
        provenance["parquet_inputs"].append(file_identity(path))
        for row in _read_day(path):
            if row["productType"] != product_type or row["recordId"] in seen:
                continue
            seen.add(row["recordId"])
            try:
                name = scene_name(row)
                begin, finish = (_iso(row[c]) for c in _TIME_COLUMNS)
                if finish < begin:
                    raise ValueError(f"acquisition ends before it starts: {begin} > {finish}")
            except (ValueError, KeyError) as exc:
                label = row.get("title") or row.get("recordId")
                provenance["safes_skipped"].append({"safe": label, "reason": str(exc)})
                continue
            fields = decode_rs2_name(name)
            records.append((
                name, row.get("imageId"), set(fields["polarizations"].split("+")),
                _utc(begin), _utc(finish), int(row["recordId"]),
            ))
            if beams is not None and not any(fnmatch.fnmatchcase(fields["mode"], b) for b in beams):
                continue
            count += 1
            if not (_utc(begin) < last and _utc(finish) > first):
                continue
            try:
                product = _product(row, name, begin, finish)
            except (ValueError, KeyError, TypeError, GEOSException) as exc:
                provenance["safes_skipped"].append({"safe": name, "reason": str(exc)})
                continue
            segment = (fields["mode"], begin, finish, fields["polarizations"])
            segments.setdefault(segment, []).append((int(row["recordId"]), product))
        day += timedelta(days=1)
    if not provenance["parquet_inputs"]:
        raise ValueError(f"No EODMS RADARSAT-2 daily parquet files found under: {parquet_root}")
    paired = archive.pair(records, first_day, last.date())
    products = []
    for members in segments.values():
        for _, product in members:
            _link_archive(product, paired.get(product["Name"], []), archive.roots is not None)
        # The archived copy first, then the lowest record id.
        members.sort(key=lambda m: (not m[1]["Imagettes"][0]["available"], m[0]))
        kept = members[0][1]
        products.append(kept)
        provenance["duplicates_dropped"].extend(
            {"product": product["Name"], "kept": kept["Name"]} for _, product in members[1:]
        )
        if not kept["Imagettes"][0]["available"]:
            provenance["imagettes_unavailable"].append(
                {"safe": kept["Name"], "index": 1, "name": None,
                 "reason": "acquisition not in the archive"}
            )
    provenance["safes_found"] = count
    provenance["products_selected"] = len(products)
    if archive.roots is not None:
        provenance["archive_products_unreadable"] = sorted(archive.unreadable)
    for key, text, log in [
        ("safes_skipped", "RADARSAT-2 records skipped (unreadable beam, times or footprint)",
         logger.warning),
        ("duplicates_dropped", "RADARSAT-2 records dropped as repeats of one acquisition segment",
         logger.info),
        # The archive holds a few hundred products: most scenes are not in it.
        ("imagettes_unavailable", "RADARSAT-2 scenes not in the archive", logger.info),
        ("archive_products_unreadable", "RADARSAT-2 archive products without a readable"
         " product.xml", logger.warning),
        ("missing_files", "EODMS RADARSAT-2 daily parquet files missing", logger.warning),
    ]:
        if provenance.get(key):
            log("%d %s; listed in the manifest discovery.%s", len(provenance[key]), text, key)
    return sorted(products, key=lambda p: (p["ContentDate"]["Start"], p["Name"])), provenance
