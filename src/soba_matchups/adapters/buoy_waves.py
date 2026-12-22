"""In situ waves from buoys: the CERSAT/SIAM daily files of the CMEMS in situ wave collection.

``reference_root`` is the folder ``wind_wave`` of the CERSAT provider tree:

* ``rep/<year>/<day of year>/cmems_wave_<stamp>.parquet``: the reprocessed data;
* ``nrt/<year>/<day of year>/cmems_wave_<stamp>.parquet``: the near real time data.

Each daily file holds the records of every platform of that day, so one file is one reference
"granule" and the platform is a field of each record (``platform_id``).

Nothing is filtered. Every record with a position and a time is kept, with the significant wave
height ``swh`` as the files give it (also when it is empty or a fill value) and its flags.
Where both trees hold the same record, the reprocessed one is used: a near real time record is
left out only when the reprocessed files of the same days have the same platform, time and
sensor level. Filtering is left to the curation of the co-aligned data.
"""

from datetime import timedelta, timezone
import logging
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from shapely.geometry import shape

from soba_matchups.adapters import SkippableReference, scat

logger = logging.getLogger(__name__)

POLICY = "buoy_waves_local_ocn_imagette_v1"
TYPE = "in_situ"
RETENTION = (
    "all records with a position and a time, whatever the wave height or its flags; a near real "
    "time record is left out only when a reprocessed record has the same platform, time and level"
)
TREES = ("rep", "nrt")
# A reprocessed and a near real time day file can share a name: the pipeline accepts that here.
REPEATED_NAMES = True
# Point fields written to the Items, in output order.
FIELDS = [
    "platform_id",
    "swh",
    "swh_rejection_flag",
    "vhm0",
    "vhm0_qc",
    "position_qc",
    "time_qc",
    "sensor_level",
    "data_mode",
]
INTEGER_FIELDS = {"swh_rejection_flag", "vhm0_qc", "position_qc", "time_qc", "sensor_level"}
UNITS = {
    "swh": "m, significant wave height as the CERSAT/SIAM files give it (VHM0 where it exists)",
    "swh_rejection_flag": "bit-coded flag of the CERSAT/SIAM files, as given",
    "vhm0": "m, spectral significant wave height (VHM0), null when absent",
    "vhm0_qc": "CMEMS in situ quality flag of vhm0, as given",
    "position_qc": "CMEMS in situ quality flag of the position, as given",
    "time_qc": "CMEMS in situ quality flag of the time, as given",
    "sensor_level": "level index of the record in the file (the file's z)",
    "data_mode": "rep (reprocessed) or nrt (near real time)",
}
LIMITATIONS = [
    "Buoy wave records are written as the files give them: no value is dropped or corrected,"
    " including empty heights, fill values such as 99999 and negative heights.",
    "A near real time record is left out only when a reprocessed record has the same platform,"
    " time and level.",
    "Records are read from the day files of the requested days and of the day on each side,"
    " within the time tolerance of the requested days.",
]

# The columns read from each file: the CERSAT/SIAM ones, present in both trees.
_REQUIRED = ["id", "time", "z", "lat", "lon", "swh"]
# A daily file lists a variable only when a buoy reported it that day: these may be missing and
# are then read as empty (NaN), like a buoy that gave no value.
_OPTIONAL = ["swh_rejection_flag", "VHM0", "VHM0_QC", "POSITION_QC", "TIME_QC"]
_COLUMNS = _REQUIRED + _OPTIONAL


def _utc(value):
    """Parse an ISO time ("...Z" or naive, UTC) as numpy datetime64[ns]."""
    return np.datetime64(str(value).removesuffix("Z"), "ns")


def _window(recipe):
    """The requested days as [start, stop) datetime64[ns] bounds."""
    return _utc(recipe.start_date.isoformat()), _utc(recipe.stop_date.isoformat())


