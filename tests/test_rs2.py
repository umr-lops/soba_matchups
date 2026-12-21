"""RADARSAT-2 scenes from the EODMS daily parquet files: names, recipes, discovery, angles, runs."""

from datetime import datetime, timezone
import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from shapely.geometry import Polygon, shape

from soba_matchups import rs2_parquet as rp
from soba_matchups.cli import main
from soba_matchups.config import load_recipe
from soba_matchups.sar_angles import RS2_FIELDS, RS2_MAX_LAT, add_rcm_angles, add_rs2_angles

# A real RADARSAT-2 footprint (W2, ascending, record 33848863 of the EODMS daily file of
# 2025-09-28), in the catalogue's vertex order; moved onto the synthetic reference cells below.
W2 = [(52.5039807488567, -19.3755799922169), (53.8974862877465, -19.0368729205166),
      (53.5437288644403, -17.7113340296854), (52.1618383326751, -18.0461052188618)]
# A real ScanSAR Wide A footprint (descending, right-looking, record 33851867 of the same file),
# a beam s1-geometry has a calibration for.
SCWA = [(102.0336003450962, -6.809328275645965), (106.674470314944, -7.892502885433641),
        (107.6714611527436, -3.372604802648353), (103.0555839436952, -2.321002270753043)]
DAY = "2026-06-29"
URL = "https://www.eodms-sgdot.nrcan-rncan.gc.ca/wes/rapi/record/Radarsat2RawProducts/"
PRODUCT = "KNMI_HSCAT_HY2B_25KM"
# The scene over the reference cell at (0.5, 0.5), and the name it gets.
SCENE = "RS2_20260629_120000_W2_HH_HV_RAW_100"
DATELINE = "RS2_20260629_120950_SCWA_HH_RAW_300"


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


def row(record, beam, ring, start, end, pols="HH HV", direction="Ascending", look="Right",
        title=None, product_type="RAW", image=None, incidence=39):
    """One EODMS RADARSAT-2 catalogue record; the footprint as WKB like the daily files."""
    return {
        "recordId": str(record),
        "imageId": str(image or record),
        "title": title or f"rsat2_{DAY.replace('-', '')}_N0050E00050",
        "productType": product_type,
        "position": beam,
        "polarization": pols,
        "orbitDirection": direction,
        "lookOrientation": look,
        "segmentQuality": "Good",
        "incidenceAngle": incidence,
        "thisRecordUrl": f"{URL}{record}",
        "acquisitionStartDate": at(start),
        "acquisitionEndDate": at(end),
        "geometry": Polygon(ring).wkb,
    }


def write_day(folder, rows, day=DAY):
    """Write an EODMS RADARSAT-2 daily file (microsecond UTC timestamps, WKB footprints)."""
    folder.mkdir(exist_ok=True)
    columns = {key: [r[key] for r in rows] for key in rows[0]}
    for key in ("acquisitionStartDate", "acquisitionEndDate"):
        columns[key] = pa.array(columns[key], pa.timestamp("us", tz="UTC"))
    columns["geometry"] = pa.array(columns["geometry"], pa.binary())
    pq.write_table(pa.table(columns), folder / f"rs2_{day}.parquet")


def catalogue():
    """The synthetic day: a scene, its repeats, the next frame of its datatake, a dateline scene,
    and records a run must leave out."""
    centre = moved(W2, 0.5, 0.5)
    return [
        row(100, "W2", centre, "12:00:00", "12:00:30", image=9000),
        # The same segment under two higher record ids (one with a slightly different footprint).
        row(150, "W2", centre, "12:00:00", "12:00:30", image=9000),
        row(120, "W2", moved(W2, 0.51, 0.5), "12:00:00", "12:00:30", image=9000),
        # The next frame of the datatake, overlapping the first by 5 seconds.
        row(200, "W2", centre, "12:00:25", "12:00:55", image=9000),
        row(300, "SCWA", wrapped(moved(W2, 180.0, 10.5)), "12:09:50", "12:10:20", pols="HH",
            direction="Descending", look="Left"),
        # Another beam, an unreadable polarization, a footprint around the pole, another type.
        row(400, "F0W1", centre, "12:00:00", "12:00:30", pols="VV"),
        row(500, "W2", centre, "12:00:00", "12:00:30", pols="XX"),
        row(600, "W2", [(0, 85), (90, 85), (180, 85), (-90, 85)], "12:00:00", "12:00:30"),
        row(700, "W2", centre, "12:00:00", "12:00:30", product_type="SGF"),
    ]


