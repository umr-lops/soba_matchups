"""Sailing drone wind reference (sailing_drone_wind / pmel_erddap): file choice, the six wind naming
conventions, units, heights, flags, and matching.

The synthetic SAR fixture (conftest.local_recipe) has imagette 1 on (0..1 deg, 0..1 deg) at
2026-06-29 12:00:00-12:00:03 and imagette 2 across the dateline (lat 10..11, lon 179.8..-179.8)
at 12:10:00-12:10:03.
"""

from datetime import date
from itertools import groupby
import json

import netCDF4
import numpy as np
import pytest

DAY = "2026-06-29"
NAN = float("nan")
SPEED_UNITS = {
    "UWND_MEAN": {"units": "m s-1", "installed_height": 5.2},
    "VWND_MEAN": {"units": "m s-1", "installed_height": 5.2},
    "WIND_SPEED_MEAN": {"units": "m s-1", "installed_height": 5.2},
    "WIND_FROM_MEAN": {"units": "degree", "installed_height": 5.2},
    "WIND_MEASUREMENT_HEIGHT_MEAN": {"units": "m"},
    "wind_speed_mean_motion_corrected": {"units": "knot", "sensor_height": 0.66},
    "wind_from_direction_mean_motion_corrected": {"units": "deg", "sensor_height": 0.66},
}


def seconds(clock, day=DAY):
    """Seconds since 1970 of the day at HH:MM."""
    stamp = np.datetime64(f"{day}T{clock}:00", "s")
    return float(stamp.astype("int64"))


def write_drone(
    root,
    name,
    records,
    *,
    maker="Saildrone",
    source="pmel_erddap",
    coverage=(f"{DAY}T00:00:00Z", f"{DAY}T23:59:00Z"),
    attributes=SPEED_UNITS,
):
    """Write one drone-year file the way get_sailing_drone does (CF contiguous ragged array).

    records are dicts with "dataset", "clock" (HH:MM of DAY, or "day" too), "lon", "lat" and any
    per-record variable; consecutive records of one dataset form one trajectory.
    """
    folder = root / "pmel_erddap" / "pmel_erddap_concat"
    folder.mkdir(parents=True, exist_ok=True)
    groups = [(d, len(list(g))) for d, g in groupby(r["dataset"] for r in records)]
    variables = sorted({k for r in records for k in r} - {"dataset", "clock", "day", "lon", "lat"})
    with netCDF4.Dataset(folder / name, "w") as ds:
        ds.featureType = "trajectory"
        ds.source = source
        ds.platform = name.rsplit("_", 1)[0]
        ds.makers = maker
        ds.platform_type = "sailing drone"
        ds.history = "2026-12-10T10:33:32Z get_sailing_drone 0.1.0: concat"
        ds.time_coverage_start, ds.time_coverage_end = coverage
        ds.createDimension("trajectory", len(groups))
        ds.createDimension("obs", len(records))
        width = max(len(d) for d, _ in groups)
        ds.createDimension("dataset_strlen", width)
        names = ds.createVariable("dataset", "S1", ("trajectory", "dataset_strlen"))
        names[:] = netCDF4.stringtochar(np.array([d for d, _ in groups], dtype=f"S{width}"))
        ds.createVariable("rowSize", "i4", ("trajectory",))[:] = [n for _, n in groups]
        time = ds.createVariable("time", "f8", ("obs",))
        time.units = "seconds since 1970-01-01T00:00:00Z"
        time[:] = [seconds(r["clock"], r.get("day", DAY)) for r in records]
        for key, column in (("lon", "longitude"), ("lat", "latitude")):
            ds.createVariable(column, "f8", ("obs",), fill_value=NAN)[:] = [r[key] for r in records]
        for variable in variables:
            v = ds.createVariable(variable, "f8", ("obs",), fill_value=NAN)
            for key, value in attributes.get(variable, {}).items():
                setattr(v, key, value)
            v[:] = [r.get(variable, NAN) for r in records]
    return folder / name


