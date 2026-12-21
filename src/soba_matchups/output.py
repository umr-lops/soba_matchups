"""Build STAC Items and atomically publish complete local runs."""

import hashlib
import json
from pathlib import Path
import re
import tempfile

import numpy as np
from shapely.geometry import shape

from soba_matchups import __version__


def file_identity(path):
    """Return a file's resolved path, SHA-256 and size (hashed in 1 MiB blocks)."""
    path = Path(path).resolve()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return {"path": str(path), "sha256": digest.hexdigest(), "bytes": path.stat().st_size}


def platform_of(name):
    """Return the STAC platform of a SAR product name: sentinel-1a (S1A_...), rcm-2 (RCM2_...)
    or radarsat-2 (RS2_...)."""
    if name.startswith("RCM"):
        return "rcm-" + name[3]
    if name.startswith("RS2_"):
        return "radarsat-2"
    return "sentinel-1" + name[2].lower()


def imagette_item(product, imagette, fields, groups, tolerance):
    """Build one STAC Item: an imagette plus its matched reference points, grouped by granule.

    For IW, EW and SM the "imagette" is the whole scene; its measurement file is named only when
    the archive was given and holds it, otherwise the SAR asset links the SAFE.
    """
    assets = {
        "sar": {
            "href": imagette["href"],
            # An OCN file is NetCDF, an SLC imagette a GeoTIFF; a scene whose file the archive
            # does not hold links its SAFE folder or name, with no type.
            **(
                {"type": "application/x-netcdf"}
                if imagette["href"].endswith(".nc")
                else {"type": "image/tiff"}
                if imagette["href"].endswith(".tiff")
                else {}
            ),
            "roles": ["data"],
            # A RADARSAT-2 scene has no file: its asset is the EODMS record, titled as there.
            "title": imagette.get("Title") or imagette["Name"] or product["Name"],
        }
    }
    if "manifest_identity" in product:
        assets["sar_manifest"] = {
            "href": Path(product["manifest_identity"]["path"]).as_uri(),
            "type": "application/xml",
            "roles": ["metadata"],
            "sarmatchup:sha256": product["manifest_identity"]["sha256"],
        }
    start = np.datetime64(imagette["ContentDate"]["Start"].removesuffix("Z"), "ns").astype("int64")
    end = np.datetime64(imagette["ContentDate"]["End"].removesuffix("Z"), "ns").astype("int64")
    # Time offsets are measured from the imagette's mid-acquisition time.
    midpoint = start + (end - start) // 2
    differences = []
    matchups = []
    # One asset and one matchup block per reference granule.
    for i, group in enumerate(groups, 1):
        key = f"reference_{i:03d}"
        name = group["reference_file"]
        assets[key] = {
            "href": Path(group["reference_path"]).as_uri(),
            "type": (
                "application/gzip"
                if name.endswith(".gz")
                else "application/vnd.apache.parquet"
                if name.endswith(".parquet")
                else "application/x-netcdf"
            ),
            "roles": ["data"],
            "title": group["reference_file"],
            "sarmatchup:sha256": group["reference_sha256"],
        }
        points = []
        for point in group["points"]:
            observed = np.datetime64(point["ref_time_utc"].removesuffix("Z"), "ns").astype("int64")
            difference = float((observed - midpoint) / 60e9)
            differences.append(difference)
            points.append({**point, "delta_diff_time_minutes": difference})
        matchups.append(
            {
                "reference_asset": key,
                "reference_file": group["reference_file"],
                "reference_source": group["reference_source"],
                "reference_version": group["reference_version"],
                "reference_resolution": group["reference_resolution"],
                **group.get("group_fields", {}),
                "points": points,
            }
        )
    return {
        "stac_version": "1.0.0",
        "stac_extensions": [],
        "type": "Feature",
        "id": imagette["Id"],
        "geometry": imagette["GeoFootprint"],
        "bbox": list(shape(imagette["GeoFootprint"]).bounds),
        "properties": {
            "datetime": None,
            "start_datetime": imagette["ContentDate"]["Start"],
            "end_datetime": imagette["ContentDate"]["End"],
            "sarmatchup:sar_platform": platform_of(product["Name"]),
            "sarmatchup:sar_instrument_mode": fields["mode"],
            "sarmatchup:sar_product_type": fields["producttype"],
            "sarmatchup:sar_safe": product["Name"],
            "sarmatchup:other_instrument": " + ".join(
                sorted({g["reference_source"] for g in groups})
            ),
            "sarmatchup:other_type": groups[0]["reference_type"],
            "sarmatchup:other_geometry_type": "MultiPoint",
            "sarmatchup:searching_window_hours": tolerance / 60,
            "sarmatchup:lib_version": __version__,
            "sarmatchup:n_coloc_points": len(differences),
            "sarmatchup:delta_diff_time_minutes_min": min(differences),
            "sarmatchup:delta_diff_time_minutes_max": max(differences),
            # The imagette number exists for WV only: an IW, EW or SM Item is the whole scene.
            **(
                {"sarmatchup:imagette_index": imagette["index"]}
                if fields["mode"] == "WV"
                else {}
            ),
            "sarmatchup:measurement_name": imagette["Name"],
            "sarmatchup:polarization": fields["polarizations"],
            # IW, EW and SM scenes: the pass direction the angles rest on, and where it came
            # from ("slice motion" or "catalogue"); a catalogue-only direction is unchecked.
            **(
                {
                    "sarmatchup:sar_orbit_direction": product.get("OrbitDirection"),
                    "sarmatchup:sar_orbit_direction_source": product.get("OrbitDirectionSource"),
                }
                if "OrbitDirectionSource" in product
                else {}
            ),
            # RADARSAT-2 looks right or left: the radar looks 90 degrees clockwise of the
            # heading when right, counter-clockwise when left.
            **({"sarmatchup:sar_look_side": product["LookSide"]} if "LookSide" in product else {}),
            "sarmatchup:matchups": matchups,
        },
        "assets": assets,
        "links": [],
    }


