"""Strict standalone TOML recipes; paths are relative to the recipe file."""

from dataclasses import asdict, dataclass
from datetime import date, timedelta
import math
from pathlib import Path
import tomllib


# Supported reference products, keyed by (instrument, platform, resolution). Each value is
# (expected "source" attribute, expected pixel size, product label used in the Item file
# names). The KNMI L2B entries are checked against their files' attributes; the SWOT and CCI
# altimeter files have none that fit, so their source and sampling are the recipe's own (CCI:
# every mission found under the root, each file keeping its own mission as source). Any
# processing version is accepted; each file is checked against the expected variables, units and
# conventions.
REFERENCE_PRODUCTS = {
    ("ascat", "metop-a", "25km"): ("MetOp-A ASCAT", "25.0 km", "KNMI_ASCAT_METOPA_25KM"),
    ("ascat", "metop-a", "12.5km"): ("MetOp-A ASCAT", "12.5 km", "KNMI_ASCAT_METOPA_12P5KM"),
    ("ascat", "metop-b", "25km"): ("MetOp-B ASCAT", "25.0 km", "KNMI_ASCAT_METOPB_25KM"),
    ("ascat", "metop-b", "12.5km"): ("MetOp-B ASCAT", "12.5 km", "KNMI_ASCAT_METOPB_12P5KM"),
    ("ascat", "metop-b", "5.7km"): ("MetOp-B ASCAT", "5.7 km", "KNMI_ASCAT_METOPB_5P7KM"),
    ("ascat", "metop-c", "12.5km"): ("MetOp-C ASCAT", "12.5 km", "KNMI_ASCAT_METOPC_12P5KM"),
    ("hscat", "hy-2b", "25km"): ("HY-2B HSCAT", "25.0 km", "KNMI_HSCAT_HY2B_25KM"),
    ("hscat", "hy-2c", "25km"): ("HY-2C HSCAT", "25.0 km", "KNMI_HSCAT_HY2C_25KM"),
    ("hscat", "hy-2d", "25km"): ("HY-2D HSCAT", "25.0 km", "KNMI_HSCAT_HY2D_25KM"),
    ("karin", "swot", "2km"): ("SWOT KaRIn", "2 km", "PODAAC_SWOT_KARIN_L2_WINDWAVE"),
    ("alti", "cci", "l2p"): ("CCI altimeters", "1 Hz", "ESACCI_SEASTATE_L2P"),
    ("alti", "cmems", "l3"): ("CMEMS altimeters", "1 Hz", "CMEMS_WAV_L3_ALTI_VAVH"),
    ("alti", "c3s", "l2p"): ("C3S altimeters", "1 Hz", "C3S_WAVE_L2P_INTERIM"),
    # NDBC buoys (NCEI), TAO moorings, and the CMEMS in situ platforms in neither; each file
    # keeps its own source ("NDBC buoy", "TAO mooring", "CMEMS in situ").
    ("buoy", "ndbc-tao-cmems", "point"): ("Buoys", "point", "INSITU_NDBC_TAO_CMEMS_WIND"),
    # Wave buoys: the CERSAT/SIAM daily files of the CMEMS in situ wave collection.
    ("buoy_waves", "cmems-cersat", "point"): (
        "Wave buoys",
        "point",
        "INSITU_CMEMS_WAVE_CERSAT",
    ),
    # Sailing drones (Saildrone, Oshen), wind: the drone-year files of get_sailing_drone. The
    # platform is the source, read from <reference_root>/<platform>/<platform>_concat; each file
    # keeps its own maker as source ("Saildrone", "Oshen").
    ("sailing_drone_wind", "pmel_erddap", "point"): (
        "Sailing drones",
        "point",
        "INSITU_PMEL_SAILING_DRONE_WIND",
    ),
}
# SAR product types a run can read.
SAR_PRODUCT_TYPES = ("OCN", "SLC", "GRD")
# Recipe keys that only one instrument takes, and that it requires. The *_root ones are folders.
INSTRUMENT_KEYS = {"cmems_insitu_root": "buoy", "swot_release": "karin"}
# SWOT releases a run can read, one per run (recipe key swot_release). Release D2 reads the
# sub-folders PGD2 (ground reprocessing) and PID2 (forward processing) of reference_root, and the
# release ends the Item file names (PODAAC_SWOT_KARIN_L2_WINDWAVE_D2).
SWOT_RELEASES = ("D0", "D2")
# Sentinel-1 acquisition modes a run can match, one per run. WV is matched per imagette; IW, EW
# and SM (StripMap, beams S1 to S6) per scene (one OCN product), from the daily parquet files only.
SAR_MODES = ("WV", "IW", "EW", "SM")
# Placeholder of a per-day recipe's output_dir (see batch.py): replaced by the day, YYYY-MM-DD.
DAY_FIELD = "{day}"
# SAR platforms a run can read, one per run (recipe key sar_platform, default sentinel-1). RCM
# (the RADARSAT Constellation Mission) and RADARSAT-2 (rs2) are read from their EODMS daily
# parquet files, one scene per product or record, every beam unless sar_beams narrows them
# (rcm_parquet.py, rs2_parquet.py).
SAR_PLATFORMS = ("sentinel-1", "rcm", "rs2")
S1_MISSIONS = ("S1A", "S1B", "S1C", "S1D")
# RCM satellites as their product titles name them (RCM1_OK..._GRD), as S1A is for Sentinel-1.
RCM_MISSIONS = ("RCM1", "RCM2", "RCM3")
# RCM product types a run can read: there is no RCM L2 OCN product.
RCM_PRODUCT_TYPES = ("GRD", "SLC")
# RADARSAT-2 (sar_platform rs2) is read from the EODMS RADARSAT-2 daily parquet files, one scene
# per catalogue record (rs2_parquet.py). That catalogue lists RAW acquisitions only; the local
# archive, when given, holds L1 products (SGF, SCF) processed from some of them.
RS2_MISSIONS = ("RS2",)
RS2_PRODUCT_TYPES = ("RAW",)
# Recipe keys that only an EODMS recipe (RCM or RADARSAT-2) takes.
RCM_KEYS = {"sar_beams"}
# Recipe keys that an RCM or RADARSAT-2 recipe refuses: its mode is the beam of each product, and
# its archive has one layout.
NOT_RCM_KEYS = {"sar_mode", "sar_archive_layout"}