def product_xml(folder, image, pols, first, last, kind="SGF"):
    """Write an archive product folder with the product.xml fields the pairing reads (the
    zero-Doppler lines in descending order, as an ascending SGF product has them)."""
    folder.mkdir(parents=True)
    (folder / "product.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<product xmlns="http://www.rsi.ca/rs2/prod/xml/schemas">\n'
        f"  <imageId>{image}</imageId>\n  <polarizations>{pols}</polarizations>\n"
        f"  <productType>{kind}</productType>\n"
        f"  <zeroDopplerTimeFirstLine>{DAY}T{last}.500000Z</zeroDopplerTimeFirstLine>\n"
        f"  <zeroDopplerTimeLastLine>{DAY}T{first}.100000Z</zeroDopplerTimeLastLine>\n"
        "</product>\n"
    )


FIRST = "RS2_OK10_PK20_DK30_W2_20260629_120000_HH_HV_SGF"
PLACEHOLDER = "RS2_OK99999_PK999999_DK999999_XXXX_20260629_120000_HH_HV_SGF"
NEXT = "RS2_OK10_PK21_DK31_W2_20260629_120025_HH_HV_SGF"


def archive(root):
    """An archive day: the first frame (and a placeholder copy), the next frame, a product of an
    acquisition the catalogue lacks, and a folder without product.xml."""
    day = root / "HH_HV" / "2026" / "180"
    product_xml(day / FIRST, 9000, "HH HV", "12:00:00", "12:00:29")
    product_xml(day / PLACEHOLDER, 9000, "HH HV", "12:00:00", "12:00:29")
    product_xml(day / NEXT, 9000, "HH HV", "12:00:25", "12:00:55")
    product_xml(day / "RS2_OK10_PK22_DK32_SCWA_20260629_130000_HH_HV_SGF", 777, "HH HV",
                "13:00:00", "13:01:00")
    (day / "RS2_OK10_PK23_DK33_SCWA_20260629_140000_HH_HV_SGF").mkdir()
    return root


@pytest.fixture
def rs2(local_recipe):
    """The conftest recipe pointed at the EODMS RADARSAT-2 day above (no archive)."""
    root = local_recipe.parent
    write_day(root / "eodms_rs2", catalogue())
    archive(root / "rs2_archive")
    recipe = root / "rs2.toml"
    recipe.write_text(
        local_recipe.read_text()
        .replace('output_dir = "result"', 'output_dir = "rs2_result"')
        .replace('sar_missions = ["S1A"]', 'sar_missions = ["RS2"]')
        .replace('sar_archive_root = "esa"\n', "")
        + 'sar_platform = "rs2"\nsar_parquet_root = "eodms_rs2"\n'
    )
    return recipe


def discover(recipe_path, **changes):
    """Run discovery over the synthetic day for a recipe, with keyword overrides."""
    recipe = load_recipe(recipe_path)
    arguments = {
        "missions": recipe.sar_missions,
        "parquet_root": recipe.sar_parquet_root,
        "product_type": recipe.product_type,
        "beams": recipe.sar_beams,
        **changes,
    }
    return rp.discover_rs2(f"{DAY}T11:00:00Z", f"{DAY}T13:00:00Z", **arguments)


