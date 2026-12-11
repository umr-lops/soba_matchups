"""RCM scenes from the EODMS daily parquet files: titles, recipes, discovery, angles, runs."""

from datetime import datetime, timezone
import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from shapely import from_wkb
from shapely.geometry import Polygon, shape

from soba_matchups import rcm_parquet as rp
from soba_matchups.cli import main
from soba_matchups.config import load_recipe
from soba_matchups.sar_angles import RCM_FIELDS, add_rcm_angles

# A real RCM footprint (RCM2 SC30MD, ascending, EODMS daily file of 2023-03-20), in the
# catalogue's vertex order; moved onto the synthetic reference cells of conftest below.
SC30 = [(-85.84681223127863, -0.1062082646747617), (-85.57387996357019, -1.454830007114297),
        (-84.43978808011438, -1.21913632291522), (-84.71258374151232, 0.1273147546038893)]
DAY = "2026-06-29"
# A scene over the reference cell at (0.5, 0.5), its repeat under another order (a lower
# product number, but not in the archive), and a scene across the dateline at 10.5 N.
SCENE = "RCM2_OK100_PK200_1_SC50MB_20260629_120000_HH_HV_GRD"
REPEAT = "RCM2_OK101_PK199_1_SC50MB_20260629_120000_HH_HV_GRD"
DATELINE = "RCM1_OK102_PK300_2_SCLNA_20260629_120950_HH_HV_GRD"
PRODUCT = "KNMI_HSCAT_HY2B_25KM"


def moved(ring, lon, lat):
    """Return the ring translated so that its mean vertex sits at (lon, lat)."""
    x, y = np.mean(ring, axis=0)
    return [(a - x + lon, b - y + lat) for a, b in ring]


def wrapped(ring):
    """Return the ring with longitudes in [-180, 180), as EODMS stores a dateline scene."""
    return [((x + 180) % 360 - 180, y) for x, y in ring]


def at(clock):
    """Return a UTC datetime on the synthetic day."""
    return datetime.fromisoformat(f"{DAY}T{clock}").replace(tzinfo=timezone.utc)


def row(title, ring, start, end, direction="Ascending", incidence=35, product_type=None):
    """One EODMS catalogue row; the footprint as WKB like the daily files."""
    return {
        "title": title,
        "productType": product_type or title.rsplit("_", 1)[-1],
        "orbitDirection": direction,
        "acquisitionStartDate": at(start),
        "acquisitionEndDate": at(end),
        "incidenceAngle": incidence,
        "geometry": Polygon(ring).wkb,
    }


def write_day(folder, rows, day=DAY, wkt=False):
    """Write an EODMS daily file (millisecond UTC timestamps; WKB, or WKT text if asked)."""
    folder.mkdir(exist_ok=True)
    geometry = [from_wkb(r["geometry"]).wkt if wkt else r["geometry"] for r in rows]
    table = pa.table(
        {
            "title": [r["title"] for r in rows],
            "productType": [r["productType"] for r in rows],
            "orbitDirection": [r["orbitDirection"] for r in rows],
            "acquisitionStartDate": pa.array(
                [r["acquisitionStartDate"] for r in rows], pa.timestamp("ms", tz="UTC")
            ),
            "acquisitionEndDate": pa.array(
                [r["acquisitionEndDate"] for r in rows], pa.timestamp("ms", tz="UTC")
            ),
            "incidenceAngle": pa.array([r["incidenceAngle"] for r in rows], pa.int64()),
            "geometry": pa.array(geometry, pa.string() if wkt else pa.binary()),
        }
    )
    pq.write_table(table, folder / f"rcm_{day}.parquet")