@dataclass(frozen=True)
class Recipe:
    """A validated recipe; every path is absolute and every value has been checked."""

    path: Path
    reference_root: Path
    start_date: date
    stop_date: date
    sar_missions: tuple[str, ...]
    time_tolerance_minutes: float
    output_dir: Path
    instrument: str
    platform: str
    resolution: str
    # RCM, RADARSAT-2: one or several archive roots, searched in order (the RCM archive spans
    # two).
    sar_archive_root: Path | tuple[Path, ...] | None = None
    sar_parquet_root: Path | None = None
    distance_to_coast_file: Path | None = None
    cmems_insitu_root: Path | None = None
    swot_release: str | None = None
    product_type: str = "OCN"
    # None for RCM and RADARSAT-2: each product's mode is its beam.
    sar_mode: str | None = "WV"
    sar_archive_layout: str | None = "mpc"
    sar_platform: str = "sentinel-1"
    # RCM and RADARSAT-2 only: fnmatch patterns of the beams to read (SC50M*); None reads every
    # beam.
    sar_beams: tuple[str, ...] | None = None

    def resolved(self):
        """Return the recipe as plain values that can be written to JSON."""

        def plain(value):
            if isinstance(value, (Path, date)):
                return str(value)
            if isinstance(value, tuple):
                return [plain(v) for v in value]
            return value

        return {k: plain(v) for k, v in asdict(self).items()}


