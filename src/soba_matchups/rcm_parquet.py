"""RCM (RADARSAT Constellation Mission) products from the EODMS daily parquet files, with no
product opened and nothing fetched.

A daily file ``rcm_<YYYY-MM-DD>.parquet`` holds one row per product of the EODMS catalogue
acquired that day. Each product is one scene: its footprint (four corners, never cut at the
dateline: a scene across it has vertices on both sides of 180 degrees) and its acquisition
start and end are all that is used. The product title names the satellite, the order, the
product and its part, the beam, the datatake start, the polarizations and the product type:

    RCM2_OK2266695_PK2487505_7_SC30MD_20230320_235803_HH_HV_GRD

The catalogue lists one acquisition segment once per order: about a fifth of the rows repeat
another's satellite, beam, start, end, polarizations and type. One product per segment is kept
(the one in the local archive, then the lowest product number) and the others are listed.

The archive is only asked whether a product folder exists, under
``<root>/rcm-<n>/<beam, lower case>/<YYYY>/<DOY>/<title>``, dated by the title's datatake; the
local archive spans several roots, searched in order.
"""

from datetime import datetime, timedelta, timezone
import fnmatch
import hashlib
import logging
from pathlib import Path
import re

import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from shapely.affinity import translate
from shapely.errors import GEOSException
from shapely.geometry import Polygon, box

from .output import file_identity
from .sar_metadata import _utc
from .sar_parquet import _geometry, centre, scene_corners

logger = logging.getLogger(__name__)

SOURCE = "eodms_daily_parquet"
SCENE_MAPPING = "eodms_product_footprint_is_one_scene"
SCENE_TIME_SOURCE = "EODMS acquisitionStartDate / acquisitionEndDate"
COLUMNS = ["title", "productType", "acquisitionStartDate", "acquisitionEndDate", "geometry"]
# Read when present: the catalogue pass direction. Its incidenceAngle is not read: it is one
# value per beam mode (52 for both SC50MA and SC50MC, 0 on every SC50ME product), not the scene's.
OPTIONAL_COLUMNS = ["orbitDirection"]
_TIME_COLUMNS = ("acquisitionStartDate", "acquisitionEndDate")
_TITLE = re.compile(
    r"(?P<mission>RCM[123])_OK(?P<order>\d+)_PK(?P<pk>\d+)_(?P<part>\d+)_(?P<beam>[A-Z0-9]+)_"
    r"(?P<date>\d{8})_(?P<time>\d{6})_(?P<pols>[HVC][HV](?:_[HVC][HV])*)_(?P<producttype>[A-Z]{3})"
)


def _fields(name):
    """Return the regex match of an RCM product title, or raise ValueError."""
    match = _TITLE.fullmatch(name) if isinstance(name, str) else None
    if match is None:
        raise ValueError(f"Unsupported RCM product title: {name!r}")
    return match


def decode_rcm_name(name):
    """Return the beam (as the mode), polarizations and product type of an RCM product title.

    polarization is the first channel of the title (HH for HH_HV, CH for the compact CH_CV);
    polarizations joins them all (HH+HV, CH+CV, HH+HV+VH+VV). Raises ValueError for any other
    name, such as the catalogue's placeholder titles (Result 406).
    """
    match = _fields(name)
    channels = match["pols"].split("_")
    return {
        "mode": match["beam"],
        "polarization": channels[0],
        "polarizations": "+".join(channels),
        "producttype": match["producttype"],
        "mission": match["mission"],
    }


def _iso(value):
    """Format a catalogue timestamp as a UTC ISO8601 string with microseconds and a Z."""
    if not isinstance(value, datetime):
        raise ValueError(f"Expected an acquisition timestamp: {value!r}")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _ring(value):
    """Return the footprint of a catalogue row (WKB, or WKT text on some days) as one ring of
    (lon, lat), closing vertex dropped."""
    geometry = shapely.from_wkt(value) if isinstance(value, str) else shapely.from_wkb(value)
    if geometry is None or geometry.geom_type != "Polygon":
        kind = None if geometry is None else geometry.geom_type
        raise ValueError(f"Expected one footprint polygon, got {kind}")
    return [(float(x), float(y)) for x, y in list(geometry.exterior.coords)[:-1]]


def _winding(ring):
    """Total longitude turned going once round the ring: about 0, or +-360 around a pole."""
    return sum((x1 - x0 + 180) % 360 - 180 for (x0, _), (x1, _) in zip(ring, ring[1:] + ring[:1]))


