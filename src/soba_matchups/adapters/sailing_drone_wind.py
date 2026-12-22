"""In situ wind from sailing drones (Saildrone, Oshen C-Star): the drone-year files of
``get_sailing_drone``.

``reference_root`` is the folder that holds one sub-folder per source, and the recipe's
``platform`` names the source: ``platform = "pmel_erddap"`` reads

    <reference_root>/pmel_erddap/pmel_erddap_concat/<drone>_<YYYY>.nc

one NetCDF file per drone and calendar year (``sd1036_2024.nc``, ``oshenPC1_2025.nc``): a CF
trajectory file in contiguous ragged-array form, every record of the drone in that year as the
source (NOAA PMEL's ERDDAP) published it. The ``pmel_erddap`` mirror beside it is not read.

Each file is one reference "granule"; its records in the requested days (stop_date exclusive)
are the points. A file is read only when its year and its ``time_coverage_start`` /
``time_coverage_end`` can hold a requested day.

The files keep every source under its own variable names, so there is **no single wind
variable**. Six naming conventions exist, by maker and period (``CONVENTIONS``); the wind of a
record is taken from the first of them, in that order, that holds both a speed and a direction
there, and the point says which one (``wind_variable``). Values are written as the files give
them: the speed at the anemometer's height (not 10 m), the direction the wind blows from, the
flags the files carry, and no record dropped for its quality. The one conversion is a unit: the
2026 Oshen speeds are in knots, and are written in m s-1.

Nothing is converted to 10 m. What a conversion needs is written beside the wind, under ``ref_``:
the anemometer height, and the air temperature, relative humidity, air pressure and sea
temperature of the record, each with the height of its sensor (negative below the surface).
These too have several names by maker and period (``SUPPORTING``), taken per record in order.
"""

from datetime import timedelta, timezone
from functools import lru_cache
import logging
from pathlib import Path
import re
from typing import NamedTuple

import numpy as np
import xarray as xr

from soba_matchups.adapters import SkippableReference, buoy_wind

logger = logging.getLogger(__name__)