@pytest.fixture
def drones(tmp_path):
    """A Saildrone and an Oshen file of the day, as the end-to-end test matches them."""
    root = tmp_path / "sailing_drone_wind"
    write_drone(
        root,
        "sd1001_2026.nc",
        [
            # A later trajectory first: the file is not in time order.
            {"dataset": "sd1001_tpos_2026", "clock": "12:20", "lon": 0.6, "lat": 0.5,
             "WIND_SPEED_MEAN": 7.0, "WIND_FROM_MEAN": 200.0},  # no u/v: the next convention
            {"dataset": "sd1001_tpos_2026", "clock": "12:31", "lon": 0.5, "lat": 0.5,
             "UWND_MEAN": 1.0, "VWND_MEAN": 1.0},  # over 30 min after imagette 1
            {"dataset": "sd1001_tpos_2026", "clock": "11:00", "lon": 50.0, "lat": 50.0,
             "UWND_MEAN": 1.0, "VWND_MEAN": 1.0},  # far from both imagettes
            {"dataset": "sd1001_tpos_2026_LWR", "clock": "12:00", "lon": 0.5, "lat": 0.5,
             "UWND_MEAN": -3.0, "VWND_MEAN": -4.0, "WIND_MEASUREMENT_HEIGHT_MEAN": 5.1,
             "WND_QC": 2.0, "WND_DM": 1.0},  # in imagette 1, from 36.87 deg at 5 m/s
        ],
    )  # fmt: skip
    write_drone(
        root,
        "oshenPD1_2026.nc",
        [
            {"dataset": "oshenPD1_hurricane_2026", "clock": "12:10", "lon": 179.9, "lat": 10.5,
             "wind_speed_mean_motion_corrected": 10.0,
             "wind_from_direction_mean_motion_corrected": 90.0},  # imagette 2, in knots
            {"dataset": "oshenPD1_hurricane_2026", "clock": "12:41", "lon": 179.9, "lat": 10.5,
             "wind_speed_mean_motion_corrected": 10.0,
             "wind_from_direction_mean_motion_corrected": 90.0},  # over 30 min: out
        ],
        maker="Oshen",
    )  # fmt: skip
    return root


def recipe_for(root, start=DAY, stop="2026-06-30", platform="pmel_erddap"):
    """A recipe with the fields the adapter reads."""
    from soba_matchups.config import Recipe

    return Recipe(
        path=root / "sailing_drone_wind.toml",
        reference_root=root,
        start_date=date.fromisoformat(start),
        stop_date=date.fromisoformat(stop),
        sar_missions=("S1A",),
        time_tolerance_minutes=30,
        output_dir=root.parent / "out",
        instrument="sailing_drone_wind",
        platform=platform,
        resolution="point",
        sar_archive_root=root,
    )


def everything(ref):
    """Every point field of a read file, in time order."""
    return ref["fields_at"](np.arange(len(ref["time"])))


def test_files_are_chosen_by_year_coverage_and_wind_variable(drones):
    from soba_matchups.adapters import sailing_drone_wind

    record = {"dataset": "x", "clock": "12:00", "lon": 0.0, "lat": 0.0}
    wind = {"UWND_MEAN": 1.0, "VWND_MEAN": 1.0}
    write_drone(drones, "sd1002_2025.nc", [{**record, "day": "2025-06-29", **wind}])
    write_drone(
        drones,
        "sd1003_2026.nc",
        [{**record, "day": "2026-01-02", **wind}],
        coverage=("2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z"),
    )
    write_drone(drones, "sd1004_2026.nc", [{**record, "TEMP_AIR_MEAN": 20.0}])
    recipe = recipe_for(drones)
    assert [p.name for p in sailing_drone_wind.find_files(recipe)] == [
        "oshenPD1_2026.nc",
        "sd1001_2026.nc",
    ]
    selection = sailing_drone_wind.selection(recipe)
    assert selection["files_of_the_years"] == 4
    assert selection["drones"] == ["oshenPD1", "sd1001"]
    assert selection["files_left_out_outside_the_days"] == 1
    assert selection["files_left_out_without_wind_variable"] == ["sd1004_2026.nc"]
    # A day without any drone file is a ValueError, which run-day turns into a skipped day.
    with pytest.raises(ValueError, match="No sailing drone wind file"):
        sailing_drone_wind.find_files(recipe_for(drones, start="2024-01-01", stop="2024-01-02"))
    with pytest.raises(ValueError, match="folder does not exist"):
        sailing_drone_wind.find_files(recipe_for(drones, platform="aoml_erddap"))