def catalogue():
    """The synthetic day: the two scenes, the repeat, and rows a GRD run must not keep."""
    return [
        row(SCENE, moved(SC30, 0.5, 0.5), "12:00:00", "12:00:30"),
        row(REPEAT, moved(SC30, 0.5, 0.5), "12:00:00", "12:00:30"),
        row(DATELINE, wrapped(moved(SC30, 180.0, 10.5)), "12:09:50", "12:10:20", "Descending"),
        # Another product type, a placeholder title, another beam and an unreadable title.
        row("RCM2_OK103_PK400_1_SC50MB_20260629_120000_HH_HV_SLC", moved(SC30, 0.5, 0.5),
            "12:00:00", "12:00:30"),
        row("Result 406", moved(SC30, 0.5, 0.5), "12:00:00", "12:00:30", product_type="GRD"),
        row("RCM3_OK104_PK500_1_5M3_20260629_120000_HH_GRD", moved(SC30, 0.5, 0.5),
            "12:00:00", "12:00:30"),
        row("RCM3_OK105_PK600_1_SC50MA_20260629_120000_XX_GRD", moved(SC30, 0.5, 0.5),
            "12:00:00", "12:00:30"),
        # Around the North Pole, and crossing itself: neither is one polygon in lon/lat.
        row("RCM1_OK106_PK700_1_SCLNB_20260629_120000_HH_HV_GRD",
            [(0, 85), (90, 85), (180, 85), (-90, 85)], "12:00:00", "12:00:30"),
        row("RCM1_OK107_PK800_1_SCLNB_20260629_120000_HH_HV_GRD",
            [(0, 0), (1, 1), (1, 0), (0, 1)], "12:00:00", "12:00:30"),
    ]


@pytest.fixture
def rcm(local_recipe):
    """The conftest recipe pointed at the EODMS day above, RCM GRD, with two archive roots of
    which the second holds the first scene."""
    root = local_recipe.parent
    write_day(root / "eodms", catalogue())
    (root / "rcm_a").mkdir()
    (root / "rcm_b" / "rcm-2/sc50mb/2026/180" / SCENE / "imagery").mkdir(parents=True)
    recipe = root / "rcm.toml"
    recipe.write_text(
        local_recipe.read_text()
        .replace('output_dir = "result"', 'output_dir = "rcm_result"')
        .replace('sar_missions = ["S1A"]', 'sar_missions = ["RCM1", "RCM2", "RCM3"]')
        .replace('sar_archive_root = "esa"', 'sar_archive_root = ["rcm_a", "rcm_b"]')
        + 'sar_platform = "rcm"\nproduct_type = "GRD"\nsar_parquet_root = "eodms"\n'
    )
    return recipe


def discover(recipe_path, **changes):
    """Run discovery over the synthetic day for a recipe, with keyword overrides."""
    recipe = load_recipe(recipe_path)
    arguments = {
        "missions": recipe.sar_missions,
        "parquet_root": recipe.sar_parquet_root,
        "archive_roots": recipe.sar_archive_root,
        "product_type": recipe.product_type,
        "beams": recipe.sar_beams,
        **changes,
    }
    return rp.discover_rcm(f"{DAY}T11:00:00Z", f"{DAY}T13:00:00Z", **arguments)


def test_titles_decode_to_beam_polarizations_and_type():
    assert rp.decode_rcm_name(SCENE) == {
        "mode": "SC50MB", "polarization": "HH", "polarizations": "HH+HV",
        "producttype": "GRD", "mission": "RCM2",
    }
    compact = rp.decode_rcm_name("RCM2_OK1_PK2_1_SC30MCPB_20191228_235928_CH_CV_SLC")
    assert compact["polarizations"] == "CH+CV" and compact["producttype"] == "SLC"
    quad = rp.decode_rcm_name("RCM1_OK1_PK2_1_QP12_20230101_000000_HH_HV_VH_VV_SLC")
    assert quad["polarizations"] == "HH+HV+VH+VV" and quad["mode"] == "QP12"
    for name in ["Result 406", "RCM4_OK1_PK2_1_SC50MA_20230101_000000_HH_GRD", None,
                 "RCM1_OK1_PK2_1_SC50MA_20230101_000000_XX_GRD"]:
        with pytest.raises(ValueError):
            rp.decode_rcm_name(name)


def test_rcm_recipe_resolves_every_archive_root_and_reads_every_beam(rcm):
    recipe = load_recipe(rcm)
    assert recipe.sar_platform == "rcm" and recipe.sar_mode is None
    assert recipe.sar_beams is None and recipe.sar_archive_layout is None
    assert recipe.sar_archive_root == (rcm.parent / "rcm_a", rcm.parent / "rcm_b")
    assert recipe.resolved()["sar_archive_root"] == [
        str(rcm.parent / "rcm_a"), str(rcm.parent / "rcm_b")
    ]
    assert recipe.resolved()["sar_missions"] == ["RCM1", "RCM2", "RCM3"]