def test_scene_names_carry_the_beam_polarizations_and_the_record_id():
    assert rp.scene_name(row(100, "W2", W2, "12:00:00", "12:00:30")) == SCENE
    quad = row(7, "FQ20", W2, "12:00:00", "12:00:30", pols="HH VV HV VH")
    assert rp.scene_name(quad) == "RS2_20260629_120000_FQ20_HH_VV_HV_VH_RAW_7"
    assert rp.decode_rs2_name(SCENE) == {
        "mode": "W2", "polarization": "HH", "polarizations": "HH+HV",
        "producttype": "RAW", "mission": "RS2",
    }
    for bad in [
        row(7, "W2", W2, "12:00:00", "12:00:30", pols="XX"),
        row(7, "W2", W2, "12:00:00", "12:00:30", pols=""),
        row(7, "w 2", W2, "12:00:00", "12:00:30"),
        {**row(7, "W2", W2, "12:00:00", "12:00:30"), "recordId": None},
    ]:
        with pytest.raises(ValueError):
            rp.scene_name(bad)
    for name in ["rsat2_20250928_N8145E11864", "RS2_20260629_120000_W2_HH_SGF_1", None]:
        with pytest.raises(ValueError):
            rp.decode_rs2_name(name)


def test_rs2_recipe_reads_the_raw_catalogue_every_beam_and_no_archive(rs2):
    recipe = load_recipe(rs2)
    assert recipe.sar_platform == "rs2" and recipe.sar_mode is None
    assert recipe.product_type == "RAW" and recipe.sar_archive_root is None
    assert recipe.sar_beams is None and recipe.sar_archive_layout is None
    assert recipe.resolved()["sar_missions"] == ["RS2"]
    rs2.write_text(rs2.read_text() + 'product_type = "RAW"\nsar_beams = ["W*", "SC*"]\n')
    assert load_recipe(rs2).sar_beams == ("W*", "SC*")


@pytest.mark.parametrize(
    "change, message",
    [
        (('sar_platform = "rs2"', 'sar_platform = "rs2"\nproduct_type = "GRD"'), "RAW"),
        (('sar_parquet_root = "eodms_rs2"\n', ""), "sar_parquet_root"),
        (('sar_platform = "rs2"', 'sar_platform = "rs2"\nsar_mode = "IW"'), "takes no"),
        (('sar_platform = "rs2"', 'sar_platform = "rs2"\nsar_archive_root = ["a", "a"]'),
         "distinct paths"),
        (('sar_platform = "rs2"', 'sar_platform = "rs2"\nsar_archive_root = "missing"'),
         "does not exist"),
        (('["RS2"]', '["RCM1"]'), "RADARSAT-2 missions"),
        (('sar_platform = "rs2"', 'sar_platform = "rs2"\nsar_beams = []'), "sar_beams"),
    ],
)
def test_rs2_recipe_refuses_what_rs2_does_not_have(rs2, change, message):
    rs2.write_text(rs2.read_text().replace(*change))
    with pytest.raises(ValueError, match=message):
        load_recipe(rs2)


def test_discovery_keeps_one_record_per_segment_and_lists_what_it_leaves(rs2):
    products, discovery = discover(rs2)
    # In time order, then by name.
    assert [p["Name"] for p in products] == [
        "RS2_20260629_120000_F0W1_VV_RAW_400",
        SCENE,
        "RS2_20260629_120025_W2_HH_HV_RAW_200",
        DATELINE,
    ]
    # Of one segment the lowest record id is kept, whatever its footprint.
    assert discovery["duplicates_dropped"] == [
        {"product": "RS2_20260629_120000_W2_HH_HV_RAW_120", "kept": SCENE},
        {"product": "RS2_20260629_120000_W2_HH_HV_RAW_150", "kept": SCENE},
    ]
    assert discovery["source"] == "eodms_rs2_daily_parquet"
    assert discovery["sar_archive_root"] is None and discovery["imagettes_unavailable"] == []
    skipped = {entry["safe"]: entry["reason"] for entry in discovery["safes_skipped"]}
    assert len(skipped) == 2
    assert any("polarization" in reason for reason in skipped.values())
    assert "encircles a pole" in skipped["RS2_20260629_120000_W2_HH_HV_RAW_600"]
    scene = products[1]
    assert scene["ContentDate"] == {
        "Start": f"{DAY}T12:00:00.000000Z", "End": f"{DAY}T12:00:30.000000Z"
    }
    assert scene["OrbitDirection"] == "ascending" and scene["LookSide"] == "right"
    assert scene["EodmsRecordId"] == "100" and scene["EodmsTitle"].startswith("rsat2_")
    imagette = scene["Imagettes"][0]
    assert imagette["href"] == f"{URL}100" and imagette["available"]
    assert imagette["Name"] is None and imagette["Title"] == scene["EodmsTitle"]
    assert products[-1]["LookSide"] == "left"
    # The catalogue's incidenceAngle, the anchor of a beam s1-geometry has no calibration for.
    assert scene["CatalogueIncidence"] == 39.0
    # Found: the RAW records whose name could be built (the other type is not counted).
    assert discovery["safes_found"] == 7 and discovery["products_selected"] == 4