def test_wind_is_taken_per_record_from_the_first_convention_holding_a_pair(drones):
    from soba_matchups.adapters import sailing_drone_wind

    path = drones / "pmel_erddap" / "pmel_erddap_concat" / "sd1001_2026.nc"
    ref = sailing_drone_wind.reader(recipe_for(drones))(path)
    # Sorted by time across the two trajectories; flat is the record's row in the file.
    assert np.all(np.diff(ref["time"].astype("int64")) > 0)
    assert ref["flat"].tolist() == [2, 3, 0, 1]
    fields = everything(ref)
    assert fields["wind_variable"].tolist() == [
        "UWND_MEAN/VWND_MEAN",
        "UWND_MEAN/VWND_MEAN",
        "WIND_SPEED_MEAN/WIND_FROM_MEAN",
        "UWND_MEAN/VWND_MEAN",
    ]
    # (u, v) = (-3, -4): 5 m/s from 36.87 deg (it blows toward the south-west).
    assert fields["wind_speed"][1] == pytest.approx(5.0)
    assert fields["wind_direction_from"][1] == pytest.approx(np.degrees(np.arctan2(3, 4)))
    assert fields["wind_speed"][2] == 7.0 and fields["wind_direction_from"][2] == 200.0
    # The record's own height where the file has one, else the height stated on the variable.
    assert fields["ref_anemometer_height"].tolist() == [5.2, 5.1, 5.2, 5.2]
    assert fields["ref_anemometer_height_source"].tolist() == [
        "UWND_MEAN.installed_height",
        "WIND_MEASUREMENT_HEIGHT_MEAN",
        "WIND_SPEED_MEAN.installed_height",
        "UWND_MEAN.installed_height",
    ]
    assert fields["source_dataset"].tolist() == [
        "sd1001_tpos_2026",
        "sd1001_tpos_2026_LWR",
        "sd1001_tpos_2026",
        "sd1001_tpos_2026",
    ]
    assert np.isnan(fields["wind_qc"][[0, 2, 3]]).all() and fields["wind_qc"][1] == 2.0
    assert fields["wind_dm"][1] == 1.0
    assert ref["source"] == "Saildrone" and ref["version"] == "get_sailing_drone 0.1.0"
    assert ref["group_fields"] == {
        "reference_platform": "sd1001",
        "reference_platform_type": "sailing drone",
    }


def test_records_without_a_full_pair_or_a_position_are_not_read(tmp_path):
    from soba_matchups.adapters import sailing_drone_wind

    root = tmp_path / "sailing_drone_wind"
    path = write_drone(
        root,
        "sd1005_2026.nc",
        [
            {"dataset": "d", "clock": "12:00", "lon": 1.0, "lat": 1.0,
             "WIND_SPEED_MEAN": 3.0},  # a speed without a direction
            {"dataset": "d", "clock": "12:01", "lon": NAN, "lat": NAN,
             "WIND_SPEED_MEAN": 3.0, "WIND_FROM_MEAN": 10.0},  # no position
            {"dataset": "d", "clock": "12:02", "lon": 1.0, "lat": 1.0,
             "WIND_SPEED_MEAN": 0.0, "WIND_FROM_MEAN": 10.0},  # calm: kept
        ],
    )  # fmt: skip
    ref = sailing_drone_wind.reader(recipe_for(root))(path)
    assert ref["flat"].tolist() == [2]
    assert everything(ref)["wind_speed"].tolist() == [0.0]