@pytest.mark.parametrize(
    "change, message",
    [
        (('product_type = "GRD"', 'product_type = "OCN"'), "no RCM L2 OCN"),
        (('product_type = "GRD"', 'product_type = "MLC"'), "GRD or SLC"),
        (('product_type = "GRD"\n', ""), "GRD or SLC"),
        (('sar_parquet_root = "eodms"\n', ""), "needs sar_parquet_root"),
        (('sar_platform = "rcm"', 'sar_platform = "rcm"\nsar_mode = "IW"'), "takes no"),
        (('sar_platform = "rcm"', 'sar_platform = "rcm"\nsar_archive_layout = "mpc"'),
         "takes no"),
        (('"RCM1", "RCM2", "RCM3"', '"RCM1", "S1A"'), "RCM missions"),
        (('sar_platform = "rcm"', 'sar_platform = "rcm"\nsar_beams = []'), "sar_beams"),
        (('sar_platform = "rcm"', 'sar_platform = "radarsat-2"'), "sar_platform must be"),
        (('["rcm_a", "rcm_b"]', '["rcm_a", "missing"]'), "does not exist"),
        (('["rcm_a", "rcm_b"]', '["rcm_a", "rcm_a"]'), "distinct paths"),
    ],
)
def test_rcm_recipe_refuses_what_rcm_does_not_have(rcm, change, message):
    rcm.write_text(rcm.read_text().replace(*change))
    with pytest.raises(ValueError, match=message):
        load_recipe(rcm)


def test_sentinel1_recipe_refuses_rcm_keys_and_missions(local_recipe):
    text = local_recipe.read_text()
    local_recipe.write_text(text + 'sar_beams = ["SC50M*"]\n')
    with pytest.raises(ValueError, match="only for sar_platform 'rcm'"):
        load_recipe(local_recipe)
    local_recipe.write_text(text.replace('["S1A"]', '["S1A", "RCM1"]'))
    with pytest.raises(ValueError, match="Sentinel-1 missions"):
        load_recipe(local_recipe)
    local_recipe.write_text(text.replace('"esa"', '["esa"]'))
    with pytest.raises(ValueError, match="nonempty path"):
        load_recipe(local_recipe)


def test_discovery_keeps_one_product_per_segment_and_lists_what_it_leaves(rcm):
    products, discovery = discover(rcm)
    assert [p["Name"] for p in products] == [SCENE, "RCM3_OK104_PK500_1_5M3_20260629_120000_HH_GRD",
                                             DATELINE]
    # The archived copy is kept although its repeat has the lower product number.
    assert discovery["duplicates_dropped"] == [{"product": REPEAT, "kept": SCENE}]
    assert discovery["source"] == "eodms_daily_parquet"
    skipped = {entry["safe"]: entry["reason"] for entry in discovery["safes_skipped"]}
    assert set(skipped) == {
        "RCM3_OK105_PK600_1_SC50MA_20260629_120000_XX_GRD",
        "RCM1_OK106_PK700_1_SCLNB_20260629_120000_HH_HV_GRD",
        "RCM1_OK107_PK800_1_SCLNB_20260629_120000_HH_HV_GRD",
    }
    assert "encircles a pole" in skipped["RCM1_OK106_PK700_1_SCLNB_20260629_120000_HH_HV_GRD"]
    assert "not one valid polygon" in skipped["RCM1_OK107_PK800_1_SCLNB_20260629_120000_HH_HV_GRD"]
    # Only the first scene is in the archive (second root); the others are listed.
    scene = products[0]["Imagettes"][0]
    assert scene["available"] and scene["href"] == (
        rcm.parent / "rcm_b/rcm-2/sc50mb/2026/180" / SCENE
    ).as_uri()
    assert {e["safe"] for e in discovery["imagettes_unavailable"]} == {
        DATELINE, "RCM3_OK104_PK500_1_5M3_20260629_120000_HH_GRD"
    }
    assert products[0]["ContentDate"] == {
        "Start": f"{DAY}T12:00:00.000000Z", "End": f"{DAY}T12:00:30.000000Z"
    }
    assert products[0]["OrbitDirection"] == "ascending"
    assert products[0]["OrbitDirectionSource"] == "catalogue"
    # The catalogue's incidenceAngle is one value per beam mode, not the scene's: not read.
    assert "NominalIncidence" not in products[0]
    # Found: the products of the run's satellites, type and beams whose title decodes.
    assert discovery["safes_found"] == 6 and discovery["products_selected"] == 3