def load_recipe(path, day=None):
    """Load and strictly validate a TOML recipe; relative paths resolve against its folder.

    With ``day`` (a date), the recipe is a per-day template: ``output_dir`` must contain
    ``{day}``, replaced by the day (YYYY-MM-DD), and the run covers that day alone. Without
    ``day``, an ``output_dir`` holding ``{day}`` is refused.
    """
    path = Path(path).resolve()
    if path.suffix != ".toml":
        raise ValueError("Recipe must be a .toml file")
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    output = data.get("output_dir")
    per_day = isinstance(output, str) and DAY_FIELD in output
    if per_day and day is None:
        raise ValueError(f"output_dir holds {DAY_FIELD}: run the recipe day by day (run-day)")
    if day is not None:
        if not per_day:
            raise ValueError(f"run-day needs a per-day recipe: output_dir must contain {DAY_FIELD}")
        data["start_date"] = day.isoformat()
        data["stop_date"] = (day + timedelta(days=1)).isoformat()
        data["output_dir"] = output.replace(DAY_FIELD, day.isoformat())
    # Reject unknown keys and missing required keys.
    optional = {"sar_archive_root", "sar_parquet_root"}
    # The distance-to-coast grid is a file, and a run goes on without it. The CMEMS in situ root
    # belongs to the buoy reference only (INSTRUMENT_KEYS), checked below.
    extra = {
        "distance_to_coast_file", "product_type", "sar_mode", "sar_archive_layout",
        "sar_platform", *RCM_KEYS, *INSTRUMENT_KEYS,
    }
    required = set(Recipe.__dataclass_fields__) - {"path"} - optional - extra
    unknown = set(data) - required - optional - extra
    if unknown or required - set(data):
        raise ValueError(
            f"Unknown recipe keys: {sorted(unknown)}; missing keys: {sorted(required - set(data))}"
        )
    # The SAR metadata comes from the archive, the daily parquet files, or both.
    if not optional & set(data):
        raise ValueError("Recipe needs sar_archive_root, sar_parquet_root, or both")
    platform = data.setdefault("sar_platform", "sentinel-1")
    if platform not in SAR_PLATFORMS:
        raise ValueError(f"sar_platform must be one of {list(SAR_PLATFORMS)}")
    product = (data["instrument"], data["platform"], data["resolution"])
    if any(not isinstance(v, str) for v in product) or product not in REFERENCE_PRODUCTS:
        raise ValueError("Unsupported reference instrument / platform / resolution combination")
    for key, instrument in INSTRUMENT_KEYS.items():
        if (key in data) != (data["instrument"] == instrument):
            raise ValueError(f"{key} is required for instrument {instrument!r} and only for it")
    if "swot_release" in data and data["swot_release"] not in SWOT_RELEASES:
        raise ValueError(f"swot_release must be one of {list(SWOT_RELEASES)}")
    if platform == "rcm":
        _check_rcm(data)
    elif platform == "rs2":
        _check_rs2(data)
    else:
        _check_sentinel1(data)
    return _finish(path, data)


def _check_rcm(data):
    """Validate the SAR keys of an RCM recipe in place: EODMS daily parquet files, GRD or SLC,
    every beam or those sar_beams names, one or several archive roots."""
    if "sar_parquet_root" not in data:
        raise ValueError(
            "sar_platform 'rcm' needs sar_parquet_root (the EODMS daily parquet files)"
        )
    refused = sorted(NOT_RCM_KEYS & set(data))
    if refused:
        raise ValueError(
            f"sar_platform 'rcm' takes no {refused}: an RCM run reads every beam (sar_beams "
            "narrows them) and its archive has one layout"
        )
    if data.get("product_type") not in RCM_PRODUCT_TYPES:
        raise ValueError(
            f"sar_platform 'rcm' needs product_type {' or '.join(RCM_PRODUCT_TYPES)} "
            "(there is no RCM L2 OCN product)"
        )
    data["sar_mode"] = None
    data["sar_archive_layout"] = None
    _check_beams(data)
    _check_archive_roots(data)
    _check_missions(data["sar_missions"], RCM_MISSIONS, "RCM")