POLICY = "sailing_drone_wind_local_ocn_imagette_v1"
TYPE = "in_situ"
RETENTION = (
    "all records with a position, a time, and a wind speed and direction in one of the six "
    "naming conventions of the files; QC flags are retained, nothing is filtered or corrected "
    "for height"
)
# Point fields written to the Items, in output order. A field a file has no equivalent for is
# null (the design document gives the mapping).
FIELDS = [
    "wind_speed",
    "wind_direction_from",
    "ref_anemometer_height",
    "ref_anemometer_height_source",
    "wind_variable",
    "source_dataset",
    "wind_qc",
    "wind_dm",
    # What a conversion of the wind to 10 m needs, each with the height of its sensor.
    "ref_air_temperature",
    "ref_air_temperature_height",
    "ref_relative_humidity",
    "ref_relative_humidity_height",
    "ref_air_pressure",
    "ref_air_pressure_height",
    "ref_sea_water_temperature",
    "ref_sea_water_temperature_height",
]
INTEGER_FIELDS = {"wind_qc", "wind_dm"}
_SENSOR_HEIGHT = (
    "m above the surface (negative below it), the height the file states for the variable "
    "the value came from; null without a value, or where that file states no height"
)
UNITS = {
    "wind_speed": "m s-1, at the anemometer height (not 10 m); knots converted to m s-1",
    "wind_direction_from": "degree, where the wind blows from, clockwise from true north",
    "ref_anemometer_height": "m above the surface: per record where the file has it, else the "
    "installed height the file states for the wind variable, else for another variable of the "
    "same anemometer; null where the file states none",
    "ref_anemometer_height_source": "where the height comes from: the per-record variable "
    "(WIND_MEASUREMENT_HEIGHT_MEAN), or '<variable>.<attribute>' of the stated installed height "
    "(UWND_MEAN.installed_height); null without a height",
    "ref_air_temperature": "degree_C, as given; null where the record has none",
    "ref_air_temperature_height": _SENSOR_HEIGHT,
    "ref_relative_humidity": "percent (0-100), as given; null where the record has none",
    "ref_relative_humidity_height": _SENSOR_HEIGHT,
    "ref_air_pressure": "hPa at the sensor, as given (not reduced to sea level); null where the "
    "record has none",
    "ref_air_pressure_height": _SENSOR_HEIGHT,
    "ref_sea_water_temperature": "degree_C, bulk sea water temperature from the shallowest "
    "sensor holding one, as given; null where the record has none",
    "ref_sea_water_temperature_height": _SENSOR_HEIGHT,
    "wind_variable": "the pair of file variables the speed and direction come from, "
    "'<speed or u>/<direction or v>'",
    "source_dataset": "the source ERDDAP dataset of the record",
    "wind_qc": "WND_QC as given, OceanSITES: 0 missing, 1 highest quality, 2 default, "
    "3 adjusted, 4 lower quality, 5 sensor failed; null where the file has none",
    "wind_dm": "WND_DM as given: 1 real-time, 5 delayed-mode; null where the file has none",
}
LIMITATIONS = [
    "Drone speeds are at the anemometer height, not 10 m, and the height differs: Saildrone"
    " 3.2 to 5.2 m, Oshen C-Star 0.65 m (about 17 to 18% lower in the same wind); directions"
    " are 'from'.",
    "Six naming conventions are read in a fixed order and the first one holding a speed and a"
    " direction at a record is used; wind_variable names it. Records without such a pair are"
    " not read.",
    "Oshen 2026 speeds (the motion_corrected variables) are published in knots and converted"
    " to m s-1; nothing else is converted.",
    "Oshen 2025 records are means of the 60 s before their time; Saildrone records are 1 min"
    " apart, Oshen 2 min.",
    "QC flags (WND_QC, WND_DM) exist only in the drone-year files of the 2017-2020 missions;"
    " the other records come without a flag: they are the operator's processed product, not a"
    " QC'd reference.",
    "A file can hold two source datasets of one period; records that share a time are all"
    " kept (about 0.2% of records), source_dataset tells them apart.",
    "Nothing is converted to 10 m: the ref_ fields give the anemometer height and the air"
    " temperature, humidity, pressure and sea temperature of the record, with their sensor"
    " heights, for a conversion downstream. They are as given and may be null.",
    "The sea temperature is a bulk temperature from 0.5 to 1.7 m deep (the shallowest sensor of"
    " the record); the uncompensated infrared skin temperatures of the files are not read.",
    "Beyond the wind and those ref_ fields, the waves, radiation and the other variables of the"
    " files are not read.",
    "A drone at sea has its file rebuilt as its dataset grows: the file hash in the manifest"
    " identifies the version read.",
]
# The sub-folder of a source is <source>/<source>_concat; its files are <drone>_<year>.nc.
CONCAT_SUFFIX = "_concat"
_DRONE_YEAR = re.compile(r"(?P<drone>.+)_(?P<year>\d{4})\.nc")
_TIME_UNITS = "seconds since 1970-01-01T00:00:00Z"
KNOT = 1852 / 3600  # m s-1
_SPEED_UNITS = {"m s-1": 1.0, "m/s": 1.0, "m_per_sec": 1.0, "knot": KNOT, "knots": KNOT}
_DIRECTION_UNITS = {"deg", "degree", "degrees"}
# A record's height is in a per-record variable where the file has one, else in the height the
# file states on the wind variable (installed_height: Saildrone; sensor_height: Oshen).
_HEIGHT_VARIABLES = ("WIND_MEASUREMENT_HEIGHT_MEAN", "wind_measurement_height_filtered")
_HEIGHT_ATTRIBUTES = ("installed_height", "sensor_height")
_PRODUCER = re.compile(r"get_sailing_drone\s+[^\s:]+")


class Convention(NamedTuple):
    """One naming convention of the wind in the drone-year files."""

    first: str  # the speed, or the eastward component
    second: str  # the direction the wind blows from, or the northward component
    components: bool  # True: (u, v); False: (speed, direction)
    unit: float  # the factor to m s-1 when a file states no units for the speed

    @property
    def label(self):
        """The pair of variable names, as written in the wind_variable field."""
        return f"{self.first}/{self.second}"


