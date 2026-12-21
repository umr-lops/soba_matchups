"""SAR incidence, elevation and ground heading of matched points, from the s1-geometry library.

The library works from the product footprint alone and needs no orbit file: for WV one ring per
imagette, in time order; for an IW, EW or SM scene its four corners; for an RCM or RADARSAT-2
scene its four corners, pass direction and beam (and, for RADARSAT-2, its look side). A product
it cannot handle never stops a run: its points get null angles and the product is named in the
manifest.
"""

import logging
import re

import numpy as np
from shapely.geometry import Point, Polygon

logger = logging.getLogger(__name__)

# Point fields written to the Items, with their units.
FIELDS = {
    "sar_incidence_angle": "degrees, from the local vertical",
    "sar_elevation_angle": "degrees, off-nadir angle at the satellite (ESA OCN convention)",
    "sar_ground_heading": "degrees clockwise from north",
    "sar_ground_heading_uncertainty": (
        "degrees: WV, p95 of the s1-geometry WV heading error; IW/EW/SM, the library's"
        " latitude-dependent uncertainty of its IW heading model"
    ),
}
# IW, EW and SM points also give their distance to the scene's edges: to the nearer range line
# (near or far, along the flight) and to the nearer of the first and last lines (across it).
SCENE_FIELDS = {
    **FIELDS,
    "sar_distance_to_along_track_edge": (
        "m, great-circle distance to the nearer along-track edge (near or far range line)"
    ),
    "sar_distance_to_cross_track_edge": (
        "m, great-circle distance to the nearer cross-track edge (first or last line)"
    ),
    "sar_incidence_angle_uncertainty": (
        "degrees: s1-geometry's empirical 1-sigma-like uncertainty of sar_incidence_angle (68th"
        " percentile of the difference to ESA L2 OCN angles, by latitude band, beyond the far"
        " range line, coarse estimate)"
    ),
    "sar_elevation_angle_uncertainty": (
        "degrees: s1-geometry's empirical 1-sigma-like uncertainty of sar_elevation_angle"
    ),
    "sar_angles_coarse": (
        "true when incidence and elevation are s1-geometry's coarse estimate: the footprint"
        " width is just outside the orbit-altitude band and the satellite distance is clamped to"
        " it (about 0.06 degree of incidence per km); false for a regular estimate; null without"
        " angles"
    ),
}
EARTH_RADIUS_M = 6371008.8
# WV points also say which subswath the imagette is on; IW, EW and SM points do not carry the
# field (their incidence and elevation angles place them across the swath).
WV_FIELDS = {**FIELDS, "sar_wv_subswath": "WV subswath of the imagette, 1 or 2"}
# RCM points also say when their incidence and elevation come from a beam profile used more than
# 10 degrees of latitude outside the products it was calibrated on.
RCM_FIELDS = {
    **SCENE_FIELDS,
    "sar_angles_extrapolated": (
        "RCM only: true when the point lies more than 10 degrees of latitude outside the"
        " calibration data of its beam's s1-geometry profile, false otherwise; null without"
        " incidence"
    ),
}
# RADARSAT-2 points also say what fixed their incidence and elevation: the beam's s1-geometry
# calibration, or the catalogue's incidenceAngle for a beam without one.
RS2_FIELDS = {
    **RCM_FIELDS,
    "sar_angles_anchor": (
        "RADARSAT-2 only: 'beam' when incidence and elevation come from the beam's s1-geometry"
        " calibration, 'catalogue' when they are anchored on the catalogue's incidenceAngle (a"
        " beam without calibration; an estimate, flagged extrapolated); null without incidence"
    ),
}
# RADARSAT-2 footprints reaching beyond this latitude (degrees) get no angles. s1-geometry's RS2
# model tells the along-track edges from the across-track ones by the circular-orbit azimuth,
# which stops being defined at the orbit's turning latitude (81.4 degrees for RADARSAT-2):
# against the direction of consecutive scenes of one datatake it picks the wrong pair on under
# 1% of footprints up to 80 degrees, 3% at 80-81 and 42-73% beyond, while the right picks agree
# to 0.1 degree (median).
RS2_MAX_LAT = 80.0
# The model fits the track on the two subswath chains, so it needs two imagettes of each.
MIN_IMAGETTES = 4
# Largest relative difference between the swath width the library measured and the scene's own
# across-track width: beyond it the library measured across the wrong pair of edges.
SWATH_WIDTH_TOLERANCE = 0.10
_SUBSWATH = re.compile(r"-wv(\d)-")