def test_knots_are_converted_and_unknown_units_are_refused(drones, tmp_path):
    from soba_matchups.adapters import sailing_drone_wind

    path = drones / "pmel_erddap" / "pmel_erddap_concat" / "oshenPD1_2026.nc"
    ref = sailing_drone_wind.reader(recipe_for(drones))(path)
    fields = everything(ref)
    assert fields["wind_speed"].tolist() == pytest.approx([10 * 1852 / 3600] * 2)
    assert fields["ref_anemometer_height"].tolist() == [0.66, 0.66]
    assert ref["source"] == "Oshen"

    root = tmp_path / "other"
    record = {"dataset": "d", "clock": "12:00", "lon": 1.0, "lat": 1.0}
    path = write_drone(
        root,
        "sd1006_2026.nc",
        [{**record, "WIND_SPEED_MEAN": 3.0, "WIND_FROM_MEAN": 10.0}],
        attributes={"WIND_SPEED_MEAN": {"units": "km h-1"}},
    )
    with pytest.raises(ValueError, match="Unsupported units 'km h-1'"):
        sailing_drone_wind.reader(recipe_for(root))(path)
    # A speed whose units are not stated is in m s-1 (the 2026 Saildrone files).
    path = write_drone(
        root,
        "sd1007_2026.nc",
        [{**record, "wind_speed_world_filtered": 3.0, "wind_direction_world_filtered": 10.0}],
        attributes={},
    )
    ref = sailing_drone_wind.reader(recipe_for(root))(path)
    assert everything(ref)["wind_speed"].tolist() == [3.0]


def test_the_anemometer_height_is_the_one_stated_for_the_anemometer_and_says_where(tmp_path):
    """wind_speed / wind_dir are computed from u and v and state no height: the height stated for
    the same anemometer's gust is used; a file stating none anywhere gives a null height."""
    from soba_matchups.adapters import sailing_drone_wind

    root = tmp_path / "sailing_drone"
    record = {"dataset": "d", "clock": "12:00", "lon": 1.0, "lat": 1.0, "wind_speed": 6.0,
              "wind_dir": 45.0, "GUST_WND_MEAN": 8.0}  # fmt: skip
    plain = {"wind_speed": {"units": "m s-1"}, "wind_dir": {"units": "degrees"}}
    stated = {**plain, "GUST_WND_MEAN": {"units": "m s-1", "installed_height": 5.0}}
    path = write_drone(root, "sd1029_2026.nc", [record], attributes=stated)
    fields = everything(sailing_drone_wind.reader(recipe_for(root))(path))
    assert fields["ref_anemometer_height"].tolist() == [5.0]
    assert fields["ref_anemometer_height_source"].tolist() == ["GUST_WND_MEAN.installed_height"]
    path = write_drone(root, "sd1034_2026.nc", [record], attributes=plain)
    fields = everything(sailing_drone_wind.reader(recipe_for(root))(path))
    assert np.isnan(fields["ref_anemometer_height"][0])
    assert fields["ref_anemometer_height_source"].tolist() == [None]