def _days(recipe):
    """The days whose files are read: the requested days and one on each side."""
    first, last = recipe.start_date - timedelta(days=1), recipe.stop_date
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def _day_folder(recipe, tree, day):
    """The folder of one tree for one day (it may not exist)."""
    return recipe.reference_root / tree / f"{day.year:04d}" / f"{day.timetuple().tm_yday:03d}"


def _plan(recipe):
    """Return the files to read and the selection summary for the manifest."""
    files, per_tree = {}, {tree: 0 for tree in TREES}
    for day in _days(recipe):
        for tree in TREES:
            folder = _day_folder(recipe, tree, day)
            if not folder.is_dir():
                continue
            for link in sorted(folder.glob("cmems_wave_*.parquet")):
                # rep/2025 is a link to nrt/2025 on Datarmor: a file is read once, as what it is.
                path = link.resolve()
                if path in files:
                    continue
                real = path.parent.parent.parent.name
                real = real if real in TREES else tree
                files[path] = {"tree": real, "day": day}
                per_tree[real] += 1
    return files, {
        "files": per_tree,
        "rule": "a near real time record is left out only when a reprocessed one has the same "
        "platform, time and level",
        "days_read": [d.isoformat() for d in _days(recipe)],
    }


def find_files(recipe):
    """List every daily file the recipe reads, reprocessed and near real time."""
    files, _ = _plan(recipe)
    if not files:
        raise ValueError(f"No buoy wave file in the requested days under {recipe.reference_root}")
    return list(files)


def selection(recipe):
    """Return what was read, for the manifest."""
    return _plan(recipe)[1]


def reader(recipe):
    """Return the function the pipeline calls on each path, bound to the recipe."""
    files, _ = _plan(recipe)
    start, stop = _window(recipe)
    delta = np.timedelta64(round(recipe.time_tolerance_minutes * 60 * 1e9), "ns")
    keys = {}

    def reprocessed_keys(day):
        """The (platform, time, level) keys of the reprocessed files of the same day."""
        if day not in keys:
            found = set()
            for path, info in files.items():
                if info["tree"] == "rep" and info["day"] == day:
                    table = pq.read_table(path, columns=["id", "time", "z"])
                    t = table["time"].to_numpy().astype("datetime64[ns]").astype("int64")
                    found.update(zip(table["id"].to_pylist(), t.tolist(), table["z"].to_pylist()))
            keys[day] = found
        return keys[day]

    def read(path, *, expected_source=None, expected_resolution=None):
        """Read one daily file; the product checks do not apply to these files."""
        info = files[path]
        left_out = reprocessed_keys(info["day"]) if info["tree"] == "nrt" else set()
        ref = read_file(path, info, start - delta, stop + delta, left_out)
        # The files of the day on each side are read for the time tolerance, so a file can begin
        # outside the requested days. The pipeline wants a start day inside them: give the nearest.
        last_day = recipe.stop_date - timedelta(days=1)
        ref["granule_start_day"] = min(max(ref["granule_start_day"], recipe.start_date), last_day)
        return ref

    return read


def _floats(table, name):
    """A column as float64, with nulls as NaN; a column the file does not have is all NaN."""
    if name not in table.column_names:
        return np.full(table.num_rows, np.nan)
    return table[name].to_numpy(zero_copy_only=False).astype("float64")


def _read_columns(path):
    """Read the columns of a daily file, tolerating a missing optional column (and saying so)."""
    names = set(pq.read_schema(path).names)
    if "swh" not in names:
        raise SkippableReference(f"No wave height column in {path}")
    absent = [name for name in _REQUIRED if name not in names]
    if absent:
        raise ValueError(f"{path}: no {', '.join(absent)} column")
    absent = [name for name in _OPTIONAL if name not in names]
    if absent:
        logger.warning("%s: no %s column, read as empty", path, ", ".join(absent))
    return pq.read_table(path, columns=[name for name in _COLUMNS if name in names])