def subswath_of(name):
    """Return the WV subswath (1 or 2) named in a measurement file name, or None."""
    match = _SUBSWATH.search(name or "")
    return int(match[1]) if match else None


def footprint_from_frames(frames):
    """Return the GeoJSON MultiPolygon of the imagette rings, in the order of the frames.

    A frame cut at the dateline is a MultiPolygon; its pieces stay next to each other, which
    is how the library re-joins them.
    """
    rings = []
    for frame in frames:
        pieces = frame["coordinates"] if frame["type"] == "MultiPolygon" else [frame["coordinates"]]
        rings.extend([piece[0]] for piece in pieces)
    return {"type": "MultiPolygon", "coordinates": rings}


def _report(name, text, warning=False):
    """Log why a product has no angles, as a warning when that is expected, and return the text."""
    (logger.warning if warning else logger.error)("SAR angles unavailable for %s: %s", name, text)
    return text


def _finite(value):
    """Return a float, or None when the value is not finite."""
    return float(value) if np.isfinite(value) else None


def add_angles(name, footprint, points, expected=None):
    """Write the SAR angle fields on each point in place; return the problem text, or None.

    footprint is the product footprint with the rings in time order. expected, when given, has
    one (imagette number, subswath or None) per point. A point outside the footprint, or whose
    imagette number or subswath disagrees with the model, gets null. A product the library
    cannot handle leaves null on all its points.
    """
    for point in points:
        point.update({key: None for key in WV_FIELDS})
    if not points:
        return None
    if footprint is None:
        return _report(name, "no footprint for this product")
    try:
        from s1_geometry import estimate_wv_angles
        from s1_geometry.footprint import as_multipolygon, merge_antimeridian_splits
        from s1_geometry.wv import WV_HEADING_UNCERTAINTY_DEG

        rings = len(merge_antimeridian_splits(as_multipolygon(footprint)))
        if rings < MIN_IMAGETTES:
            # The end of a datatake leaves short products; this is normal.
            text = f"only {rings} imagette rings in the footprint, the model needs {MIN_IMAGETTES}"
            return _report(name, text, warning=True)
        angles = estimate_wv_angles(
            footprint,
            None,
            [p["ref_lon"] for p in points],
            [p["ref_lat"] for p in points],
            on_outside="nan",
        )
    except Exception as exc:  # the library raises ValueError; any failure leaves null
        return _report(name, f"{type(exc).__name__}: {exc}")
    disagree = 0
    for k, point in enumerate(points):
        if not np.isfinite(angles.incidence_deg[k]):
            continue
        # Free check: the model must place the point on the imagette it was matched to.
        if expected is not None:
            index, subswath = expected[k]
            if int(angles.ring_index[k]) != index - 1 or (
                subswath is not None and int(angles.subswath[k]) != subswath
            ):
                disagree += 1
                continue
        point["sar_incidence_angle"] = _finite(angles.incidence_deg[k])
        point["sar_elevation_angle"] = _finite(angles.elevation_deg[k])
        point["sar_ground_heading"] = _finite(angles.heading_deg[k])
        if point["sar_ground_heading"] is not None:
            point["sar_ground_heading_uncertainty"] = WV_HEADING_UNCERTAINTY_DEG
        point["sar_wv_subswath"] = int(angles.subswath[k])
    if disagree:
        text = f"{disagree} points whose imagette number or subswath disagree with the model"
        return _report(name, text + "; their angles are null")
    return None