def test_what_a_10_m_conversion_needs_is_read_per_record_with_its_sensor_height(tmp_path):
    from soba_matchups.adapters import sailing_drone_wind

    root = tmp_path / "sailing_drone"
    wind = {"lon": 1.0, "lat": 1.0, "UWND_MEAN": 3.0, "VWND_MEAN": 4.0}
    attributes = {
        **SPEED_UNITS,
        "TEMP_AIR_MEAN": {"units": "degree_C", "installed_height": 2.3},
        "RH_MEAN": {"units": "percent", "installed_height": 2.3},
        "BARO_PRES_MEAN": {"units": "hPa", "installed_height": 0.2},
        # Two sea temperature sensors: the shallower one first, the other where it has none.
        "TEMP_DEPTH_HALFMETER_MEAN": {"units": "degree_C", "installed_height": -0.5},
        "TEMP_SBE37_MEAN": {"units": "degree_C", "installed_height": -1.7},
    }
    path = write_drone(
        root,
        "sd1010_2026.nc",
        [
            {"dataset": "d", "clock": "12:00", **wind, "TEMP_AIR_MEAN": 25.0, "RH_MEAN": 80.0,
             "BARO_PRES_MEAN": 1012.0, "TEMP_DEPTH_HALFMETER_MEAN": 27.0,
             "TEMP_SBE37_MEAN": 26.5},
            {"dataset": "d", "clock": "12:01", **wind, "TEMP_SBE37_MEAN": 26.4},
        ],
        attributes=attributes,
    )  # fmt: skip
    fields = everything(sailing_drone_wind.reader(recipe_for(root))(path))
    assert fields["ref_air_temperature"][0] == 25.0
    assert fields["ref_air_temperature_height"][0] == 2.3
    assert fields["ref_relative_humidity"][0] == 80.0
    assert fields["ref_air_pressure"][0] == 1012.0
    assert fields["ref_air_pressure_height"][0] == 0.2
    assert fields["ref_sea_water_temperature"].tolist() == [27.0, 26.4]
    assert fields["ref_sea_water_temperature_height"].tolist() == [-0.5, -1.7]
    # No value at the record: null, and so is its height; the wind is still read.
    assert np.isnan(fields["ref_air_temperature"][1]) and np.isnan(fields["ref_air_pressure"][1])
    assert np.isnan(fields["ref_air_temperature_height"][1])

    # Oshen writes its humidity 0-100 under units "1"; any other unknown unit is refused.
    oshen = {
        "wind_speed_mean": {"units": "m s-1", "sensor_height": 0.65},
        "wind_from_direction_mean": {"units": "deg", "sensor_height": 0.65},
        "relative_humidity_mean": {"units": "1", "sensor_height": 0.65},
        "air_temperature_mean": {"units": "degC", "sensor_height": 0.65},
    }
    record = {"dataset": "d", "clock": "12:00", "lon": 1.0, "lat": 1.0, "wind_speed_mean": 5.0,
              "wind_from_direction_mean": 90.0, "relative_humidity_mean": 82.0,
              "air_temperature_mean": 28.0}  # fmt: skip
    path = write_drone(root, "oshenPC9_2026.nc", [record], maker="Oshen", attributes=oshen)
    fields = everything(sailing_drone_wind.reader(recipe_for(root))(path))
    assert fields["ref_relative_humidity"].tolist() == [82.0]
    assert fields["ref_relative_humidity_height"].tolist() == [0.65]
    assert fields["ref_air_temperature"].tolist() == [28.0]
    oshen["air_temperature_mean"] = {"units": "K"}
    path = write_drone(root, "oshenPC10_2026.nc", [record], maker="Oshen", attributes=oshen)
    with pytest.raises(ValueError, match="Unsupported units 'K' of air_temperature_mean"):
        sailing_drone_wind.reader(recipe_for(root))(path)


def test_a_file_of_another_source_is_refused_and_an_empty_day_is_skippable(tmp_path):
    from soba_matchups.adapters import SkippableReference, sailing_drone_wind

    root = tmp_path / "sailing_drone_wind"
    record = {"dataset": "d", "lon": 1.0, "lat": 1.0, "UWND_MEAN": 1.0, "VWND_MEAN": 1.0}
    path = write_drone(root, "sd1008_2026.nc", [{**record, "clock": "12:00"}], source="aoml")
    with pytest.raises(ValueError, match="Not a pmel_erddap file"):
        sailing_drone_wind.reader(recipe_for(root))(path)
    # The coverage attributes claim the day, but no wind record falls in it.
    path = write_drone(root, "sd1009_2026.nc", [{**record, "clock": "12:00", "day": "2026-06-30"}])
    with pytest.raises(SkippableReference, match="No sailing drone record"):
        sailing_drone_wind.reader(recipe_for(root))(path)