def read_file(path, info, start, stop, left_out=()):
    """Read one daily file and keep its records in [start, stop) (datetime64[ns], UTC).

    left_out holds the (platform, time in ns, level) keys of the reprocessed records: a near real
    time record with one of those keys is not read.
    """
    path = Path(path)
    table = _read_columns(path)
    time = table["time"].to_numpy(zero_copy_only=False).astype("datetime64[ns]")
    lon, lat = _floats(table, "lon"), _floats(table, "lat")
    valid = (
        ~np.isnat(time)
        & (time >= start)
        & (time < stop)
        & np.isfinite(lon)
        & np.isfinite(lat)
        & (lon >= -180)
        & (lon <= 360)
        & (np.abs(lat) <= 90)
    )
    platform = np.array(table["id"].to_pylist(), dtype=object)
    level = table["z"].to_numpy(zero_copy_only=False)
    if left_out:
        stamps = time.astype("int64")
        same = np.fromiter(
            ((p, t, z) in left_out for p, t, z in zip(platform, stamps.tolist(), level.tolist())),
            dtype=bool,
            count=len(time),
        )
        valid &= ~same
    if not valid.any():
        raise SkippableReference(f"No buoy wave record in the requested days: {path}")
    flat = np.flatnonzero(valid)
    flat = flat[np.argsort(time[flat], kind="stable")]
    raw = {
        "platform_id": platform,
        "swh": _floats(table, "swh"),
        "swh_rejection_flag": _floats(table, "swh_rejection_flag"),
        "vhm0": _floats(table, "VHM0"),
        "vhm0_qc": _floats(table, "VHM0_QC"),
        "position_qc": _floats(table, "POSITION_QC"),
        "time_qc": _floats(table, "TIME_QC"),
        "sensor_level": level.astype("float64"),
        "data_mode": np.full(len(time), info["tree"], dtype=object),
    }
    values = {key: raw[key][flat] for key in FIELDS}
    times = time[flat]
    first, last = (
        t.astype("datetime64[us]").item().replace(tzinfo=timezone.utc) for t in times[[0, -1]]
    )

    def fields_at(indices):
        """Return the point fields of the records at these positions."""
        return {key: values[key][indices] for key in FIELDS}

    return {
        "lon": lon[flat].astype("float64"),
        "lat": lat[flat].astype("float64"),
        "time": times,
        "flat": flat,
        "columns": 1,
        "fields_at": fields_at,
        "granule_start_day": first.date(),
        "header_start": first,
        "header_end": last,
        "coverage_start": first,
        "coverage_end": last,
        "path": path,
        "source": "CMEMS in situ wave",
        "version": f"CERSAT/SIAM daily files, {info['tree']}",
        "resolution": "point",
    }


# ----------------------------------------------------------------------------- matching

_BOUNDS = {}


def _bounds(product):
    """The footprint bounds of a product, computed once per product."""
    key = product["Id"]
    if key not in _BOUNDS:
        _BOUNDS[key] = shape(product["GeoFootprint"]).bounds
    return _BOUNDS[key]


def match_safe(product, reference, tolerance_minutes):
    """Return the records inside the SAFE's footprint and time window: the cheap first pass.

    The records in the window are found by bisection on the sorted times, and the footprint's
    bounding box rejects most of them before the exact test, which is the same as for every other
    reference.
    """
    start = np.datetime64(product["ContentDate"]["Start"].removesuffix("Z"), "ns")
    end = np.datetime64(product["ContentDate"]["End"].removesuffix("Z"), "ns")
    delta = np.timedelta64(round(tolerance_minutes * 60 * 1e9), "ns")
    times = reference["time"]
    low = np.searchsorted(times, start - delta, side="right")
    high = np.searchsorted(times, end + delta, side="left")
    indices = np.arange(low, high)
    if not len(indices):
        return indices
    west, south, east, north = _bounds(product)
    lon = (reference["lon"][indices] + 180) % 360 - 180
    lat = reference["lat"][indices]
    indices = indices[(lon >= west) & (lon <= east) & (lat >= south) & (lat <= north)]
    if not len(indices):
        return indices
    subset = {key: reference[key][indices] for key in ("lon", "lat", "time")}
    return indices[scat.match_cells(product, subset, tolerance_minutes)]