def test_the_archive_links_each_record_to_the_product_overlapping_it_longest(rs2):
    root = rs2.parent / "rs2_archive"
    day = root / "HH_HV/2026/180"
    products, discovery = discover(rs2, archive_roots=(root,))
    by_name = {p["Name"]: p for p in products}
    first = by_name[SCENE]
    # The first frame and its placeholder copy overlap the record equally: the real order first.
    folders = [a["folder"] for a in first["ArchiveProducts"]]
    assert folders == [str(day / FIRST), str(day / PLACEHOLDER)]
    assert first["ArchiveProducts"][0]["product_type"] == "SGF"
    assert first["ArchiveProducts"][0]["overlap_seconds"] == pytest.approx(29.4)
    scene = first["Imagettes"][0]
    assert scene["available"] and scene["Title"] == FIRST
    assert scene["href"] == (day / FIRST).as_uri()
    # The next frame overlaps the first record by 5 seconds too, but belongs to its own.
    following = by_name["RS2_20260629_120025_W2_HH_HV_RAW_200"]
    assert [a["folder"] for a in following["ArchiveProducts"]] == [str(day / NEXT)]
    # The others are matched with their EODMS record and listed.
    assert {e["safe"] for e in discovery["imagettes_unavailable"]} == {
        "RS2_20260629_120000_F0W1_VV_RAW_400", DATELINE
    }
    assert by_name[DATELINE]["Imagettes"][0]["href"] == f"{URL}300"
    assert not by_name[DATELINE]["Imagettes"][0]["available"]
    assert discovery["archive_products_unreadable"] == [
        str(day / "RS2_OK10_PK23_DK33_SCWA_20260629_140000_HH_HV_SGF")
    ]
    assert discovery["sar_archive_root"] == [str(root)]
    # Of the repeats of the first segment, the archived one (also the lowest id) is kept.
    assert [d["kept"] for d in discovery["duplicates_dropped"]] == [SCENE, SCENE]


def test_a_product_belongs_to_its_record_even_when_that_record_is_outside_the_run(rs2):
    root = rs2.parent / "rs2_archive"
    # A window that selects the second frame but not the first, whose product overlaps both.
    products, _ = rp.discover_rs2(
        f"{DAY}T12:00:31Z", f"{DAY}T12:00:50Z", ("RS2",), rs2.parent / "eodms_rs2", (root,)
    )
    following = next(p for p in products if p["Name"].endswith("_200"))
    assert [Path(a["folder"]).name for a in following["ArchiveProducts"]] == [NEXT]


def test_discovery_narrows_beams_and_reads_only_rs2_raw(rs2):
    products, _ = discover(rs2, beams=("SC*",))
    assert [p["Name"] for p in products] == [DATELINE]
    for change in ({"missions": ("RCM1",)}, {"product_type": "GRD"}):
        with pytest.raises(ValueError, match="RS2 RAW"):
            discover(rs2, **change)


def test_a_dateline_scene_is_split_into_two_pieces_meeting_at_180(rs2):
    products, _ = discover(rs2)
    scene = next(p for p in products if p["Name"] == DATELINE)
    geometry = shape(scene["GeoFootprint"])
    assert geometry.geom_type == "MultiPolygon" and len(geometry.geoms) == 2
    assert geometry.bounds[0] == -180 and geometry.bounds[2] == 180
    assert geometry.area == pytest.approx(Polygon(scene["SceneRing"]).area)