def split_dateline(corners):
    """Return the footprint as rings in [-180, 180]: the corners themselves, or, for a scene
    across the dateline, its two pieces either side of it, which meet at exactly +-180.

    corners have continuous longitudes (sar_parquet.scene_corners), so they lie within 360
    degrees of the first one; the piece beyond 180 or -180 is moved back by 360.
    """
    polygon = Polygon(corners)
    pieces = []
    for low, offset in ((-180, 0), (180, -360), (-540, 360)):
        part = polygon.intersection(box(low, -90, low + 360, 90))
        if part.is_empty or part.area == 0:
            continue
        if part.geom_type != "Polygon":
            raise ValueError(f"The footprint is cut at the dateline into a {part.geom_type}")
        part = translate(part, xoff=offset)
        pieces.append([(float(x), float(y)) for x, y in list(part.exterior.coords)[:-1]])
    if not pieces:
        raise ValueError("Empty footprint")
    return pieces


def footprint(value):
    """Return the scene corners (continuous longitudes) and its rings in [-180, 180].

    A footprint around a pole, or one that is not a valid polygon once its longitudes are made
    continuous (some near-pole catalogue footprints cross themselves), raises ValueError.
    """
    ring = _ring(value)
    if abs(_winding(ring)) > 180:
        raise ValueError("the footprint encircles a pole: not one polygon in longitude/latitude")
    try:
        corners = scene_corners([ring])
    except ValueError as exc:
        raise ValueError(f"the footprint is not one valid polygon ({exc})") from exc
    return corners, split_dateline(corners)


def _read_day(path):
    """Return the rows of one daily file as dicts, reading only the columns used.

    Timestamps come back as UTC datetimes whatever the file's unit (ms or us) and zone.
    """
    names = pq.read_schema(path).names
    missing = [c for c in COLUMNS if c not in names]
    if missing:
        raise ValueError(f"EODMS daily parquet file lacks the columns {missing}: {path}")
    table = pq.read_table(path, columns=[*COLUMNS, *(c for c in OPTIONAL_COLUMNS if c in names)])
    for column in _TIME_COLUMNS:
        if pa.types.is_timestamp(table.schema.field(column).type):
            converted = table[column].cast(pa.timestamp("us", tz="UTC"), safe=False)
            table = table.set_column(table.schema.get_field_index(column), column, converted)
    return table.to_pylist()


class _Archive:
    """The local RCM archive roots, each day folder listed once."""

    def __init__(self, roots):
        """Search the given roots in order (None: no archive)."""
        self.roots = None if roots is None else [Path(r) for r in roots]
        self._listings = {}

    def folder(self, name):
        """Return the product folder in the first root that holds it, or None."""
        if self.roots is None:
            return None
        match = _fields(name)
        day = datetime.strptime(match["date"], "%Y%m%d")
        relative = Path(f"rcm-{match['mission'][-1]}", match["beam"].lower(), day.strftime("%Y/%j"))
        for root in self.roots:
            directory = root / relative
            if directory not in self._listings:
                self._listings[directory] = (
                    {p.name for p in directory.iterdir()} if directory.is_dir() else set()
                )
            if name in self._listings[directory]:
                return directory / name
        return None


def _product(row, name, start, end, archive):
    """Build the product record of one catalogue row (one scene), and its archive folder."""
    corners, pieces = footprint(row["geometry"])
    folder = archive.folder(name)
    direction = str(row.get("orbitDirection") or "").lower()
    direction = direction if direction in ("ascending", "descending") else None
    product_id = "local_" + hashlib.sha256(name.encode()).hexdigest()
    content = {"Start": start, "End": end}
    geometry = _geometry(pieces)
    scene = {
        # Independent of the archive, so a run with or without it gives the same Item ids.
        "Id": "local_" + hashlib.sha256((product_id + "/scene").encode()).hexdigest(),
        # An RCM product holds one image per polarization: the link is the product folder.
        "Name": None,
        "index": 1,
        "ContentDate": content,
        "GeoFootprint": geometry,
        "Centre": centre(pieces),
        "href": name if folder is None else folder.as_uri(),
        "available": archive.roots is None or folder is not None,
    }
    return {
        "Id": product_id,
        "Name": name,
        "ContentDate": content,
        "GeoFootprint": geometry,
        # The corners in continuous longitudes and the catalogue pass direction: with the beam,
        # all s1-geometry needs for the angles and the edge distances.
        "SceneRing": corners,
        "OrbitDirection": direction,
        "OrbitDirectionSource": "catalogue" if direction else None,
        "Imagettes": [scene],
        "SkippedImagettes": [],
    }, folder