# In the producer's order of preference: Saildrone components, then speed and direction by
# period, then Oshen. They agree where they overlap, so the order only decides which is named.
CONVENTIONS = (
    Convention("UWND_MEAN", "VWND_MEAN", True, 1.0),
    Convention("WIND_SPEED_MEAN", "WIND_FROM_MEAN", False, 1.0),
    Convention("wind_speed", "wind_dir", False, 1.0),
    Convention("wind_speed_world_filtered", "wind_direction_world_filtered", False, 1.0),
    Convention("wind_speed_mean", "wind_from_direction_mean", False, 1.0),
    Convention(
        "wind_speed_mean_motion_corrected",
        "wind_from_direction_mean_motion_corrected",
        False,
        KNOT,
    ),
)


# The variables of the anemometer, whichever convention a file uses: where the wind variable
# used states no height (wind_speed is computed from u and v, and carries none), the height its
# file states for the same anemometer's other variables is used, in this order.
_ANEMOMETER_VARIABLES = (
    *(name for c in CONVENTIONS for name in (c.first, c.second)),
    "WWND_MEAN",
    "GUST_WND_MEAN",
    "wind_gust_filtered",
    "wind_speed_of_gust",
)


class Measurement(NamedTuple):
    """One file variable that can give a supporting quantity, and the units it may state."""

    variable: str
    units: frozenset  # accepted spellings; a variable stating no units is accepted too


_CELSIUS = frozenset({"degree_C", "degC", "degrees_c", "deg_C", "Celsius"})
_PERCENT = frozenset({"percent", "%"})
_HPA = frozenset({"hPa", "mbar", "millibar"})
# Per quantity, the variables that can give it, in order; the first one holding a value at a
# record is used, with the height its file states. Saildrone 2017-2025, Saildrone 2026, Oshen.
SUPPORTING = {
    "ref_air_temperature": (
        Measurement("TEMP_AIR_MEAN", _CELSIUS),
        Measurement("air_temperature_filtered", _CELSIUS),
        Measurement("air_temperature_mean", _CELSIUS),
    ),
    "ref_relative_humidity": (
        Measurement("RH_MEAN", _PERCENT),
        Measurement("relative_humidity_filtered", _PERCENT),
        # Oshen states "1" but writes 0-100 (median 82 over its files).
        Measurement("relative_humidity_mean", _PERCENT | {"1"}),
    ),
    "ref_air_pressure": (
        Measurement("BARO_PRES_MEAN", _HPA),
        Measurement("baro_pressure_filtered", _HPA),
        Measurement("air_pressure_mean", _HPA),
    ),
    # The shallowest sensors first: 0.5 m, then 0.53 to 0.6 m, then the SBE37 (0.5 or 1.7 m).
    "ref_sea_water_temperature": (
        Measurement("TEMP_DEPTH_HALFMETER_MEAN", _CELSIUS),
        Measurement("rbr_coda_t_temperature_filtered", _CELSIUS),
        Measurement("TEMP_CTD_RBR_MEAN", _CELSIUS),
        Measurement("TEMP_CTD_MEAN", _CELSIUS),
        Measurement("TEMP_SBE37_MEAN", _CELSIUS),
        Measurement("sbe37_temperature_filtered", _CELSIUS),
        Measurement("sea_surface_temperature_mean", _CELSIUS),
        Measurement("sst_mean", _CELSIUS),
    ),
}


def _utc(value):
    """Parse an ISO time ("...Z" or naive, UTC) as numpy datetime64[ns]."""
    return np.datetime64(str(value).removesuffix("Z"), "ns")


def _window(recipe):
    """The requested days as [start, stop) datetime64[ns] bounds."""
    return _utc(recipe.start_date.isoformat()), _utc(recipe.stop_date.isoformat())