def across(ring, fraction, lat_shift=0.0):
    """Return a (lon, lat) point at a fraction of the way from the middle of the last edge to
    that of the second, the two along-track edges of these footprints."""
    (a, b, c, d) = np.array(ring)
    near, far = (d + a) / 2, (b + c) / 2
    lon, lat = near + fraction * (far - near)
    return {"ref_lon": float(lon), "ref_lat": float(lat + lat_shift)}


def test_rs2_angles_of_a_calibrated_beam():
    ring = moved(SCWA, 0.5, 0.5)
    corners = rp.footprint(Polygon(ring).wkb)[0]
    points = [across(ring, 0.1), across(ring, 0.5), across(ring, 0.9)]
    points.append({"ref_lon": 20.0, "ref_lat": 0.0})
    assert add_rs2_angles(SCENE, corners, "SCWA", points, "descending", "right", 49.0) is None
    first, centre, last, outside = points
    assert set(centre) >= set(RS2_FIELDS)
    # Descending near the equator, RADARSAT-2 flies a few degrees west of south.
    assert 180 < centre["sar_ground_heading"] < 200
    assert centre["sar_ground_heading_uncertainty"] == 0.15
    assert centre["sar_distance_to_along_track_edge"] > 0
    assert centre["sar_distance_to_cross_track_edge"] > 0
    # ScanSAR Wide spans about 20 to 49 degrees of incidence; the anchor is the beam's own.
    incidences = [p["sar_incidence_angle"] for p in (first, centre, last)]
    assert 18 < min(incidences) < 30 and 40 < max(incidences) < 50
    assert centre["sar_elevation_angle"] < centre["sar_incidence_angle"]
    assert centre["sar_angles_anchor"] == "beam" and centre["sar_angles_extrapolated"] is False
    assert centre["sar_angles_coarse"] is False
    assert 0 < centre["sar_incidence_angle_uncertainty"] < 0.2
    assert all(outside[key] is None for key in RS2_FIELDS)
    # The look side says which range line is near: looking left reverses the profile.
    swapped = [across(ring, 0.1), across(ring, 0.9)]
    add_rs2_angles(SCENE, corners, "SCWA", swapped, "descending", "left", 49.0)
    assert (swapped[0]["sar_incidence_angle"] > swapped[1]["sar_incidence_angle"]) != (
        incidences[0] > incidences[2]
    )


def test_rs2_angles_of_another_beam_are_anchored_on_the_catalogue():
    ring = moved(W2, 0.5, 0.5)
    corners = rp.footprint(Polygon(ring).wkb)[0]
    point = across(ring, 0.5)
    assert add_rs2_angles(SCENE, corners, "W2", [point], "ascending", "right", 39.0) is None
    assert 340 < point["sar_ground_heading"] < 360
    # Below the far edge the catalogue gives (39 + 0.55), flagged as an estimate.
    assert 30 < point["sar_incidence_angle"] < 39.55
    assert point["sar_angles_anchor"] == "catalogue" and point["sar_angles_extrapolated"]
    assert point["sar_incidence_angle_uncertainty"] == 0.3
    # Without the catalogue value: the heading and edges, and a warning.
    point = across(ring, 0.5)
    error = add_rs2_angles(SCENE, corners, "W2", [point], "ascending", "right", None)
    assert "no s1-geometry calibration" in error
    assert point["sar_ground_heading"] is not None and point["sar_incidence_angle"] is None
    assert point["sar_distance_to_along_track_edge"] is not None
    # Without the look side, near and far range cannot be told apart.
    point = across(ring, 0.5)
    error = add_rs2_angles(SCENE, corners, "W2", [point], "ascending", None, 39.0)
    assert "no look side" in error
    assert point["sar_ground_heading"] is not None and point["sar_incidence_angle"] is None


def test_rs2_heading_uncertainty_only_where_it_was_validated():
    ring = moved(SCWA, 0.5, 65.0)
    corners = rp.footprint(Polygon(ring).wkb)[0]
    point = across(ring, 0.5)
    add_rs2_angles(SCENE, corners, "SCWA", [point], "descending", "right", 49.0)
    assert point["sar_ground_heading"] is not None
    assert point["sar_ground_heading_uncertainty"] is None