def test_sailing_drone_wind_recipe_names_its_source_as_platform(tmp_path):
    from soba_matchups.config import load_recipe

    (tmp_path / "drones").mkdir()
    (tmp_path / "esa").mkdir()
    text = """instrument = "sailing_drone_wind"
platform = "pmel_erddap"
resolution = "point"
reference_root = "drones"
start_date = "2026-06-29"
stop_date = "2026-06-30"
sar_missions = ["S1A"]
time_tolerance_minutes = 30
sar_archive_root = "esa"
output_dir = "run"
"""
    recipe = tmp_path / "sailing_drone_wind.toml"
    recipe.write_text(text)
    assert load_recipe(recipe).platform == "pmel_erddap"
    recipe.write_text(text.replace('platform = "pmel_erddap"', 'platform = "aoml_erddap"'))
    with pytest.raises(ValueError, match="Unsupported reference"):
        load_recipe(recipe)


def test_sailing_drone_wind_end_to_end_matches_every_record_in_the_footprint_and_the_tolerance(
    local_recipe, drones
):
    from soba_matchups.cli import main

    root = local_recipe.parent
    recipe = root / "sailing_drone_wind.toml"
    recipe.write_text(
        local_recipe.read_text()
        .replace('instrument = "hscat"', 'instrument = "sailing_drone_wind"')
        .replace('platform = "hy-2b"', 'platform = "pmel_erddap"')
        .replace('resolution = "25km"', 'resolution = "point"')
        .replace('reference_root = "reference"', f'reference_root = "{drones}"')
        .replace("time_tolerance_minutes = 1", "time_tolerance_minutes = 30")
        .replace('output_dir = "result"', 'output_dir = "drone_result"')
    )
    assert main(["run", "--recipe", str(recipe)]) == 0
    result = root / "drone_result"
    manifest = json.loads((result / "manifest.json").read_text())
    assert manifest["reference_product"] == "INSITU_PMEL_SAILING_DRONE_WIND"
    assert manifest["rules"]["policy"] == "sailing_drone_wind_local_ocn_imagette_v1"
    assert manifest["reference_selection"]["drones"] == ["oshenPD1", "sd1001"]
    assert manifest["reference_versions"] == ["get_sailing_drone 0.1.0"]
    assert manifest["units"]["wind_speed"].startswith("m s-1, at the anemometer height")

    items = {
        "IMG" + p.name.split("__IMG")[1][:3]: json.loads(p.read_text())
        for p in (result / "items").glob("*__INSITU_PMEL_SAILING_DRONE_WIND.json")
    }
    assert sorted(items) == ["IMG001", "IMG002"]
    first = items["IMG001"]["properties"]
    assert first["sarmatchup:other_instrument"] == "Saildrone"
    assert first["sarmatchup:other_type"] == "in_situ"
    (group,) = first["sarmatchup:matchups"]
    assert group["reference_platform"] == "sd1001"
    assert group["reference_platform_type"] == "sailing drone"
    # Imagette 1, 12:00:00-12:00:03 +- 30 min: the u/v record at 12:00 and the speed/direction
    # record at 12:20; the one at 12:31 is outside and the far one elsewhere.
    points = [(p["ref_time_utc"][11:16], p["wind_variable"], p["wind_qc"]) for p in group["points"]]
    assert points == [
        ("12:00", "UWND_MEAN/VWND_MEAN", 2),
        ("12:20", "WIND_SPEED_MEAN/WIND_FROM_MEAN", None),
    ]
    second = items["IMG002"]["properties"]
    assert second["sarmatchup:other_instrument"] == "Oshen"
    (group,) = second["sarmatchup:matchups"]
    # Across the dateline, in knots in the file and in m s-1 in the Item.
    (point,) = group["points"]
    assert point["ref_lon"] == pytest.approx(179.9)
    assert point["wind_speed"] == pytest.approx(10 * 1852 / 3600)
    assert point["ref_anemometer_height"] == 0.66
    # Every point has the fields of a 10 m conversion, null where the file has no value.
    assert point["ref_air_temperature"] is None and point["ref_air_temperature_height"] is None
    assert point["ref_sea_water_temperature"] is None
    assert manifest["units"]["ref_air_pressure"].startswith("hPa at the sensor")