def _years(recipe):
    """The calendar years of the requested days (stop_date exclusive)."""
    last = recipe.stop_date - timedelta(days=1)
    return list(range(recipe.start_date.year, last.year + 1))


def _folder(recipe):
    """The folder of the recipe's source: <reference_root>/<platform>/<platform>_concat."""
    return recipe.reference_root / recipe.platform / f"{recipe.platform}{CONCAT_SUFFIX}"


def _has_wind(names):
    """True when the variable names hold at least one complete convention."""
    return any(c.first in names and c.second in names for c in CONVENTIONS)


@lru_cache(maxsize=4)
def _plan(recipe):
    """Choose the files a recipe reads, and record what was left out and why.

    Returns (files, selection): files maps each path to what its reader needs to know, sorted
    by name; selection is the provenance written to the manifest. Only headers are opened: the
    time coverage and the variable names.
    """
    folder = _folder(recipe)
    if not folder.is_dir():
        raise ValueError(f"Sailing drone folder does not exist: {folder}")
    start, stop = _window(recipe)
    years = _years(recipe)
    candidates = []
    for path in sorted(folder.glob("*.nc")):
        match = _DRONE_YEAR.fullmatch(path.name)
        if match and int(match["year"]) in years:
            candidates.append((path, match["drone"]))
    files, outside, no_wind = {}, 0, []
    for path, drone in candidates:
        with xr.open_dataset(path, engine="netcdf4", decode_times=False) as ds:
            names = set(ds.variables)
            first = ds.attrs.get("time_coverage_start")
            last = ds.attrs.get("time_coverage_end")
        # A file whose coverage is not stated is read: only its records can rule it out.
        if first and last and not (_utc(first) < stop and _utc(last) >= start):
            outside += 1
        elif not _has_wind(names):
            no_wind.append(path.name)
        else:
            files[path] = {"drone": drone}
    selection = {
        "source": recipe.platform,
        "folder": str(folder),
        "years": years,
        "files_of_the_years": len(candidates),
        "files": len(files),
        "drones": sorted({info["drone"] for info in files.values()}),
        "files_left_out_outside_the_days": outside,
        "files_left_out_without_wind_variable": no_wind,
    }
    return files, selection


def find_files(recipe):
    """List the drone-year files with a wind variable whose coverage meets the requested days."""
    files, _ = _plan(recipe)
    if not files:
        folder = _folder(recipe)
        raise ValueError(f"No sailing drone wind file in the requested days under {folder}")
    return list(files)


def selection(recipe):
    """Return what was read and what was left out, for the manifest."""
    return _plan(recipe)[1]


def reader(recipe):
    """Return the function the pipeline calls on each path, bound to the recipe's days."""
    start, stop = _window(recipe)

    def read(path, *, expected_source=None, expected_resolution=None):
        """Read one file of the plan; the file is checked against the recipe's source."""
        return read_file(path, recipe.platform, start, stop)

    return read


# ----------------------------------------------------------------------------- reading


def _array(ds, name):
    """A numeric variable of the file as float64, with its fill values as NaN."""
    variable = ds[name]
    if variable.dims != ("obs",):
        raise ValueError(f"{name} is not a per-record variable: {variable.dims}")
    return variable.values.astype("float64")


def _factor(ds, name, default):
    """The factor from the units of a speed variable to m s-1."""
    unit = ds[name].attrs.get("units")
    if unit is None:
        return default
    if unit.strip() not in _SPEED_UNITS:
        raise ValueError(f"Unsupported units {unit!r} of {name}")
    return _SPEED_UNITS[unit.strip()]


def _check_direction(ds, name):
    """Refuse a direction variable whose units are not degrees."""
    unit = ds[name].attrs.get("units")
    if unit is not None and unit.strip() not in _DIRECTION_UNITS:
        raise ValueError(f"Unsupported units {unit!r} of {name}")


def _stated(ds, name):
    """The height the file states on a variable, m, and '<variable>.<attribute>'; (NaN, None)
    when it states none."""
    for attribute in _HEIGHT_ATTRIBUTES:
        value = ds[name].attrs.get(attribute)
        try:
            return float(value), f"{name}.{attribute}"
        except (TypeError, ValueError):
            continue
    return np.nan, None