def test_rs2_angles_stop_short_of_the_turning_latitude():
    lat = RS2_MAX_LAT + 0.5
    corners = rp.footprint(Polygon(moved(W2, 0.5, lat)).wkb)[0]
    point = {"ref_lon": 0.5, "ref_lat": lat}
    error = add_rs2_angles(SCENE, corners, "W2", [point], "ascending", "right", 39.0)
    assert "beyond 80 degrees of latitude" in error
    assert all(point[key] is None for key in RS2_FIELDS)
    # RCM keeps its own rules there.
    point = {"ref_lon": 0.5, "ref_lat": lat}
    add_rcm_angles(SCENE, corners, "SC30MD", [point], "ascending")
    assert point["sar_ground_heading"] is not None


def test_rs2_run_writes_one_item_per_scene_named_after_the_record(rs2):
    rs2.write_text(rs2.read_text() + 'sar_archive_root = "rs2_archive"\n')
    assert main(["run", "--recipe", str(rs2)]) == 0
    output = rs2.parent / "rs2_result"
    names = sorted(p.name for p in (output / "items").iterdir())
    # The two W2 cuts and the F0W1 scene cover the cell at (0.5, 0.5); the dateline one its own.
    assert names == sorted(
        f"{name}__{PRODUCT}.json"
        for name in [SCENE, "RS2_20260629_120025_W2_HH_HV_RAW_200",
                     "RS2_20260629_120000_F0W1_VV_RAW_400", DATELINE]
    )
    item = json.loads((output / "items" / f"{SCENE}__{PRODUCT}.json").read_text())
    props = item["properties"]
    assert props["sarmatchup:sar_platform"] == "radarsat-2"
    assert props["sarmatchup:sar_instrument_mode"] == "W2"
    assert props["sarmatchup:sar_product_type"] == "RAW"
    assert props["sarmatchup:polarization"] == "HH+HV"
    assert props["sarmatchup:sar_orbit_direction"] == "ascending"
    assert props["sarmatchup:sar_orbit_direction_source"] == "catalogue"
    assert props["sarmatchup:sar_look_side"] == "right"
    assert props["sarmatchup:measurement_name"] is None
    assert "sarmatchup:imagette_index" not in props
    # The archive product processed from the acquisition; the F0W1 scene has none.
    assert item["assets"]["sar"]["href"] == (
        rs2.parent / "rs2_archive/HH_HV/2026/180" / FIRST
    ).as_uri()
    assert item["assets"]["sar"]["title"] == FIRST
    other = json.loads(
        (output / "items" / f"RS2_20260629_120000_F0W1_VV_RAW_400__{PRODUCT}.json").read_text()
    )
    assert other["assets"]["sar"]["href"] == f"{URL}400"
    assert other["assets"]["sar"]["title"].startswith("rsat2_")
    points = [p for group in props["sarmatchup:matchups"] for p in group["points"]]
    assert points and all(p["sar_ground_heading"] is not None for p in points)
    # W2 has no s1-geometry calibration: its incidence is anchored on the catalogue's.
    assert all(p["sar_incidence_angle"] is not None for p in points)
    assert {p["sar_angles_anchor"] for p in points} == {"catalogue"}
    dateline = json.loads((output / "items" / f"{DATELINE}__{PRODUCT}.json").read_text())
    assert dateline["geometry"]["type"] == "MultiPolygon"
    assert dateline["properties"]["sarmatchup:sar_look_side"] == "left"
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["schema_version"] == 28 and manifest["sar_platform"] == "rs2"
    assert manifest["sar_mode"] is None and manifest["stac_items"] == 4
    assert manifest["rules"]["imagette_mapping"] == rp.SCENE_MAPPING
    assert manifest["sar_angles"]["errors"] == [] and manifest["imagettes_unavailable"] == 2
    assert "sar_angles_anchor" in manifest["units"]
    assert any("RAW acquisitions" in text for text in manifest["limitations"])
    assert manifest["resolved_recipe"]["product_type"] == "RAW"
