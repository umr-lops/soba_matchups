"""Wave buoy reference (buoy_waves): daily CERSAT/SIAM files, overlap rule, no filtering, matching.

The synthetic SAR fixture (conftest.local_recipe) has imagette 1 on (0..1 deg, 0..1 deg) at
2026-06-29 12:00:00-12:00:03 and imagette 2 across the dateline (lat 10..11, lon 179.8..-179.8)
at 12:10:00-12:10:03.
"""

from datetime import date
import json

import numpy as np
import pandas as pd
import pytest

DAY = "2026-06-29"


def stamp(clock, day=DAY):
    """A UTC timestamp of the day at HH:MM."""
    return pd.Timestamp(f"{day}T{clock}:00")


def write_day(root, tree, day, rows, name="cmems_wave_20260629000000.parquet"):
    """Write one daily file; rows are (id, clock, z, lon, lat, swh, flag, vhm0, vhm0_qc)."""
    folder = root / tree / f"{day.year:04d}" / f"{day.timetuple().tm_yday:03d}"
    folder.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(
        {
            "id": [r[0] for r in rows],
            "time": [stamp(r[1], day.isoformat()) for r in rows],
            "z": [r[2] for r in rows],
            "lon": [r[3] for r in rows],
            "lat": [r[4] for r in rows],
            "swh": [r[5] for r in rows],
            "swh_rejection_flag": [r[6] for r in rows],
            "VHM0": [r[7] for r in rows],
            "VHM0_QC": np.array([r[8] for r in rows], dtype="float32"),
            "POSITION_QC": np.ones(len(rows), dtype="float32"),
            "TIME_QC": np.ones(len(rows), dtype="float32"),
            "VGHS": np.nan,  # a column the adapter does not read
        }
    ).set_index(["id", "time", "z"])
    frame.to_parquet(folder / name)


@pytest.fixture
def waves(tmp_path):
    """A wave tree with the two trees over the same day, and a record in no imagette."""
    root = tmp_path / "wind_wave"
    day = date.fromisoformat(DAY)
    nan = float("nan")
    write_day(
        root,
        "rep",
        day,
        [
            ("cw1300131", "12:00", 0, 0.5, 0.5, 2.5, 0.0, 2.5, 1.0),  # in imagette 1, also in nrt
            ("cw1300131", "12:20", 0, 0.5, 0.5, 2.6, 0.0, 2.6, 1.0),  # 20 min later: in tolerance
            ("cw42056", "12:10", 0, 179.9, 10.5, nan, 56.0, nan, nan),  # imagette 2, no Hs
            ("cw42056", "12:41", 0, 179.9, 10.5, 99999.0, 56.0, 99999.0, 4.0),  # over 30 min: out
            ("cw9999999", "12:00", 0, 50.0, 50.0, 1.0, 0.0, 1.0, 1.0),  # far from both
        ],
    )
    write_day(
        root,
        "nrt",
        day,
        [
            ("cw1300131", "12:00", 0, 0.5, 0.5, 2.49, 0.0, 2.49, 1.0),  # same key as rep: left out
            ("cw1300131", "12:00", 1, 0.5, 0.5, 2.4, 0.0, 2.4, 1.0),  # another level: kept
            ("cw3100001", "12:05", 0, 0.4, 0.6, -7999.0, 2.0, -7999.0, 3.0),  # a fill value: kept
        ],
    )
    return root


def recipe_for(root, start=DAY, stop="2026-06-30", tolerance=30):
    """A recipe-like object with the fields the adapter reads."""
    from soba_matchups.config import Recipe

    return Recipe(
        path=root / "buoy_waves.toml",
        reference_root=root,
        start_date=date.fromisoformat(start),
        stop_date=date.fromisoformat(stop),
        sar_missions=("S1A",),
        time_tolerance_minutes=tolerance,
        output_dir=root.parent / "out",
        instrument="buoy_waves",
        platform="cmems-cersat",
        resolution="point",
        sar_archive_root=root,
    )