def _signed_area(ring):
    """Shoelace area of a ring of (lon, lat); positive when counter-clockwise."""
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1])) / 2


def _corners_by_role(corners, direction, bearing=None):
    """Return the four corners as (last-near, first-near, first-far, last-far) for a pass.

    The range lines (near and far, along the flight) are the pair of opposite edges most
    parallel to the flight, whose bearing is s1-geometry's heading for this pass direction at
    the footprint's mean latitude, unless bearing (degrees) gives it. The bearing only has to
    be within 45 degrees, which keeps the roles right near the turning latitude, where the
    heading model is extrapolated. Near range is the range line on the left, the radar looking
    right of the flight; first and last follow the flight. Positions are taken on a plane
    tangent at the footprint's centre.
    """
    lat0 = float(np.mean([y for _, y in corners]))
    lon0 = float(np.mean([x for x, _ in corners]))
    if bearing is None:
        from s1_geometry import heading_from_lat

        bearing = heading_from_lat(lat0, direction)
    bearing = np.radians(bearing)
    flight = np.array([np.sin(bearing), np.cos(bearing)])
    right = np.array([np.cos(bearing), -np.sin(bearing)])
    # Local east/north in km, each vertex scaled by the cosine of its own latitude.
    xy = np.array(
        [[(x - lon0) * np.cos(np.radians(y)) * 111.195, (y - lat0) * 111.195] for x, y in corners]
    )
    ring = list(range(4)) if _signed_area(corners) > 0 else [0, 3, 2, 1]

    def parallel(edges):
        return sum(
            abs(np.dot(xy[j] - xy[i], flight)) / (np.linalg.norm(xy[j] - xy[i]) or 1)
            for i, j in edges
        )

    pairs = [
        [(ring[k], ring[(k + 1) % 4]) for k in (0, 2)],
        [(ring[k], ring[(k + 1) % 4]) for k in (1, 3)],
    ]
    lines = max(pairs, key=parallel)
    near_line, far_line = sorted(lines, key=lambda edge: np.dot(xy[list(edge)].mean(axis=0), right))
    first_near, last_near = sorted(near_line, key=lambda i: np.dot(xy[i], flight))
    first_far, last_far = sorted(far_line, key=lambda i: np.dot(xy[i], flight))
    return [list(corners[i]) for i in (last_near, first_near, first_far, last_far)]


def _km(a, b):
    """Great-circle distance in km between two (lon, lat) points."""
    p = np.pi / 180
    h = (
        np.sin((b[1] - a[1]) * p / 2) ** 2
        + np.cos(a[1] * p) * np.cos(b[1] * p) * np.sin((b[0] - a[0]) * p / 2) ** 2
    )
    return float(12742.0 * np.arcsin(np.sqrt(h)))


def across_track_km(ring):
    """Distance in km between the middles of the near and far range lines of a library ring."""
    last_near, first_near, first_far, last_far = ring
    near = [(last_near[0] + first_near[0]) / 2, (last_near[1] + first_near[1]) / 2]
    far = [(first_far[0] + last_far[0]) / 2, (first_far[1] + last_far[1]) / 2]
    return _km(near, far)


def library_ring(corners, direction):
    """Return four corners in the order s1-geometry reads best: last-near, first-near,
    first-far, last-far (counter-clockwise, the first edge along the near range line against
    the flight).

    It is the library's "standard" order. The catalogue's own order is not reliable for this:
    on S1A/S1B it equals this order for a descending pass and is one corner off for an
    ascending one (which the library misreads on about a quarter of ascending EW footprints),
    and S1C footprints use yet another order. Built from the corners' positions, it does not
    depend on the catalogue's order, nor on a footprint having been cut at the dateline. With
    it the library read the given direction on every S1B IW and EW scene of January 2021 and
    on 72 of 80 SM scenes.
    """
    return _corners_by_role(corners, direction)