def test_discovery_narrows_beams_missions_and_types(rcm):
    products, _ = discover(rcm, beams=("SC*",))
    assert [p["Name"] for p in products] == [SCENE, DATELINE]
    products, _ = discover(rcm, missions=("RCM1",))
    assert [p["Name"] for p in products] == [DATELINE]
    products, discovery = discover(rcm, product_type="SLC")
    assert [p["Name"] for p in products] == ["RCM2_OK103_PK400_1_SC50MB_20260629_120000_HH_HV_SLC"]
    assert discovery["duplicates_dropped"] == []
    # Without an archive every product is available and the link is its title; of two repeats
    # the lower product number is kept.
    products, discovery = discover(rcm, archive_roots=None)
    assert all(p["Imagettes"][0]["available"] for p in products)
    assert products[0]["Imagettes"][0]["href"] == REPEAT
    assert discovery["duplicates_dropped"] == [{"product": SCENE, "kept": REPEAT}]
    assert discovery["imagettes_unavailable"] == []


def test_a_dateline_scene_is_split_into_two_pieces_meeting_at_180(rcm):
    products, _ = discover(rcm)
    scene = next(p for p in products if p["Name"] == DATELINE)
    geometry = shape(scene["GeoFootprint"])
    assert geometry.geom_type == "MultiPolygon" and len(geometry.geoms) == 2
    assert geometry.bounds[0] == -180 and geometry.bounds[2] == 180
    # The two pieces add up to the scene; its corners stay continuous across 180.
    corners = Polygon(scene["SceneRing"])
    assert geometry.area == pytest.approx(corners.area)
    assert max(x for x, _ in scene["SceneRing"]) - min(x for x, _ in scene["SceneRing"]) < 5
    # The area centroid, on the dateline (the ring's mean vertex is exactly 180, 10.5).
    lon, lat = scene["Imagettes"][0]["Centre"]
    assert min(abs(lon - 180), abs(lon + 180)) < 1e-3 and lat == pytest.approx(10.5, abs=1e-3)


def test_wkt_footprints_are_read_too(tmp_path):
    write_day(tmp_path / "eodms", catalogue()[:1], wkt=True)
    products, _ = rp.discover_rcm(
        f"{DAY}T11:00:00Z", f"{DAY}T13:00:00Z", ("RCM2",), tmp_path / "eodms"
    )
    assert [p["Name"] for p in products] == [SCENE]


def test_rcm_angles_come_from_the_beam_profile_inside_the_footprint_only():
    from s1_geometry import rcm_footprint

    corners = rp.footprint(Polygon(moved(SC30, 0.5, 0.5)).wkb)[0]
    scene = rcm_footprint(corners, "ascending")
    # The centre, a point a quarter of the swath further from the track (look is east-ish for
    # an ascending pass, the radar looking right), and one far outside.
    step = 0.25 * scene.swath_km / 111.195
    far = (0.5 + step * scene.look[0], 0.5 + step * scene.look[1])
    points = [
        {"ref_lon": 0.5, "ref_lat": 0.5},
        {"ref_lon": far[0], "ref_lat": far[1]},
        {"ref_lon": 10.0, "ref_lat": 0.5},
    ]
    assert add_rcm_angles(SCENE, corners, "SC30MD", points, "ascending") is None
    centre, further, outside = points
    assert set(centre) >= set(RCM_FIELDS)
    # Ascending near the equator, RCM flies a few degrees west of north.
    assert 340 < centre["sar_ground_heading"] < 360
    assert centre["sar_ground_heading"] == pytest.approx(scene.heading_deg, abs=0.01)
    assert centre["sar_ground_heading_uncertainty"] == pytest.approx(0.15)
    assert 15 < centre["sar_incidence_angle"] < further["sar_incidence_angle"] < 60
    assert centre["sar_elevation_angle"] < centre["sar_incidence_angle"]
    assert centre["sar_incidence_angle_uncertainty"] > 0
    assert centre["sar_angles_coarse"] is False
    assert centre["sar_angles_extrapolated"] in (True, False)
    # The SC30MD swath is about 125 km wide: the centre is some 60 km from either range line.
    assert 40e3 < centre["sar_distance_to_along_track_edge"] < 80e3
    assert centre["sar_distance_to_cross_track_edge"] > 0
    assert all(outside[key] is None for key in RCM_FIELDS)