def _check_rs2(data):
    """Validate the SAR keys of a RADARSAT-2 recipe in place: EODMS RADARSAT-2 daily parquet
    files, the RAW catalogue (the only one), every beam or those sar_beams names, one or several
    archive roots."""
    if "sar_parquet_root" not in data:
        raise ValueError(
            "sar_platform 'rs2' needs sar_parquet_root (the EODMS RADARSAT-2 daily parquet files)"
        )
    refused = sorted(NOT_RCM_KEYS & set(data))
    if refused:
        raise ValueError(
            f"sar_platform 'rs2' takes no {refused}: a RADARSAT-2 run reads every beam (sar_beams "
            "narrows them) of the EODMS catalogue, and its archive has one layout"
        )
    data.setdefault("product_type", "RAW")
    if data["product_type"] not in RS2_PRODUCT_TYPES:
        raise ValueError(
            "sar_platform 'rs2' needs product_type RAW: the EODMS RADARSAT-2 catalogue lists"
            " RAW acquisitions only"
        )
    data["sar_mode"] = None
    data["sar_archive_layout"] = None
    _check_beams(data)
    _check_archive_roots(data)
    _check_missions(data["sar_missions"], RS2_MISSIONS, "RADARSAT-2")


def _check_archive_roots(data):
    """Validate the optional sar_archive_root of an EODMS recipe in place: one folder or a list,
    searched in order."""
    if "sar_archive_root" in data:
        roots = data["sar_archive_root"]
        roots = roots if isinstance(roots, list) else [roots]
        if not roots or len(set(map(str, roots))) != len(roots):
            raise ValueError("sar_archive_root must be a path or a list of distinct paths")
        data["sar_archive_root"] = roots


def _check_beams(data):
    """Validate the optional sar_beams of an EODMS recipe in place (a tuple of fnmatch
    patterns)."""
    if "sar_beams" in data:
        beams = data["sar_beams"]
        if (
            not isinstance(beams, list)
            or not beams
            or any(not isinstance(b, str) or not b.strip() for b in beams)
            or len(set(beams)) != len(beams)
        ):
            raise ValueError("sar_beams must be a list of distinct beam patterns (e.g. 'SC50M*')")
        data["sar_beams"] = tuple(beams)


def _check_sentinel1(data):
    """Validate the SAR keys of a Sentinel-1 recipe in place (mode, product type, layout)."""
    if RCM_KEYS & set(data):
        raise ValueError(
            f"{sorted(RCM_KEYS & set(data))} is only for sar_platform 'rcm' or 'rs2'"
        )
    # One run reads one SAR product type: L2 OCN (the default), L1 SLC or L1 GRD. SLC and GRD are
    # read from the daily parquet files only: the archive source reads the OCN NetCDF headers.
    data.setdefault("product_type", "OCN")
    if data["product_type"] not in SAR_PRODUCT_TYPES:
        raise ValueError(f"product_type must be one of {list(SAR_PRODUCT_TYPES)}")
    if data["product_type"] in ("SLC", "GRD") and "sar_parquet_root" not in data:
        raise ValueError(f"product_type {data['product_type']} needs sar_parquet_root")
    mode = data.setdefault("sar_mode", "WV")
    if mode not in SAR_MODES:
        raise ValueError(f"sar_mode must be one of {list(SAR_MODES)}")
    # IW, EW and SM scenes are described by the daily parquet files alone; the archive, if
    # given, is only asked whether each product's measurement file exists.
    if mode != "WV" and "sar_parquet_root" not in data:
        raise ValueError(f"sar_mode {mode!r} needs sar_parquet_root (the daily parquet files)")
    # SLC is read per WV imagette or per IW, EW or SM scene; GRD per IW, EW or SM scene (WV has
    # no GRD product).
    if mode == "WV" and data["product_type"] == "GRD":
        raise ValueError("product_type 'GRD' is only read for sar_mode IW, EW or SM")
    # Where the SAFEs of sar_archive_root are filed (sar_parquet.ARCHIVE_LAYOUTS). The provider
    # tree holds IW and EW L2 OCN only, and is read through the daily parquet files.
    layout = data.setdefault("sar_archive_layout", "mpc")
    if layout not in ("mpc", "provider"):
        raise ValueError("sar_archive_layout must be 'mpc' or 'provider'")
    if layout == "provider" and (
        "sar_parquet_root" not in data or data["product_type"] != "OCN" or mode == "WV"
    ):
        raise ValueError(
            "sar_archive_layout 'provider' holds IW and EW OCN products: it needs "
            "sar_mode IW or EW, product_type OCN and sar_parquet_root"
        )
    _check_missions(data["sar_missions"], S1_MISSIONS, "Sentinel-1")


