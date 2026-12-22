soba_matchups
=============

Match local Sentinel-1 WV L2 OCN imagettes with KNMI L2B scatterometer observations
(ASCAT and HSCAT) or SWOT KaRIn L2 wave and wind cells. No L1 input, catalogue API, cache
or credentials.

The output format is specified in
`architecture_SAR_matchups_design_document.md <https://github.com/umr-lops/soba_matchups/blob/main/architecture_SAR_matchups_design_document.md>`_.

Run
---

Install from the checkout with `pixi <https://pixi.sh>`_, which builds the environment from
``pixi.lock`` and installs the package in it::

   pixi install

Then prefix the commands below with ``pixi run``, or open ``pixi shell`` first.

Copy ``examples/hscat.toml`` and edit the paths and dates. Set
``reference_root`` to the KNMI ``satellite/l2b`` root and ``sar_archive_root``
to the common ESA root, not a particular mission/day directory. In a container,
bind the KNMI tree at its real path and use that path as ``reference_root``, so
the asset links in the output name the real files. The expected
SAR hierarchy is ``sentinel-1a/L2/WV/S1A_WV_OCN__2S/YYYY/DDD/*.SAFE`` for S1A,
with corresponding mission paths for S1B/C/D. Each extracted SAFE needs its
``manifest.safe`` and all listed ``measurement/*.nc`` files::

   soba_matchups validate --recipe hscat.toml
   soba_matchups run --recipe hscat.toml

``validate`` checks the recipe and reference files; ``run`` also reads SAR metadata.
``stop_date`` is exclusive. ``output_dir`` must be new. Replace the previous
``sar_cache_dir`` / ``offline`` keys with ``sar_archive_root``.

To read the SAR metadata from the CDSE daily parquet files instead of opening the SAFEs,
set ``sar_parquet_root`` in the recipe: the folder of the ``s1_YYYY-MM-DD.parquet`` files, which
need the ``WVImagettes`` column. The footprint polygons give the imagette footprints and
centres. A recipe needs ``sar_archive_root``, ``sar_parquet_root``, or both. With the archive
alone the SAFEs are opened. With the parquet folder alone nothing is opened and every
imagette counts as available. With both, the metadata comes from the parquet files and the
archive is used only to check which imagette files exist. The manifest lists the SAFEs left
out (no imagette list, or polygons and imagettes that disagree) and the imagettes whose file is
not in the archive, under ``discovery``.

IW, EW and SM
-------------

Set ``sar_mode = "IW"``, ``"EW"`` or ``"SM"`` (the default is ``"WV"``) to match IW, EW or
StripMap OCN products instead; every example recipe lists the key. These read the SAR side from
the daily parquet files only,
so ``sar_parquet_root`` is required; ``sar_archive_root``, if set, is asked only which
measurement file each SAFE holds. Set ``sar_archive_layout = "provider"`` with
``sar_archive_root = "/legacy/project/cersat/public/provider/esa/satellite/l2"`` to link the
SAFEs of the CERSAT provider tree, which holds every IW and EW OCN product (the default
``"mpc"`` is the MPC cache layout). IW, EW and SM Items carry no ``imagette_index`` and their
points no ``sar_wv_subswath``. Set ``product_type = "GRD"`` or ``"SLC"`` to match the Level-1 GRD scenes
(GRDH, GRDM, GRDF; their ``_COG`` copies are not read) or SLC scenes instead of the OCN ones.
A GRD product that better-resolution products of the same datatake cover in time (GRDH before
GRDM before GRDF) is left out and listed in the manifest's ``discovery.grd_superseded``:
same matching, one Item per SAFE, its link the SAFE folder of the MPC cache (``sentinel-1x/L1/
<mode>/<S1x>_<mode>_<GRD<res>|SLC_>_1S/<year>/<doy>/``). OCN, GRD and SLC runs of the same days go
to their own folders (``.../ocn/iw``, ``.../grd/iw``, ``.../slc/iw``); the slices of the three
product types of one acquisition do not share exact start and stop times, so they are associated
later (catalogue step), not here. An IW, EW or SM product is one scene: one Item per matched SAFE,
named ``<SAFE>__<PRODUCT>.json``, from the product's footprint and ``ContentDate``. The SAR
angles come from ``s1-geometry`` at each point; its EW model is markedly rougher than its IW
one at high latitude (see the design document). Every mode reads ``daily_parquet_files_v2``,
which does not list SM products yet (its producer drops them): until it does, an SM run finds no
product and warns in the log and in ``discovery.warning``.

RCM
---

Set ``sar_platform = "rcm"`` to match RADARSAT Constellation Mission scenes instead of
Sentinel-1, with any reference product: in its example, replace the Sentinel-1 SAR-side keys
(``sar_missions``, ``sar_mode``, ``product_type``, ``sar_parquet_root``, ``sar_archive_root``,
``sar_archive_layout``) with

.. code-block:: toml

   sar_platform = "rcm"
   sar_missions = ["RCM1", "RCM2", "RCM3"]
   product_type = "GRD"
   # sar_beams = ["SC50M*", "SCLN*"]
   sar_parquet_root = "/scale/project/lops-siam-sentinel1-workbench/data/ifremer/metadata_eodms_rcm/daily_parquet_files"
   sar_archive_root = [
     "/legacy/project/cersat/public/provider/csa/satellite/l1/rcm",
     "/scale/project/lops-siam-sarscat/provider/csa/satellite/l1/rcm",
   ]

The SAR side comes from the EODMS daily parquet files only
(``sar_parquet_root``, ``rcm_<YYYY-MM-DD>.parquet``); nothing is opened. ``product_type`` is
required, ``"GRD"`` or ``"SLC"`` (RCM has no L2 OCN), ``sar_missions`` lists ``RCM1``, ``RCM2``
and ``RCM3``, and every beam is read unless ``sar_beams`` (``fnmatch`` patterns such as
``["SC50M*", "SCLN*"]``) narrows them; ``sar_mode`` and ``sar_archive_layout`` are refused.
``sar_archive_root`` may be a list, since the local RCM archive spans two roots
(``rcm-<n>/<beam>/<year>/<doy>/<title>``). One Item per matched product, named
``<title>__<PRODUCT>.json``, its beam as ``sarmatchup:sar_instrument_mode``. Repeats of one
acquisition segment under other orders are left out (``discovery.duplicates_dropped``). The
points' heading, incidence and elevation come from ``s1-geometry``'s RCM model. It reads the
footprint, the catalogue pass direction and the beam. Incidence and elevation use a profile
calibrated for each beam: a beam without one leaves them null, and a point more than 10 degrees
of latitude outside its beam's calibration data has ``sar_angles_extrapolated`` set. Nothing is
validated above 57 degrees of latitude.

RADARSAT-2
----------

Set ``sar_platform = "rs2"`` to match RADARSAT-2 acquisitions, with any reference product, by
replacing the Sentinel-1 SAR-side keys of its example with

.. code-block:: toml

   sar_platform = "rs2"
   sar_missions = ["RS2"]
   product_type = "RAW"
   # sar_beams = ["SCW*", "W*"]
   sar_parquet_root = "/scale/project/lops-siam-sentinel1-workbench/data/ifremer/metadata_eodms_rs2/daily_parquet_files"
   # Optional: the local L1 archive, <polarizations>/<YYYY>/<DOY>/<product>.
   sar_archive_root = "/legacy/project/cersat/public/cache/project/sarwing/data/RS2/L1"

The EODMS RADARSAT-2 daily files (``rs2_<YYYY-MM-DD>.parquet``, 2008 onwards) are the RAW
catalogue: they list acquisitions, not processed products, so ``product_type`` is ``RAW``. The
local archive holds a few hundred L1 products (SGF, SCF, nearly all ScanSAR Wide) processed from
some of them; each is tied to its record through the ``imageId`` of its ``product.xml`` and the
time it overlaps. A scene links that product, or else its EODMS record (and is listed as
unavailable when an archive was given). ``sar_mode`` and ``sar_archive_layout`` are refused.
Every beam (the catalogue's ``position``, for example ``SCWA``, ``W2`` or ``U15W2``) is read
unless ``sar_beams`` narrows them. The EODMS title is not unique, so an Item is named
``RS2_<date>_<time>_<beam>_<polarizations>_RAW_<record id>__<PRODUCT>.json``; repeats of one
acquisition segment are left out (``discovery.duplicates_dropped``). Items carry
``sarmatchup:sar_look_side`` (``right``, or ``left`` on a few percent of the catalogue).

The points' heading, incidence and elevation come from ``s1-geometry``'s RADARSAT-2 model,
from the footprint, pass direction, look side and beam. The heading is within 0.085 degree RMSE
of the L1 geolocation grids. Its uncertainty, 0.15 degree, is given between 51 S and 57 N, where
it was validated. Incidence and elevation are calibrated for the ScanSAR beams SCWA, SCWB, SCNA
and SCNB (``sar_angles_anchor`` ``beam``; SCWA: 0.074 degree incidence RMSE). For any other beam
they are estimated from the catalogue's ``incidenceAngle`` (``catalogue``, flagged extrapolated,
0.3 degree uncertainty). A footprint reaching beyond 80 degrees of latitude, near the orbit's
turning latitude, gets no angles.

Many days on Slurm
------------------

A per-day recipe has ``{day}`` in its ``output_dir``; ``start_date`` / ``stop_date`` give the
default range. ``soba_matchups listing --recipe r.toml [--start D] [--stop D]`` prints one
``run-day --recipe r.toml --day D`` line per day whose output folder does not exist yet, and
``soba_matchups run-day --recipe r.toml --day D`` runs that day; it skips a day already done
(``--overwrite`` replaces it, the old folder kept until the new run succeeds) or a day without
any reference file. `turboblast <https://github.com/umr-lops/turboblast>`_ (pixi environment
``slurm``) submits the lines as Slurm job arrays, with ``scripts/slurm/soba_matchups_task.sh`` as
the task script (``SOBA_MATCHUPS_SIF`` selects the Apptainer image); see the README.

Reference products
------------------

Recipes select an explicit ``instrument`` / ``platform`` / ``resolution`` combination:

* ``ascat`` / ``metop-a`` / ``25km`` or ``12.5km`` (MetOp-A ended on 2021-11-15).
* ``ascat`` / ``metop-b`` / ``25km``, ``12.5km`` or ``5.7km``.
* ``ascat`` / ``metop-c`` / ``12.5km``.
* ``hscat`` / ``hy-2b``, ``hy-2c`` or ``hy-2d`` / ``25km``.
* ``karin`` / ``swot`` / ``2km``: SWOT KaRIn L2 wave and wind (``examples/swot.toml``). The
  required extra key ``swot_release`` (``D0`` or ``D2``) is the release read, from the
  sub-folders ``PG<release>`` (preferred) and ``PI<release>`` of ``reference_root``; it ends the
  Item file names. Match each release in its own run and output folder.
* ``alti`` / ``cci`` / ``l2p``: ESA CCI Sea State altimeter wave height, all missions found under the root (``examples/alti.toml``).
* ``buoy`` / ``ndbc-tao-cmems`` / ``point``: in situ wind from NDBC buoys (``get_ncei_data``),
  TAO moorings (``get_tao_data``) and the CMEMS in situ buoys (moored surface buoys and
  drifting surface floats, by each file's ``source``) that are in neither
  (``examples/buoy.toml``). ``reference_root`` holds ``ncei/ncei_concat/wind`` and
  ``tao/tao_concat``; the extra key ``cmems_insitu_root`` names the CMEMS 013_030 dataset folder.
  NDBC land stations are left out. ``start_date`` / ``stop_date`` select the days the records
  fall in. Speeds are at the anemometer height and directions are "from"; every flag is kept.
* ``sailing_drone_wind`` / ``pmel_erddap`` / ``point``: in situ wind from the Saildrone and Oshen
  sailing drones of NOAA PMEL's ERDDAP (``examples/sailing_drone_wind.toml``). The platform is the
  source: ``reference_root`` holds ``pmel_erddap/pmel_erddap_concat/<drone>_<YYYY>.nc``, the
  drone-year files of ``get_sailing_drone``. The wind of each record comes from the first of six
  naming conventions holding a speed and a direction there (``wind_variable`` says which); Oshen
  speeds in knots are converted to m s-1. Speeds are at the anemometer height (Oshen 0.65 m,
  Saildrone 3.2-5.2 m) and directions are "from"; flags are kept where the files have them.
  Nothing is converted to 10 m: each point carries what a conversion needs under ``ref_``, the
  anemometer height and the air temperature, relative humidity, air pressure and sea
  temperature of the record, each with the height of its sensor. The anemometer height is the
  one the file states (per record, else the installed height of the anemometer), and
  ``ref_anemometer_height_source`` names where it came from; it is null, never assumed, for
  the files that state none (10.7% of records).

Other combinations, including ``metop-d``, are rejected, not substituted.
Any processing version is accepted, so the recipe has no version key. Each file's
global ``software_identification_wind`` is recorded in the manifest and Items, and
``manifest.reference_versions`` lists every version used in the run.

Every file must also pass source, pixel-size, variable/dimension, unit and direction
checks. The common reader derives grid sizes dynamically and applies CF scale,
offset, fill and time decoding, including gzip inputs and either ``ovw.l2`` or
``ovw_l2`` filename spelling. Required variables are ``lon``, ``lat``, ``time``,
``wind_speed``, ``wind_dir``, ``wvc_quality_flag`` and ``ice_prob``, each on
``NUMROWS`` x ``NUMCELLS``. Coordinates require ``degrees_east`` / ``degrees_north``,
wind requires ``m s-1`` / ``degree``, and ice probability requires ``1``.

Directions require ``standard_name=wind_to_direction``. If that attribute is absent,
the reader accepts only the explicit global-comment declaration found in the real
ASCAT 2101 header: ``All wind directions in oceanographic convention (0 deg. flowing North)``.
An unknown convention or contradictory standard name fails; no direction is inferred
from degrees alone.

The combined header and readable-cell time range must not exceed 24 hours. This is
a conservative granule sanity bound, not a matching tolerance; it rejects the
surveyed malformed ASCAT 5.7 km header spanning 2000 to 2018, and cell-time outliers
that could otherwise expand SAR discovery across years. Coverage can still extend
beyond the header within that bound. The strict SAR matching rule is unchanged.

The seven-product integration tests use manufactured small arrays and surveyed
header encodings; they do not establish measurement-level scientific parity or
archive completeness.

Matching and output
-------------------

Each OCN file's ``oswLon``/``oswLat`` centres identify its unique native manifest
frame, independent of file or frame order. Its own ``firstMeasurementTime`` and
``lastMeasurementTime`` attributes supply the UTC interval. Missing or ambiguous
associations fail explicitly; there is no suffix-order fallback. The one exception is a SAFE
whose name start or stop time contradicts its manifest (ESA published some WV SAFEs with the
placeholder stop time ``20000101T000002``): it is skipped and listed under
``discovery.safes_skipped`` in the manifest, and the run goes on. Dateline pieces
remain one imagette. SAR discovery includes tolerance and the previous archive
day to include acquisitions crossing midnight. Missing day folders are recorded;
local coverage is not checked against an external catalogue.

A point must lie inside the same imagette and within its configured time tolerance.
Quality/ice flags remain unfiltered.

Outputs: one STAC 1.0.0 JSON in ``items/`` per matched imagette, plus
``diagnostics.json``, ``sar_metadata.json`` and ``manifest.json``. The
``sarmatchup:matchups`` groups preserve source granules, original row/cell indices,
times, winds and flags. The Item ``id`` is a local hash, not a catalogue UUID.
This is not a co-aligned Parquet exporter.

See the `repository README <https://github.com/umr-lops/soba_matchups#readme>`_
for the Apptainer build and local archive binds. Runtime needs no network access.