def _stated_height(ds, name):
    """The height the file states on a variable, m, or NaN."""
    return _stated(ds, name)[0]


def _anemometer_height(ds, convention):
    """The installed height of the anemometer a convention reads, and where it is stated: on the
    convention's own variables first, else on the file's other variables of the anemometer."""
    for name in (convention.first, convention.second, *_ANEMOMETER_VARIABLES):
        if name in ds.variables:
            height, source = _stated(ds, name)
            if source is not None:
                return height, source
    return np.nan, None


def _wind(ds, rows):
    """Speed (m s-1), from-direction, anemometer height and where it comes from, and the
    convention index at the rows, by convention order.

    The convention index is -1 where no convention holds both a speed and a direction.
    """
    n = len(rows)
    speed, direction, height = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
    source = np.full(n, None, dtype=object)
    used = np.full(n, -1)
    for k, convention in enumerate(CONVENTIONS):
        if convention.first not in ds.variables or convention.second not in ds.variables:
            continue
        todo = used < 0
        if not todo.any():
            break
        first = _array(ds, convention.first)[rows] * _factor(
            ds, convention.first, convention.unit
        )
        if convention.components:
            second = _array(ds, convention.second)[rows] * _factor(
                ds, convention.second, convention.unit
            )
            s = np.hypot(first, second)
            # The direction the wind blows from, clockwise from north: atan2(-u, -v).
            d = np.degrees(np.arctan2(-first, -second)) % 360.0
            d[d >= 360.0] -= 360.0
        else:
            _check_direction(ds, convention.second)
            s, d = first, _array(ds, convention.second)[rows]
        take = todo & np.isfinite(s) & np.isfinite(d)
        speed[take], direction[take], used[take] = s[take], d[take], k
        height[take], source[take] = _anemometer_height(ds, convention)
    # A per-record height, where the file has one, replaces the stated one.
    for name in _HEIGHT_VARIABLES:
        if name in ds.variables:
            measured = _array(ds, name)[rows]
            known = np.isfinite(measured)
            height[known], source[known] = measured[known], name
            break
    return speed, direction, height, source, used


def _supporting(ds, rows, candidates):
    """A supporting quantity at the rows, from the first candidate holding a value at each one,
    and the height that candidate's file states (NaN where none holds one)."""
    value, height = np.full(len(rows), np.nan), np.full(len(rows), np.nan)
    for candidate in candidates:
        if candidate.variable not in ds.variables:
            continue
        unit = ds[candidate.variable].attrs.get("units")
        if unit is not None and unit.strip() not in candidate.units:
            raise ValueError(f"Unsupported units {unit!r} of {candidate.variable}")
        found = _array(ds, candidate.variable)[rows]
        take = np.isnan(value) & np.isfinite(found)
        value[take] = found[take]
        height[take] = _stated_height(ds, candidate.variable)
    return value, height


def _optional(ds, name, rows):
    """A per-record numeric variable at the rows, or NaN where the file has none."""
    return _array(ds, name)[rows] if name in ds.variables else np.full(len(rows), np.nan)


def _datasets(ds, n):
    """The source dataset of each record, from the trajectories and their row sizes."""
    # xarray joins the characters of each trajectory into one string (bytes unless encoded).
    names = [(x.decode() if isinstance(x, bytes) else str(x)).strip() for x in ds["dataset"].values]
    sizes = ds["rowSize"].values.astype("int64")
    if sizes.sum() != n or len(sizes) != len(names):
        raise ValueError("rowSize does not add up to the records of the file")
    return np.repeat(np.array(names, dtype=object), sizes)