def discover_rcm(
    start: str,
    end: str,
    missions: tuple[str, ...],
    parquet_root: Path,
    archive_roots: tuple[Path, ...] | None = None,
    product_type: str = "GRD",
    beams: tuple[str, ...] | None = None,
) -> tuple[list[dict], dict]:
    """Read the EODMS daily files of the covered days and return the RCM scenes to match.

    Keeps the products of the given missions (RCM1, RCM2, RCM3) and product type, whose beam
    matches one of the beams patterns (fnmatch; None keeps every beam), and whose acquisition
    overlaps [start, end), which must already include the time tolerance. Products that cannot
    be read, repeats of one acquisition segment, and products absent from the archive (when
    archive_roots is given) are named in the returned provenance.
    """
    first, last = _utc(start), _utc(end)
    if first >= last:
        raise ValueError("start must precede end")
    archive = _Archive(archive_roots)
    provenance = {
        "source": SOURCE,
        "parquet_inputs": [],
        "scanned_files": [],
        "missing_files": [],
        "coverage": {"start": start, "end": end},
        "missions": sorted(set(missions)),
        "product_type": product_type,
        "sar_parquet_root": str(parquet_root),
        "sar_archive_root": None if archive_roots is None else [str(r) for r in archive_roots],
        "sar_beams": None if beams is None else list(beams),
        "coverage_scope": "products listed in the selected daily parquet files",
        "safes_skipped": [],
        "duplicates_dropped": [],
        "imagettes_unavailable": [],
    }
    # Products of one acquisition segment, with the key that chooses the one kept.
    segments, seen, count = {}, set(), 0
    day = first.date() - timedelta(days=1)
    while day <= last.date():
        path = parquet_root / f"rcm_{day.isoformat()}.parquet"
        provenance["scanned_files"].append(str(path))
        if not path.is_file():
            provenance["missing_files"].append(str(path))
            day += timedelta(days=1)
            continue
        provenance["parquet_inputs"].append(file_identity(path))
        for row in _read_day(path):
            name = row["title"]
            # Titles end with the product type and start with the satellite; anything else
            # (another type, another satellite, a placeholder title) is not this run's.
            if (
                not isinstance(name, str)
                or name[:4] not in missions
                or not name.endswith("_" + product_type)
                or name in seen
            ):
                continue
            seen.add(name)
            try:
                fields = decode_rcm_name(name)
            except ValueError as exc:
                provenance["safes_skipped"].append({"safe": name, "reason": str(exc)})
                continue
            if beams is not None and not any(fnmatch.fnmatchcase(fields["mode"], b) for b in beams):
                continue
            count += 1
            try:
                begin, finish = (_iso(row[c]) for c in _TIME_COLUMNS)
                if finish < begin:
                    raise ValueError(f"acquisition ends before it starts: {begin} > {finish}")
                if not (_utc(begin) < last and _utc(finish) > first):
                    continue
                product, folder = _product(row, name, begin, finish, archive)
            except (ValueError, KeyError, TypeError, GEOSException) as exc:
                provenance["safes_skipped"].append({"safe": name, "reason": str(exc)})
                continue
            match = _fields(name)
            segment = (
                fields["mission"], fields["mode"], begin, finish, fields["polarizations"],
                fields["producttype"],
            )
            choice = (folder is None, int(match["pk"]), int(match["part"]), name)
            segments.setdefault(segment, []).append((choice, product))
        day += timedelta(days=1)
    if not provenance["parquet_inputs"]:
        raise ValueError(f"No EODMS daily parquet files found under: {parquet_root}")
    products = []
    for members in segments.values():
        members.sort(key=lambda member: member[0])
        kept = members[0][1]
        products.append(kept)
        provenance["duplicates_dropped"].extend(
            {"product": product["Name"], "kept": kept["Name"]} for _, product in members[1:]
        )
        if not kept["Imagettes"][0]["available"]:
            provenance["imagettes_unavailable"].append(
                {"safe": kept["Name"], "index": 1, "name": None,
                 "reason": "product not in the archive"}
            )
    provenance["safes_found"] = count
    provenance["products_selected"] = len(products)
    # Repeats are the catalogue's normal state (about a fifth of the rows); the rest is not.
    for key, text, log in [
        ("safes_skipped", "RCM products skipped (unreadable title, times or footprint)",
         logger.warning),
        ("duplicates_dropped", "RCM products dropped as repeats of one acquisition segment",
         logger.info),
        ("imagettes_unavailable", "RCM products not in the archive", logger.warning),
        ("missing_files", "EODMS daily parquet files missing", logger.warning),
    ]:
        if provenance[key]:
            log("%d %s; listed in the manifest discovery.%s", len(provenance[key]), text, key)
    return sorted(products, key=lambda p: (p["ContentDate"]["Start"], p["Name"])), provenance