def test_both_trees_are_listed_for_the_requested_days_and_one_day_each_side(waves):
    from soba_matchups.adapters import buoy_waves

    day = date.fromisoformat(DAY)
    write_day(
        waves,
        "rep",
        date.fromisoformat("2026-06-28"),
        [("cw1", "23:50", 0, 0.5, 0.5, 1.0, 0.0, 1.0, 1.0)],
    )
    write_day(
        waves,
        "rep",
        date.fromisoformat("2026-06-27"),
        [("cw1", "23:50", 0, 0.5, 0.5, 1.0, 0.0, 1.0, 1.0)],
    )
    recipe = recipe_for(waves)
    names = sorted(
        str(p.relative_to(waves)).split("/cmems")[0] for p in buoy_waves.find_files(recipe)
    )
    assert names == ["nrt/2026/180", "rep/2026/179", "rep/2026/180"]  # 28 June (179) is read
    selection = buoy_waves.selection(recipe)
    assert selection["files"] == {"rep": 2, "nrt": 1}
    assert selection["days_read"] == ["2026-06-28", DAY, "2026-06-30"]
    assert day.timetuple().tm_yday == 180


def test_a_run_over_no_file_is_refused(tmp_path):
    from soba_matchups.adapters import buoy_waves

    (tmp_path / "wind_wave").mkdir()
    with pytest.raises(ValueError, match="No buoy wave file"):
        buoy_waves.find_files(recipe_for(tmp_path / "wind_wave"))


def test_every_record_is_kept_and_the_reprocessed_one_wins_on_the_overlap(waves):
    from soba_matchups.adapters import buoy_waves

    recipe = recipe_for(waves)
    read = buoy_waves.reader(recipe)
    paths = {
        p.parent.parent.parent.name + "/" + p.name: p for p in buoy_waves.find_files(recipe)
    }  # same file name in both trees
    rep = read(paths["rep/cmems_wave_20260629000000.parquet"])
    nrt = read(paths["nrt/cmems_wave_20260629000000.parquet"])
    # Nothing is dropped from the reprocessed file: no Hs, a fill value, a far buoy.
    assert len(rep["time"]) == 5
    values = rep["fields_at"](np.arange(5))
    assert sorted(values["platform_id"]) == sorted(
        ["cw1300131", "cw1300131", "cw42056", "cw42056", "cw9999999"]
    )
    assert np.isnan(values["swh"]).sum() == 1
    assert 99999.0 in values["swh"]
    # The near real time record with the same platform, time and level as a reprocessed one is
    # left out; the other level and the other platform stay, with the fill value as it is.
    assert len(nrt["time"]) == 2
    kept = nrt["fields_at"](np.arange(2))
    assert sorted(kept["swh"]) == [-7999.0, 2.4]
    assert set(kept["data_mode"]) == {"nrt"} and set(values["data_mode"]) == {"rep"}


def test_the_files_of_the_neighbour_days_pass_the_pipeline_range_check(tmp_path):
    from soba_matchups import pipeline

    root = tmp_path / "wind_wave"
    row = ("cw1", "23:50", 0, 0.5, 0.5, 1.0, 0.0, 1.0, 1.0)
    write_day(root, "nrt", date.fromisoformat("2026-06-28"), [row])  # the day before
    write_day(root, "nrt", date.fromisoformat("2026-06-29"), [("cw1", "12:00", *row[2:])])
    write_day(root, "nrt", date.fromisoformat("2026-06-30"), [("cw1", "00:10", *row[2:])])
    refs = pipeline.reference_inputs(recipe_for(root, start=DAY, stop="2026-06-30"))
    assert len(refs) == 3  # the two neighbours are read for the tolerance, and accepted
    assert {r["granule_start_day"] for r in refs} == {date.fromisoformat(DAY)}


def test_a_file_with_no_record_in_the_days_is_skippable(waves):
    from soba_matchups.adapters import SkippableReference, buoy_waves

    day = date.fromisoformat("2026-06-30")
    write_day(waves, "rep", day, [("cw1", "12:00", 0, 0.5, 0.5, 1.0, 0.0, 1.0, 1.0)])
    recipe = recipe_for(waves, tolerance=1)
    read = buoy_waves.reader(recipe)
    path = next(p for p in buoy_waves.find_files(recipe) if "/181/" in str(p))
    with pytest.raises(SkippableReference):
        read(path)