# Smallest difference (degrees) between the footprint's fit to the ascending and to the
# descending track bearing for its tilt to tell the pass direction (footprint_tilt_direction).
TILT_MARGIN_DEGREES = 5.0


def footprint_tilt_direction(corners):
    """Return the pass direction the footprint's tilt gives, and its margin in degrees.

    The range lines follow the ground track, whose bearing (s1-geometry's heading at the
    footprint's mean latitude) leans one way on an ascending pass and the other way on a
    descending one, about 24 degrees apart at low latitude and less towards the turning
    latitude. The direction is the one whose bearing (modulo 180) an edge of the footprint
    follows best; the margin is how much better. Checked against the slice motion (IW and EW,
    S1A/S1C/S1D, April 2025 and November 2026): with a margin of TILT_MARGIN_DEGREES or more it
    gave the same direction on 99.6% of IW products and 95% of EW ones.
    """
    from s1_geometry import heading_from_lat

    lat0 = float(np.mean([y for _, y in corners]))
    lon0 = float(np.mean([x for x, _ in corners]))
    xy = [((x - lon0) * np.cos(np.radians(y)), y - lat0) for x, y in corners]
    bearings = [
        np.degrees(np.arctan2(xy[(k + 1) % 4][0] - xy[k][0], xy[(k + 1) % 4][1] - xy[k][1])) % 180
        for k in range(4)
    ]
    misfit = {}
    for direction in ("ascending", "descending"):
        track = heading_from_lat(lat0, direction) % 180
        misfit[direction] = min(min(abs(b - track), 180 - abs(b - track)) for b in bearings)
    best = min(misfit, key=misfit.get)
    return best, abs(misfit["ascending"] - misfit["descending"])


def scene_geometry_problem(corners, orbit_direction, turning=False, source=None):
    """Return why a scene's along-track and cross-track edges cannot be told apart, or None.

    They can when the footprint has four corners, the pass direction is known, the slice is not
    at the turning latitude (turning: neighbouring slices of its datatake give no direction),
    and s1-geometry reads the pass direction from the corners put in its order for that
    direction (library_ring). A direction from the catalogue alone (source "catalogue": a lone
    slice) must also be the one the footprint's tilt gives clearly (footprint_tilt_direction).
    A scene with a problem is rejected: no Item.
    """
    if turning:
        return "turning latitude: the neighbouring slices give no pass direction"
    if not corners or len(corners) != 4:
        return f"the footprint has {len(corners or [])} corners, not 4"
    if orbit_direction is None:
        return "no pass direction (no neighbouring slice and none in the catalogue)"
    if source == "catalogue":
        tilted, margin = footprint_tilt_direction(corners)
        if margin < TILT_MARGIN_DEGREES:
            return (
                f"lone slice: its footprint tilt is too ambiguous ({margin:.1f} degrees) to check"
                f" the catalogue direction {orbit_direction}"
            )
        if tilted != orbit_direction:
            return (
                f"lone slice: its footprint tilt reads {tilted} while the catalogue gives"
                f" {orbit_direction}"
            )
    try:
        from s1_geometry import orbit_direction_from_ring

        seen_as = orbit_direction_from_ring(library_ring(corners, orbit_direction))
    except Exception as exc:  # the library raises ValueError
        return f"the footprint cannot be read: {type(exc).__name__}: {exc}"
    if seen_as != orbit_direction:
        return f"the footprint reads as {seen_as} while the pass is {orbit_direction}"
    return None


def _unit(lon, lat):
    """Unit vector of a (lon, lat) point on the sphere."""
    lon, lat = np.radians(lon), np.radians(lat)
    return np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])