def test_rcm_angles_without_a_profile_or_a_direction():
    corners = rp.footprint(Polygon(moved(SC30, 0.5, 0.5)).wkb)[0]
    point = {"ref_lon": 0.5, "ref_lat": 0.5}
    # A beam without a calibrated profile: the heading and edges stay, incidence is null.
    error = add_rcm_angles(SCENE, corners, "NOBEAM", [point], "ascending")
    assert "beam NOBEAM has no s1-geometry profile" in error
    assert point["sar_ground_heading"] is not None and point["sar_incidence_angle"] is None
    assert point["sar_distance_to_along_track_edge"] is not None
    assert point["sar_angles_extrapolated"] is None
    assert "no pass direction" in add_rcm_angles(SCENE, corners, "SC30MD", [dict(point)], None)
    assert "corners" in add_rcm_angles(SCENE, corners[:3], "SC30MD", [dict(point)], "ascending")


def test_rcm_angles_across_the_dateline():
    corners = rp.footprint(Polygon(wrapped(moved(SC30, 180.0, 10.5))).wkb)[0]
    points = [{"ref_lon": 179.9, "ref_lat": 10.5}, {"ref_lon": -179.9, "ref_lat": 10.5}]
    assert add_rcm_angles(DATELINE, corners, "SCLNA", points, "ascending") is None
    west, east = points
    assert west["sar_incidence_angle"] < east["sar_incidence_angle"]
    assert abs(west["sar_ground_heading"] - east["sar_ground_heading"]) < 0.1


def test_rcm_run_writes_one_item_per_scene_named_after_the_rcm_title(rcm):
    rcm.write_text(rcm.read_text() + 'sar_beams = ["SC*"]\n')
    assert main(["run", "--recipe", str(rcm)]) == 0
    output = rcm.parent / "rcm_result"
    names = sorted(p.name for p in (output / "items").iterdir())
    assert names == sorted([f"{SCENE}__{PRODUCT}.json", f"{DATELINE}__{PRODUCT}.json"])
    item = json.loads((output / "items" / f"{SCENE}__{PRODUCT}.json").read_text())
    props = item["properties"]
    assert props["sarmatchup:sar_platform"] == "rcm-2"
    assert props["sarmatchup:sar_instrument_mode"] == "SC50MB"
    assert props["sarmatchup:sar_product_type"] == "GRD"
    assert props["sarmatchup:polarization"] == "HH+HV"
    assert props["sarmatchup:sar_orbit_direction"] == "ascending"
    assert props["sarmatchup:sar_orbit_direction_source"] == "catalogue"
    assert "sarmatchup:sar_incidence_angle_nominal" not in props
    assert "sarmatchup:imagette_index" not in props
    assert item["assets"]["sar"]["href"].endswith(f"/rcm-2/sc50mb/2026/180/{SCENE}")
    points = [p for group in props["sarmatchup:matchups"] for p in group["points"]]
    # SC50MB has a calibrated s1-geometry profile: every point gets its angles.
    assert points and all(p["sar_incidence_angle"] is not None for p in points)
    assert all(p["sar_ground_heading"] is not None for p in points)
    assert all(p["sar_angles_extrapolated"] in (True, False) for p in points)
    assert all(p["sar_distance_to_along_track_edge"] is not None for p in points)
    # The dateline scene matches the cells on both sides of 180, in both granules.
    dateline = json.loads((output / "items" / f"{DATELINE}__{PRODUCT}.json").read_text())
    assert dateline["geometry"]["type"] == "MultiPolygon"
    assert dateline["properties"]["sarmatchup:n_coloc_points"] == 6
    assert dateline["properties"]["sarmatchup:sar_platform"] == "rcm-1"
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["schema_version"] == 26 and manifest["sar_platform"] == "rcm"
    assert manifest["sar_mode"] is None and manifest["stac_items"] == 2
    assert manifest["discovery"]["duplicates_dropped"] == [{"product": REPEAT, "kept": SCENE}]
    assert manifest["rules"]["imagette_mapping"] == rp.SCENE_MAPPING
    assert manifest["scenes_rejected_geometry"] == [] and manifest["sar_angles"]["errors"] == []
    assert "leave-one-product-out" in manifest["units"]["sar_incidence_angle_uncertainty"]
    assert "sar_angles_extrapolated" in manifest["units"]
    assert manifest["resolved_recipe"]["sar_beams"] == ["SC*"]