def drop_columns(root, tree, names):
    """Rewrite the daily file of DAY in one tree without these columns."""
    day = date.fromisoformat(DAY)
    path = root / tree / f"{day.year:04d}" / f"{day.timetuple().tm_yday:03d}"
    path = path / "cmems_wave_20260629000000.parquet"
    frame = pd.read_parquet(path)
    frame = frame.reset_index().drop(columns=names).set_index(
        [c for c in ("id", "time", "z") if c not in names]
    )
    frame.to_parquet(path)
    return path


def test_a_file_without_the_optional_columns_is_read_with_empty_values(waves, caplog):
    from soba_matchups.adapters import buoy_waves

    path = drop_columns(waves, "rep", ["POSITION_QC", "TIME_QC", "VHM0", "VHM0_QC"])
    read = buoy_waves.reader(recipe_for(waves))
    with caplog.at_level("WARNING"):
        ref = read(path)
    values = ref["fields_at"](np.arange(len(ref["time"])))
    assert len(ref["time"]) == 5
    assert np.isnan(values["position_qc"]).all() and np.isnan(values["time_qc"]).all()
    assert np.isnan(values["vhm0"]).all() and np.isnan(values["vhm0_qc"]).all()
    assert np.isfinite(values["swh"]).sum() == 4  # the wave height is still read
    assert "POSITION_QC" in caplog.text and path.name in caplog.text


def test_a_file_without_a_wave_height_column_is_skippable(waves):
    from soba_matchups.adapters import SkippableReference, buoy_waves

    path = drop_columns(waves, "rep", ["swh"])
    with pytest.raises(SkippableReference, match="wave height"):
        buoy_waves.reader(recipe_for(waves))(path)


def test_a_file_without_a_required_column_names_the_file_and_the_column(waves):
    from soba_matchups.adapters import buoy_waves

    path = drop_columns(waves, "rep", ["lat"])
    with pytest.raises(ValueError, match=r"cmems_wave_20260629000000\.parquet: no lat column"):
        buoy_waves.reader(recipe_for(waves))(path)


def test_the_safe_pass_agrees_with_the_exact_test_and_keeps_strict_bounds():
    from soba_matchups.adapters import buoy_waves, scat

    product = {
        "Id": "test-safe-wv",
        "ContentDate": {"Start": "2026-06-29T12:00:00Z", "End": "2026-06-29T12:00:03Z"},
        "GeoFootprint": {
            "type": "Polygon",
            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
        },
    }
    times = np.array(
        [stamp(c).to_datetime64() for c in ["11:29", "11:30", "11:31", "12:00", "12:30", "12:31"]],
        dtype="datetime64[ns]",
    )
    times[4] += np.timedelta64(3, "s")  # exactly end + 30 min: outside
    reference = {
        "time": times,
        "lon": np.array([0.5, 0.5, 0.5, 1.5, 0.5, 0.5]),
        "lat": np.full(6, 0.5),
    }
    expected = scat.match_cells(product, reference, 30)
    assert list(buoy_waves.match_safe(product, reference, 30)) == list(expected) == [2]


def test_buoy_waves_recipe_takes_no_cmems_root_and_the_product_is_known(tmp_path):
    from soba_matchups.config import load_recipe

    (tmp_path / "wave").mkdir()
    (tmp_path / "esa").mkdir()
    text = """instrument = "buoy_waves"
platform = "cmems-cersat"
resolution = "point"
reference_root = "wave"
start_date = "2026-06-29"
stop_date = "2026-06-30"
sar_missions = ["S1A"]
time_tolerance_minutes = 30
sar_archive_root = "esa"
output_dir = "run"
"""
    recipe = tmp_path / "buoy_waves.toml"
    recipe.write_text(text)
    assert load_recipe(recipe).instrument == "buoy_waves"
    recipe.write_text(text.replace('platform = "cmems-cersat"', 'platform = "ndbc-tao-cmems"'))
    with pytest.raises(ValueError, match="Unsupported reference"):
        load_recipe(recipe)