def _angle(u, v):
    """Angle in radians between two unit vectors."""
    return float(np.arctan2(np.linalg.norm(np.cross(u, v)), np.dot(u, v)))


def edge_distance_m(point, a, b):
    """Great-circle distance in m from a (lon, lat) point to the arc from a to b."""
    p, u, v = _unit(*point), _unit(*a), _unit(*b)
    normal = np.cross(u, v)
    normal /= np.linalg.norm(normal)
    across = float(np.arcsin(np.clip(np.dot(p, normal), -1, 1)))
    foot = p - np.dot(p, normal) * normal
    foot /= np.linalg.norm(foot)
    # The foot of the perpendicular lies on the arc when it splits the arc in two.
    if abs(_angle(u, foot) + _angle(foot, v) - _angle(u, v)) < 1e-9:
        return EARTH_RADIUS_M * abs(across)
    return EARTH_RADIUS_M * min(_angle(p, u), _angle(p, v))


def edge_distances_m(ring, lon, lat):
    """Distances in m from a point to the nearer along-track and cross-track edges of a
    library ring (last-near, first-near, first-far, last-far)."""
    last_near, first_near, first_far, last_far = ring
    point = (lon, lat)
    along = min(
        edge_distance_m(point, last_near, first_near), edge_distance_m(point, first_far, last_far)
    )
    across = min(
        edge_distance_m(point, first_near, first_far), edge_distance_m(point, last_far, last_near)
    )
    return along, across


def add_scene_angles(name, corners, mode, points, orbit_direction=None):
    """Write the SAR angle fields of an IW, EW or SM scene's points in place; return the problem.

    corners are the scene's corners, longitudes continuous across 180; each point is placed in
    the same longitude frame. For SM the beam (S1 to S6) is read from the SAFE name.

    orbit_direction is the pass direction (ascending or descending): from the motion of the
    datatake's slices, else the catalogue's orbitDirection (sar_parquet.slice_motion). The
    heading depends only on latitude and direction: it is the library's heading for that
    direction, with its latitude-dependent uncertainty. Incidence and elevation come from the
    corners put in the library's order for that direction (library_ring), and are left null
    when the library still reads another direction from them (some SM scenes), or when the
    footprint is not four corners. Without a direction the footprint's order is read by the
    library as it is and the product is reported; a "turning" reading gives no angles. A point
    outside the footprint gets null angles without being reported (the library does not
    extrapolate). Any other failure is reported once per product.
    """
    for point in points:
        point.update({key: None for key in SCENE_FIELDS})
    if not points:
        return None
    if not corners:
        return _report(name, "no footprint for this product")
    try:
        from s1_geometry import (
            estimate_incidence_elevation,
            heading_from_lat,
            orbit_direction_from_ring,
            sar_ground_heading_uncertainty,
        )

        four = len(corners) == 4
        direction, problems = orbit_direction, []
        if direction is None:
            ring = [list(c) for c in corners]
            seen_as = orbit_direction_from_ring(ring) if four else None
            direction = seen_as if seen_as in ("ascending", "descending") else None
            problems.append(
                (
                    f"no pass direction; the footprint reads as {seen_as}"
                    if four
                    else f"no pass direction, and the footprint has {len(corners)} corners"
                )
                + ("" if direction else ", so no angles")
            )
            trusted = direction is not None
        else:
            ring = library_ring(corners, direction) if four else [list(c) for c in corners]
            seen_as = orbit_direction_from_ring(ring) if four else None
            trusted = seen_as == direction
    except Exception as exc:
        return _report(name, f"{type(exc).__name__}: {exc}")
    footprint = Polygon(ring)
    width = across_track_km(ring) if four and orbit_direction is not None else None
    beam = {"beam": name[4:6]} if mode == "SM" else {}
    middle = float(np.mean([lon for lon, _ in ring]))
    failures, untrusted, wrong_edges = {}, 0, 0
    for point in points:
        lon = middle + ((point["ref_lon"] - middle + 180) % 360 - 180)
        if not footprint.covers(Point(lon, point["ref_lat"])):
            continue
        if direction is not None:
            point["sar_ground_heading"] = _finite(heading_from_lat(point["ref_lat"], direction))
            point["sar_ground_heading_uncertainty"] = _finite(
                sar_ground_heading_uncertainty(point["ref_lat"])
            )
        if not trusted:
            untrusted += 1
            continue
        if orbit_direction is not None:  # ring is then in the library's order
            along, across = edge_distances_m(ring, lon, point["ref_lat"])
            point["sar_distance_to_along_track_edge"] = _finite(along)
            point["sar_distance_to_cross_track_edge"] = _finite(across)
        try:
            angles = estimate_incidence_elevation(
                ring, ref_lon=lon, ref_lat=point["ref_lat"], mode=mode, coarse=True, **beam
            )
        except Exception as exc:  # the library raises ValueError
            text = f"{type(exc).__name__}: {exc}"
            failures[text] = failures.get(text, 0) + 1
            continue
        # A nearly square footprint can lead the library to measure across the along-track
        # edges; its swath width then differs from the scene's own across-track width.
        if width and abs(angles.swath_width_km / width - 1) > SWATH_WIDTH_TOLERANCE:
            wrong_edges += 1
            measured = angles.swath_width_km
            continue
        point["sar_incidence_angle"] = _finite(angles.incidence_deg)
        point["sar_elevation_angle"] = _finite(angles.elevation_deg)
        point["sar_angles_coarse"] = bool(angles.coarse)
        point["sar_incidence_angle_uncertainty"] = _finite(angles.incidence_uncertainty_deg)
        point["sar_elevation_angle_uncertainty"] = _finite(angles.elevation_uncertainty_deg)
    problems += [f"{n} of {len(points)} points: {t}" for t, n in failures.items()]
    if wrong_edges:
        problems.append(
            f"{wrong_edges} of {len(points)} points: the library measured a {measured:.0f} km"
            f" swath across a {width:.0f} km wide scene; incidence left null"
        )
    if untrusted and direction is not None:
        reason = (
            f"the footprint has {len(corners)} corners"
            if not four
            else f"the footprint reads as {seen_as} while the pass is {direction}"
        )
        problems.append(f"{untrusted} of {len(points)} points: {reason}; incidence left null")
    return _report(name, "; ".join(problems)) if problems else None