def item_filename(item, product):
    """Return the file stem of an Item: <SAFE name>__IMG<NNN>__<PRODUCT>, or for an IW, EW, SM
    scene (one Item per SAFE) <SAFE name>__<PRODUCT>.

    Example (SAFE name, imagette 4, HY-2B HSCAT at 25 km from KNMI):
    S1B_WV_OCN__2SSV_20200101T011231_20200101T012925_019616_02512F_8F63__IMG004__KNMI_HSCAT_HY2B_25KM
    PRODUCT is the label of the reference product (provider, instrument, platform and
    resolution), taken from REFERENCE_PRODUCTS in config.py.
    """
    props = item["properties"]
    stem = props["sarmatchup:sar_safe"].removesuffix(".SAFE")
    if props["sarmatchup:sar_instrument_mode"] != "WV":
        return f"{stem}__{product}"
    return f"{stem}__IMG{props['sarmatchup:imagette_index']:03d}__{product}"


def publish(output_dir, items, diagnostics, products, manifest):
    """Write a complete run to a temporary directory, validate it, then rename it into place."""
    output_dir = Path(output_dir)
    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError(f"Output already exists; choose a fresh directory: {output_dir}")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".soba-", dir=output_dir.parent) as temp:
        stage = Path(temp) / "result"
        (stage / "items").mkdir(parents=True)
        artifacts, item_ids, point_ids, filenames = [], set(), set(), set()
        for item in items:
            identity = item["id"]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", identity) or identity in item_ids:
                raise ValueError("Unsafe or duplicate STAC Item identity")
            item_ids.add(identity)
            for group in item["properties"]["sarmatchup:matchups"]:
                for point in group["points"]:
                    if point["record_id"] in point_ids:
                        raise ValueError("Conflicting duplicate matchup identities")
                    point_ids.add(point["record_id"])
            filename = item_filename(item, manifest["reference_product"])
            if not re.fullmatch(r"[A-Za-z0-9_-]+", filename) or filename in filenames:
                raise ValueError("Unsafe or duplicate STAC filename")
            filenames.add(filename)
            relative = f"items/{filename}.json"
            target = stage / relative
            # Write, then read back and compare, so a truncated file is never published.
            target.write_text(json.dumps(item, indent=2, allow_nan=False) + "\n")
            if json.loads(target.read_text()) != json.loads(json.dumps(item, allow_nan=False)):
                raise ValueError(f"Failed STAC Item readback: {identity}")
            artifacts.append(relative)
        if (
            len(items) != manifest["stac_items"]
            or len(point_ids) != manifest["matchup_imagette_cell_rows"]
        ):
            raise ValueError("Manifest matchup counts disagree with STAC Items")
        for name, value in [
            ("diagnostics.json", diagnostics),
            ("sar_metadata.json", {"value": products}),
        ]:
            target = stage / name
            target.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
            if json.loads(target.read_text()) != json.loads(json.dumps(value, allow_nan=False)):
                raise ValueError(f"Failed artifact readback: {name}")
            artifacts.append(name)
        manifest["artifacts"] = [
            {**file_identity(stage / name), "path": name} for name in artifacts
        ]
        target = stage / "manifest.json"
        target.write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n")
        if json.loads(target.read_text()) != json.loads(json.dumps(manifest, allow_nan=False)):
            raise ValueError("Manifest readback failed")
        # One local-filesystem rename publishes only a complete run.
        stage.rename(output_dir)
    return manifest