def test_buoy_waves_end_to_end_matches_every_record_in_the_footprint_and_the_tolerance(
    local_recipe, waves
):
    from soba_matchups.cli import main

    root = local_recipe.parent
    recipe = root / "buoy_waves.toml"
    recipe.write_text(
        local_recipe.read_text()
        .replace('instrument = "hscat"', 'instrument = "buoy_waves"')
        .replace('platform = "hy-2b"', 'platform = "cmems-cersat"')
        .replace('resolution = "25km"', 'resolution = "point"')
        .replace('reference_root = "reference"', f'reference_root = "{waves}"')
        .replace("time_tolerance_minutes = 1", "time_tolerance_minutes = 30")
        .replace('output_dir = "result"', 'output_dir = "buoy_waves_result"')
    )
    assert main(["run", "--recipe", str(recipe)]) == 0
    result = root / "buoy_waves_result"
    manifest = json.loads((result / "manifest.json").read_text())
    assert manifest["reference_product"] == "INSITU_CMEMS_WAVE_CERSAT"
    assert manifest["rules"]["policy"] == "buoy_waves_local_ocn_imagette_v1"
    assert manifest["reference_selection"]["files"] == {"rep": 1, "nrt": 1}
    assert manifest["units"]["swh"].startswith("m, significant wave height")

    items = {
        "IMG" + p.name.split("__IMG")[1][:3]: json.loads(p.read_text())
        for p in (result / "items").glob("*__INSITU_CMEMS_WAVE_CERSAT.json")
    }
    assert sorted(items) == ["IMG001", "IMG002"]
    first = items["IMG001"]["properties"]
    assert first["sarmatchup:other_type"] == "in_situ"
    points = [point for group in first["sarmatchup:matchups"] for point in group["points"]]
    # Imagette 1, 12:00:00-12:00:03 +- 30 min: both rep records of cw1300131 (12:00, 12:20), the
    # nrt record of the other level and the nrt fill value; the same-key nrt record is not read.
    assert sorted((p["platform_id"], p["data_mode"], p["swh"]) for p in points) == [
        ("cw1300131", "nrt", 2.4),
        ("cw1300131", "rep", 2.5),
        ("cw1300131", "rep", 2.6),
        ("cw3100001", "nrt", -7999.0),
    ]
    second = items["IMG002"]["properties"]
    points = [point for group in second["sarmatchup:matchups"] for point in group["points"]]
    # Across the dateline: the record without Hs is kept (null), the one over 30 min later is not.
    assert [(p["platform_id"], p["swh"], p["swh_rejection_flag"]) for p in points] == [
        ("cw42056", None, 56)
    ]


def test_a_link_from_one_tree_to_the_other_is_read_once_as_what_it_is(waves):
    """On Datarmor rep/2025 is a link to nrt/2025: no file is read twice or called reprocessed."""
    from soba_matchups.adapters import buoy_waves

    day = date.fromisoformat("2025-03-01")
    write_day(waves, "nrt", day, [("1300131", "12:00", 0, 0.5, 0.5, 1.5, 0.0, 1.5, 1.0)])
    (waves / "rep" / "2025").symlink_to("../nrt/2025")
    recipe = recipe_for(waves, start="2025-03-01", stop="2025-03-02")
    files = buoy_waves.find_files(recipe)
    assert [p.parent.parent.parent.name for p in files] == ["nrt"]
    assert buoy_waves.selection(recipe)["files"] == {"rep": 0, "nrt": 1}
    ref = buoy_waves.reader(recipe)(files[0])
    assert set(ref["fields_at"](np.arange(len(ref["time"])))["data_mode"]) == {"nrt"}


def test_other_references_still_refuse_repeated_file_names():
    from soba_matchups.adapters import alti, buoy_waves, buoy_wind, scat, swot

    assert buoy_waves.REPEATED_NAMES is True
    assert not any(getattr(m, "REPEATED_NAMES", False) for m in (alti, buoy_wind, scat, swot))