def add_rcm_angles(name, corners, beam, points, orbit_direction=None):
    """Write the SAR angle fields of an RCM scene's points in place; return the problem, or None.

    corners are the scene's four catalogue corners, longitudes continuous across 180; beam is the
    beam of the product title (for example SC50MB) and orbit_direction the catalogue's pass
    direction. s1-geometry's RCM model (s1_geometry.rcm) reads the flight direction off the
    footprint's along-track edges: the heading at each point adds the meridian convergence across
    the swath, and is validated to 57 degrees of latitude (its uncertainty is null beyond).
    Incidence and elevation come from the beam's calibrated profile across the swath, with its
    leave-one-product-out uncertainty; a beam without a profile leaves them null and is reported.
    The edge distances take the along-track edges the model chose. A point outside the footprint
    keeps null fields without being reported; one inside it that the model places outside its
    own (it works on a flat frame tangent at the scene's centre, which departs from straight
    lon/lat edges at high latitude) keeps its edge distances and is reported.
    """
    for point in points:
        point.update({key: None for key in RCM_FIELDS})
    if not points:
        return None
    if not corners or len(corners) != 4:
        return _report(name, f"the footprint has {len(corners or [])} corners, not 4; no angles")
    if orbit_direction not in ("ascending", "descending"):
        return _report(name, "no pass direction in the catalogue; no angles")
    try:
        from s1_geometry import estimate_rcm_angles, load_rcm_profiles, rcm_footprint

        scene = rcm_footprint(corners, orbit_direction)
        ring = _corners_by_role(corners, orbit_direction, bearing=scene.heading_deg)
        profiles = load_rcm_profiles()
    except Exception as exc:  # the library raises ValueError; any failure leaves null
        return _report(name, f"{type(exc).__name__}: {exc}")
    footprint = Polygon(ring)
    middle = float(np.mean([lon for lon, _ in ring]))
    failures, outside_model = {}, 0
    for point in points:
        lon = middle + ((point["ref_lon"] - middle + 180) % 360 - 180)
        if not footprint.covers(Point(lon, point["ref_lat"])):
            continue
        along, across = edge_distances_m(ring, lon, point["ref_lat"])
        point["sar_distance_to_along_track_edge"] = _finite(along)
        point["sar_distance_to_cross_track_edge"] = _finite(across)
        try:
            angles = estimate_rcm_angles(
                corners, lon, point["ref_lat"], orbit_direction, beam,
                on_outside="nan", profiles=profiles,
            )
        except Exception as exc:  # the library raises ValueError
            text = f"{type(exc).__name__}: {exc}"
            failures[text] = failures.get(text, 0) + 1
            continue
        if not np.isfinite(angles.heading_deg):
            outside_model += 1
            continue
        point["sar_ground_heading"] = _finite(angles.heading_deg)
        point["sar_ground_heading_uncertainty"] = _finite(angles.heading_uncertainty_deg)
        incidence = _finite(angles.incidence_deg)
        if incidence is None:
            continue
        point["sar_incidence_angle"] = incidence
        point["sar_elevation_angle"] = _finite(angles.elevation_deg)
        point["sar_incidence_angle_uncertainty"] = _finite(angles.incidence_uncertainty_deg)
        point["sar_elevation_angle_uncertainty"] = _finite(angles.elevation_uncertainty_deg)
        point["sar_angles_coarse"] = False
        point["sar_angles_extrapolated"] = bool(angles.extrapolated)
    problems = [f"{n} of {len(points)} points: {t}" for t, n in failures.items()]
    if outside_model:
        problems.append(
            f"{outside_model} of {len(points)} points inside the footprint lie outside"
            " s1-geometry's RCM footprint; their angles are null"
        )
    if beam not in profiles:
        # A beam the archive gave no calibration products for: expected, not a failure.
        text = f"beam {beam} has no s1-geometry profile; incidence and elevation left null"
        return _report(name, "; ".join([text, *problems]), warning=not problems)
    return _report(name, "; ".join(problems)) if problems else None