def _check_missions(missions, supported, platform):
    """Check that sar_missions lists distinct missions of the recipe's platform."""
    if (
        not isinstance(missions, list)
        or not missions
        or any(not isinstance(m, str) or m not in supported for m in missions)
        or len(set(missions)) != len(missions)
    ):
        raise ValueError(
            f"sar_missions must contain distinct supported {platform} missions {list(supported)}"
        )


def _finish(path, data):
    """Check dates and tolerance, make every path absolute (relative to the recipe file at path),
    check that the inputs exist, and return the Recipe."""
    # Dates may be TOML dates or exact YYYY-MM-DD strings.
    for key in ["start_date", "stop_date"]:
        value = data[key]
        if isinstance(value, str):
            try:
                parsed = date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError(f"{key} must be YYYY-MM-DD") from exc
            if parsed.isoformat() != value:
                raise ValueError(f"{key} must be YYYY-MM-DD")
            data[key] = parsed
        elif type(value) is not date:
            raise ValueError(f"{key} must be a date")
    if data["start_date"] >= data["stop_date"]:
        raise ValueError("start_date must precede exclusive stop_date")
    tolerance = data["time_tolerance_minutes"]
    if (
        isinstance(tolerance, bool)
        or not isinstance(tolerance, (int, float))
        or not math.isfinite(tolerance)
        or tolerance <= 0
        or tolerance > 1440
    ):
        raise ValueError("Time tolerance must be finite and in (0, 1440] minutes")

    def absolute(key, value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be a nonempty path")
        return (path.parent / value).resolve()

    # Make every path absolute, relative to the recipe file.
    paths = ["reference_root", "output_dir"]
    inputs = ["reference_root"]
    folder_keys = {k for k in INSTRUMENT_KEYS if k.endswith("_root")}
    for key in sorted(({"sar_archive_root", "sar_parquet_root"} | folder_keys) & set(data)):
        paths.append(key)
        inputs.append(key)
    for key in paths:
        # A list only where the platform takes one (RCM, RADARSAT-2: several archive roots).
        if key == "sar_archive_root" and data["sar_platform"] in ("rcm", "rs2"):
            data[key] = tuple(absolute(key, value) for value in data[key])
        else:
            data[key] = absolute(key, data[key])
    if "distance_to_coast_file" in data:
        # Not required to exist here: the run flags a missing file and carries on.
        data["distance_to_coast_file"] = absolute(
            "distance_to_coast_file", data["distance_to_coast_file"]
        )
    # Inputs must exist, and results must never be written inside them.
    for key in inputs:
        for folder in data[key] if isinstance(data[key], tuple) else [data[key]]:
            if not folder.is_dir():
                raise ValueError(f"{key} directory does not exist: {folder}")
            if data["output_dir"].is_relative_to(folder):
                raise ValueError(f"output_dir must stay outside {key}")
    return Recipe(path=path, **{**data, "sar_missions": tuple(data["sar_missions"])})