def _check(ds, path, source):
    """Refuse a file that is not a drone-year file of the recipe's source."""
    if ds.attrs.get("featureType") != "trajectory" or "obs" not in ds.sizes:
        raise ValueError(f"Not a CF trajectory file: {path}")
    if ds.attrs.get("source") != source:
        raise ValueError(f"Not a {source} file (source {ds.attrs.get('source')!r}): {path}")
    required = ("time", "latitude", "longitude", "rowSize", "dataset")
    absent = [v for v in required if v not in ds.variables]
    if absent:
        raise ValueError(f"Missing variables {absent} in {path}")
    if ds["time"].attrs.get("units") != _TIME_UNITS:
        raise ValueError(f"Unsupported time units in {path}")


def _version(ds):
    """The producer and version that wrote the file, from its history."""
    found = _PRODUCER.findall(str(ds.attrs.get("history", "")))
    return found[-1] if found else "get_sailing_drone, version not stated"


def read_file(path, source, start, stop):
    """Read one drone-year file and keep its wind records in [start, stop) (datetime64[ns]).

    source is the recipe's platform, which the file's own source attribute must name.
    """
    path = Path(path)
    with xr.open_dataset(path, engine="netcdf4", decode_times=False) as ds:
        _check(ds, path, source)
        seconds = _array(ds, "time")
        time = np.full(len(seconds), np.datetime64("NaT", "ns"))
        known = np.isfinite(seconds)
        time[known] = np.round(seconds[known] * 1e9).astype("int64").astype("datetime64[ns]")
        lon, lat = _array(ds, "longitude"), _array(ds, "latitude")
        rows = np.flatnonzero(
            ~np.isnat(time)
            & (time >= start)
            & (time < stop)
            & np.isfinite(lon)
            & np.isfinite(lat)
            & (lon >= -180)
            & (lon <= 360)
            & (np.abs(lat) <= 90)
        )
        if not len(rows):
            raise SkippableReference(f"No sailing drone record in the requested days: {path}")
        speed, direction, height, source, used = _wind(ds, rows)
        found = used >= 0
        if not found.any():
            raise SkippableReference(f"No wind record in the requested days: {path}")
        rows, used = rows[found], used[found]
        raw = {
            "wind_speed": speed[found],
            "wind_direction_from": direction[found],
            "ref_anemometer_height": height[found],
            "ref_anemometer_height_source": source[found],
            "wind_variable": np.array([c.label for c in CONVENTIONS], dtype=object)[used],
            "source_dataset": _datasets(ds, len(seconds))[rows],
            "wind_qc": _optional(ds, "WND_QC", rows),
            "wind_dm": _optional(ds, "WND_DM", rows),
        }
        for field, candidates in SUPPORTING.items():
            raw[field], raw[f"{field}_height"] = _supporting(ds, rows, candidates)
        platform = str(ds.attrs.get("platform", "") or path.name.rsplit("_", 1)[0])
        platform_type = str(ds.attrs.get("platform_type", "") or "sailing drone")
        maker = str(ds.attrs.get("makers", "") or "").strip()
        version = _version(ds)
    order = np.argsort(time[rows], kind="stable")
    flat = rows[order]
    values = {key: raw[key][order] for key in FIELDS}
    times = time[flat]
    first, last = (
        t.astype("datetime64[us]").item().replace(tzinfo=timezone.utc) for t in times[[0, -1]]
    )

    def fields_at(indices):
        """Return the point fields of the records at these positions."""
        return {key: values[key][indices] for key in FIELDS}

    return {
        "lon": lon[flat],
        "lat": lat[flat],
        "time": times,
        # The record's position in the file's obs dimension, which record_id is made of.
        "flat": flat,
        "columns": 1,
        "fields_at": fields_at,
        "granule_start_day": first.date(),
        "header_start": first,
        "header_end": last,
        "coverage_start": first,
        "coverage_end": last,
        "path": path,
        # The maker is the source an Item names (sarmatchup:other_instrument).
        "source": maker or "sailing drone",
        "version": version,
        "resolution": "point",
        "group_fields": {
            "reference_platform": platform,
            "reference_platform_type": platform_type,
        },
    }


# ----------------------------------------------------------------------------- matching

# The same cheap first pass as the buoys: records in the SAFE's time window by bisection on the
# sorted times, the footprint's bounding box, then the exact test every reference shares.
match_safe = buoy_wind.match_safe