def add_rs2_angles(
    name, corners, beam, points, orbit_direction=None, look_side=None, catalogue_incidence=None
):
    """Write the SAR angle fields of a RADARSAT-2 scene's points in place; return the problem.

    corners are the scene's four catalogue corners, longitudes continuous across 180; beam is
    the catalogue's position (for example SCWA), orbit_direction its pass direction, look_side
    its lookOrientation ("right" or "left") and catalogue_incidence its incidenceAngle.
    s1-geometry's RS2 model (s1_geometry.rs2) reads the flight direction off the footprint's
    along-track edges, as RCM's does: the heading at each point adds the meridian convergence
    across the swath, with an uncertainty only where it was validated (footprint centre between
    51 S and 57 N). Incidence and elevation come from the beam's calibration (ScanSAR SCWA, SCWB,
    SCNA, SCNB), with its leave-one-product-out uncertainty; for any other beam they are
    anchored on catalogue_incidence, flagged extrapolated and anchor "catalogue". A beam with
    neither leaves them null and is reported as a warning, and so does a scene without a look
    side, whose near and far range cannot be told apart (its heading is still written).

    A footprint reaching beyond RS2_MAX_LAT gets no angles at all, as a warning. A point outside
    the footprint keeps null fields without being reported; one inside it that the model places
    outside its own keeps its edge distances and is reported.
    """
    for point in points:
        point.update({key: None for key in RS2_FIELDS})
    if not points:
        return None
    if not corners or len(corners) != 4:
        return _report(name, f"the footprint has {len(corners or [])} corners, not 4; no angles")
    if orbit_direction not in ("ascending", "descending"):
        return _report(name, "no pass direction in the catalogue; no angles")
    if max(abs(lat) for _, lat in corners) > RS2_MAX_LAT:
        text = (
            f"the footprint reaches beyond {RS2_MAX_LAT:g} degrees of latitude, where the model"
            " cannot tell its along-track edges; no angles"
        )
        return _report(name, text, warning=True)
    try:
        from s1_geometry.rs2 import estimate_rs2_angles, rs2_footprint

        look = (look_side or "right").capitalize()
        scene = rs2_footprint(corners, orbit_direction, look)
        ring = _corners_by_role(corners, orbit_direction, bearing=scene.heading_deg)
    except Exception as exc:  # the library raises ValueError; any failure leaves null
        return _report(name, f"{type(exc).__name__}: {exc}")
    if catalogue_incidence is not None and not np.isfinite(catalogue_incidence):
        catalogue_incidence = None
    footprint = Polygon(ring)
    middle = float(np.mean([lon for lon, _ in ring]))
    failures, outside_model, anchor = {}, 0, None
    for point in points:
        lon = middle + ((point["ref_lon"] - middle + 180) % 360 - 180)
        if not footprint.covers(Point(lon, point["ref_lat"])):
            continue
        along, across = edge_distances_m(ring, lon, point["ref_lat"])
        point["sar_distance_to_along_track_edge"] = _finite(along)
        point["sar_distance_to_cross_track_edge"] = _finite(across)
        try:
            angles = estimate_rs2_angles(
                corners, lon, point["ref_lat"], orbit_direction, beam, look,
                catalogue_incidence=catalogue_incidence, on_outside="nan",
            )
        except Exception as exc:  # the library raises ValueError
            text = f"{type(exc).__name__}: {exc}"
            failures[text] = failures.get(text, 0) + 1
            continue
        if not np.isfinite(angles.heading_deg):
            outside_model += 1
            continue
        anchor = angles.anchor
        point["sar_ground_heading"] = _finite(angles.heading_deg)
        point["sar_ground_heading_uncertainty"] = _finite(angles.heading_uncertainty_deg)
        incidence = _finite(angles.incidence_deg)
        if incidence is None or look_side is None:
            continue
        point["sar_incidence_angle"] = incidence
        point["sar_elevation_angle"] = _finite(angles.elevation_deg)
        point["sar_incidence_angle_uncertainty"] = _finite(angles.incidence_uncertainty_deg)
        point["sar_elevation_angle_uncertainty"] = _finite(angles.elevation_uncertainty_deg)
        point["sar_angles_coarse"] = False
        point["sar_angles_extrapolated"] = bool(angles.extrapolated)
        point["sar_angles_anchor"] = angles.anchor
    problems = [f"{n} of {len(points)} points: {t}" for t, n in failures.items()]
    if outside_model:
        problems.append(
            f"{outside_model} of {len(points)} points inside the footprint lie outside"
            " s1-geometry's RS2 footprint; their angles are null"
        )
    expected = []
    if anchor == "none":
        expected.append(
            f"beam {beam} has no s1-geometry calibration and the catalogue no incidenceAngle;"
            " incidence and elevation left null"
        )
    elif anchor is not None and look_side is None:
        expected.append("no look side in the catalogue; incidence and elevation left null")
    if expected or problems:
        return _report(name, "; ".join([*expected, *problems]), warning=not problems)
    return None


def library_version():
    """Return the installed s1-geometry version, or None when it cannot be found."""
    try:
        from importlib.metadata import version

        return version("s1-geometry")
    except Exception:
        return None
