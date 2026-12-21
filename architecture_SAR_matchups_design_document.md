# SAR matchups design document

This document specifies the matchup collections and what `soba_matchups run` writes:
STAC 1.0.0 Items and three run files.


## 1. Product types and collections

The tool reads **Sentinel-1 standard products of one type per run** (recipe key
`product_type`): Level-2 OCN (the default), Level-1 SLC (WV imagettes, or IW, EW and SM scenes)
or Level-1 GRD (IW, EW and SM scenes only), in one of four acquisition modes chosen by the recipe key `sar_mode`:
`WV` (the default), `IW`, `EW` or `SM` (StripMap, whose SAFE names carry the beam, `S1_` to
`S6_`, instead of the mode).
Discovery rejects any other product type, and any product of another mode.

You can also use the **sar_parquet_root** flag in recipes to specify the path for the daily parquets if you want to use only the SAR metadata for matchups.
IW, EW and SM **require** it: everything the tool knows about such a product comes from its row
in the CDSE daily parquet files (name, `ContentDate`, `GeoFootprint`) and from `s1-geometry`.
The archive, when `sar_archive_root` is also set, is only asked which measurement file the SAFE
holds; no SAR file is opened. Its layout is `sar_archive_layout`: `mpc` (default), the MPC
Sentinel-1 cache, `sentinel-1x/L2/<mode>/<S1x>_<mode>_OCN__2S/<year>/<doy>/<SAFE>`, or
`provider`, the CERSAT provider tree of the ESA L2 products
(`/legacy/project/cersat/public/provider/esa/satellite/l2`), which holds every IW and EW OCN
product: `sentinel-1x/c-band_sar/s1x_<iw|ew>_ocn__2s/<year>/<doy>/<SAFE>` (IW and EW runs only).
Recent IW SAFEs hold one OSW file per subswath (`s1c-iw1-osw-...`, `iw2`, `iw3`) next to the
scene's `s1c-iw-ocn-...` file: the scene's file is the one `-ocn-` file.

One collection per product type and mode:

| Proposed collection id | Product | Matched unit | Status |
| --- | --- | --- | --- |
| `sar-matchups-wv-ocn` | Sentinel-1 WV L2 OCN | imagette | Items implemented; no collection document |
| `sar-matchups-iw-ocn` | Sentinel-1 IW L2 OCN | scene (one SAFE) | Items implemented; no collection document |
| `sar-matchups-iw-grd` | Sentinel-1 IW L1 GRD | scene (one SAFE) | Items implemented; no collection document |
| `sar-matchups-ew-grd` | Sentinel-1 EW L1 GRD | scene (one SAFE) | Items implemented; no collection document |
| `sar-matchups-iw-slc` | Sentinel-1 IW L1 SLC | scene (one SAFE) | Items implemented; no collection document |
| `sar-matchups-ew-ocn` | Sentinel-1 EW L2 OCN | scene (one SAFE) | Items implemented; no collection document |
| `sar-matchups-sm-ocn` | Sentinel-1 SM L2 OCN | scene (one SAFE) | Items implemented; no collection document |
| `sar-matchups-wv-slc` | Sentinel-1 WV L1 SLC | imagette | Items implemented; no collection document |
| `sar-matchups-rcm-grd` | RCM L1 GRD, every beam | scene (one product) | Items implemented; no collection document |
| `sar-matchups-rcm-slc` | RCM L1 SLC, every beam | scene (one product) | Items implemented; no collection document |
| `sar-matchups-rs2-raw` | RADARSAT-2 RAW acquisitions, every beam | scene (one catalogue record) | Items implemented; no collection document |

An IW, EW or SM OCN product holds one measurement file for the whole scene, so the scene plays
the part of the imagette: one Item per matched SAFE, with no `imagette_index`. A run reads one
mode, so a run or a collection never mixes WV imagettes with scenes, or scenes of two modes.

Every mode reads the SAR metadata from `daily_parquet_files_v2`. That folder **does not list SM
products yet**: its producer keeps the modes `S1` to `S6` but tests the `operationalMode`
attribute, which says `SM`, so every SM product is dropped. Until the producer is fixed, an SM
run finds no product; it says so in `discovery.warning` and in the log, so that an empty result
is not taken for a period without SM acquisitions. The SM path was tested on the older
`daily_parquet_files` folder, which lists SM products in the same row layout.

### RCM

`sar_platform = "rcm"` reads the **RADARSAT Constellation Mission** instead of Sentinel-1
(`sentinel-1`, the default). Everything comes from the EODMS daily parquet files
(`sar_parquet_root`, `rcm_<YYYY-MM-DD>.parquet`, one row per catalogue product): the title, the
acquisition start and end, the four-corner footprint and the pass direction. No product is
opened. A run reads one product type, `GRD` or `SLC` (RCM has
no L2 OCN product, so `product_type` is required), from the satellites in `sar_missions`
(`RCM1`, `RCM2`, `RCM3`), and **every beam**: SC50M, SCLN, SC30M, SC100M, SCSD, 3M, 5M, 16M,
QP, FSL and others. `sar_beams`, a list of `fnmatch` patterns such as `["SC50M*", "SCLN*"]`,
narrows them. `sar_mode` and `sar_archive_layout` are Sentinel-1 keys that an RCM recipe
refuses. The beam is each Item's `sarmatchup:sar_instrument_mode`, so a collection holds all
beams of one type. A product title reads:

```
RCM2_OK2266695_PK2487505_7_SC30MD_20230320_235803_HH_HV_GRD
<satellite>_OK<order>_PK<product>_<part>_<beam>_<datatake date>_<time>_<polarizations>_<type>
```

- **Repeats:** EODMS lists one acquisition segment once per order, so about a fifth of the
  rows repeat another's satellite, beam, start, end, polarizations and type under other order
  and product numbers. One product is kept per segment: the one in the local archive, then the
  lowest product and part number. The others are listed in `discovery.duplicates_dropped` as
  `{"product", "kept"}`. Segments of different lengths over the same ground (orders cut
  differently) are different products and give different Items.
- **Footprints:** the catalogue gives one four-corner polygon, never cut. A scene across the
  dateline has vertices on both sides of 180° (2.5% of the rows). Its longitudes are made
  continuous and it is split at ±180° into two pieces, so the Item geometry is cut like a
  Sentinel-1 one. A footprint around a pole, or one that crosses itself (0.2% of the rows, near
  the poles), is left out and listed in `discovery.safes_skipped`.
- **Archive:** `sar_archive_root` may be one folder or a list, searched in order, since the
  local RCM archive spans two: `/legacy/project/cersat/public/provider/csa/satellite/l1/rcm`
  and `/scale/project/lops-siam-sarscat/provider/csa/satellite/l1/rcm`, filed
  `rcm-<n>/<beam, lower case>/<YYYY>/<DOY>/<title>/`. It holds about 1% of the catalogue (GRD).
  Products it lacks are matched and listed in `discovery.imagettes_unavailable`.

### RADARSAT-2

`sar_platform = "rs2"` reads **RADARSAT-2** from the EODMS RADARSAT-2 daily parquet files
(`sar_parquet_root`, `rs2_<YYYY-MM-DD>.parquet`, 2008 onwards, one row per catalogue record,
filed by acquisition start). Nothing is opened or fetched. That catalogue is the **RAW** one
(`Radarsat2RawProducts`): it lists acquisitions, not processed products. So `product_type` is
`RAW` (the default, and the only value accepted) and an Item names an acquisition. Its SAR asset
is the archive product processed from it when `sar_archive_root` holds one, otherwise the EODMS
record. `sar_mode` and `sar_archive_layout` are refused. `sar_missions` is
`["RS2"]`. Every beam is read (the catalogue's `position`: SCWA, SCNA, SCNB, DVWF, OSVN, W1-W3,
S1-S7, F0W1-F0W3, XF0W1-XF0W3, U1W2-U27W2, MF*, FQ*, SQ*, EH*, EL*, spotlight and others), and
`sar_beams` narrows them as for RCM. The beam is each Item's `sarmatchup:sar_instrument_mode`.

The EODMS title (`rsat2_20250928_N8145E11864`, the day and the rounded scene centre) is **not
unique**: it repeats across beams, polarizations and cuts of one datatake. A scene is named from
the catalogue fields instead, ending with its EODMS record id:

```
RS2_20250928_235246_SCWA_HH_HV_RAW_33852123
RS2_<acquisition start date>_<time>_<beam>_<polarizations>_RAW_<EODMS record id>
```

- **Repeats:** the catalogue lists one acquisition segment several times (2.4% of the records
  in a sample of 104,035 repeat another's beam, start, end and polarizations, under other record
  ids, sometimes with a slightly different footprint). One record is kept per segment, the
  lowest record id; the others are listed in `discovery.duplicates_dropped`. Two records that
  start together and end apart are different cuts of one datatake: both are kept.
- **Footprints:** as for RCM, one four-corner polygon, split at ±180° when it crosses the
  dateline; one around a pole or crossing itself is listed in `discovery.safes_skipped`.
- **Look side:** RADARSAT-2 looks right or left (left on 2.7% of the
  catalogue). Each Item says which in `sarmatchup:sar_look_side`.
- **Archive:** `sar_archive_root` (one folder or a list) is the local RADARSAT-2 L1 archive,
  `/legacy/project/cersat/public/cache/project/sarwing/data/RS2/L1`, filed `<polarizations>/<YYYY>/<DOY>/<product>/` (for example
  `VV_VH/2025/016/RS2_OK167503_PK1521143_DK1489202_SCWA_20250116_153113_VV_VH_SGF/`). It holds
  549 products, 2008-2025, nearly all ScanSAR Wide: 530 SGF and 19 SCF, processed from the RAW
  acquisitions. The folder name does not identify the record (its beam is `XXXX` on a fifth of
  them, and its time is the datatake's), but the `product.xml` beside the imagery does: its
  `imageId` is the catalogue's, which names the **datatake**, cut by the catalogue into several
  records that overlap by a few seconds. A product therefore goes to the record of its
  `imageId`, with its polarizations, that its zero-Doppler time span overlaps longest (then the
  lowest record id), among every record read, selected or not, so a product is never given to
  a neighbouring frame because its own lies outside the run. A record can have several
  products (31 do: one frame delivered under a real order and under the placeholder order
  `OK99999`, or cut differently): the scene links the one overlapping longest, then a real
  order, then the name, and the product record (`sar_metadata.json`) lists them all in
  `ArchiveProducts` with their type and overlap. Of a repeated segment, the archived record is
  kept. The scene's asset is the product folder, titled with its name; a scene the archive
  lacks links its EODMS record and is listed in `discovery.imagettes_unavailable`, and a product
  without a readable `product.xml` in `discovery.archive_products_unreadable`. Over the whole
  archive, 540 products pair with 507 records (each product with exactly one). The other nine:
  two lack a `product.xml`, and seven (2020-10-30 to 2020-11-13, SCWA) are acquisitions the
  catalogue does not list, so a run never sees them.
- A few catalogue footprints are plainly wrong (one SCWA record of 66,801 sampled has a
  4,500 km edge); they are matched as given.


- One run reads one product type. A run or a collection never mixes types: the OCN
  Item and the SLC Item of one imagette have the same footprint and time, so they
  match the same reference points, and every association would appear twice.
- The product type is visible in the SAFE name (`OCN__2S`, `SLC__1S`) and in
  `sarmatchup:sar_product_type`. The file naming in section 3 needs no change.
- A recipe key `product_type` (default `OCN`) would select the collection. Not
  implemented.


## 2. Run folder

```
<output_dir>/
  items/<name>.json   one STAC Item per matched imagette
  diagnostics.json    matching counts per imagette and reference granule
  sar_metadata.json   SAFEs and imagettes read from the SAR archive
  manifest.json       resolved recipe, input checksums, counts, rules, limitations
                      and the SHA-256 of every file above
```

`output_dir` must not exist. The tool writes a temporary folder and renames it, so a
run is complete or absent. An imagette without a match produces no Item.

The tool writes only `output_dir`; where that folder sits is the caller's choice. The production
runs (Airflow DAGs) use one tree for every reference, one run folder per reference collection,
day, SAR product type and SAR mode:

```
<root>/<reference>/<collection>/<YYYY-MM-DD>/<product_type>/<mode>/   = output_dir
    swot/d0/2025-02-03/ocn/wv/      SWOT KaRIn release D0 (PGD0 + PID0), WV L2 OCN
    swot/d2/2026-11-20/ocn/iw/      SWOT KaRIn release D2 (PGD2 + PID2), IW L2 OCN
    scat/hscat/2025-02-03/grd/iw/   HSCAT, IW L1 GRD
    alti/cci/2025-02-03/ocn/wv/     CCI altimeters, WV L2 OCN
    scat/hscat/2025-09-10/grd/rcm/  HSCAT, RCM L1 GRD (every beam)
    scat/hscat/2025-09-28/raw/rs2/  HSCAT, RADARSAT-2 RAW acquisitions (every beam)
```

`<collection>` is the SWOT release (`d0`, `d2`, recipe `swot_release` in lower case), the
scatterometer family (`hscat`, `ascat`) or the altimeter product (`cci`, `c3s`, `cmems`).
`<product_type>` and `<mode>` are the recipe `product_type` and `sar_mode` in lower case; for
RCM, whose mode is each product's beam, `<mode>` is `rcm`; for RADARSAT-2, `rs2`.

Outside Airflow, a per-day recipe writes the same tree: its `output_dir` holds `{day}`
(e.g. `<root>/swot/d2/{day}/ocn/iw`), `soba_matchups listing` writes one `run-day` line per day
whose folder does not exist yet, and each line runs one day (a Slurm job-array task, see
`scripts/slurm/`). A day without any reference file writes nothing and stays in the next listing.

## 3. File naming

```
<SAFE name without .SAFE>__IMG<NNN>__<PRODUCT>.json     WV: one Item per imagette
<SAFE name without .SAFE>__<PRODUCT>.json               IW, EW, SM: one Item per scene
<RCM product title>__<PRODUCT>.json                     RCM: one Item per scene
<RADARSAT-2 scene name>__<PRODUCT>.json                 RADARSAT-2: one Item per scene
```

Example (SAFE `S1B_WV_OCN__2SSV_20200101T011231_20200101T012925_019616_02512F_8F63`,
imagette 4, HY-2B HSCAT at 25 km from KNMI):

```
S1B_WV_OCN__2SSV_20200101T011231_20200101T012925_019616_02512F_8F63__IMG004__KNMI_HSCAT_HY2B_25KM.json
```

| Part | Meaning |
| --- | --- |
| SAFE name | Parent product, as named in the archive. |
| `IMG<NNN>` | Imagette number from the measurement file name, padded to three digits. |
| `PRODUCT` | Label of the reference product: provider, instrument, platform and resolution. It comes from the product table `REFERENCE_PRODUCTS` in `soba_matchups.config` and is written to `manifest.reference_product`. The decimal point of the resolution is written `P`. |

Product label by recipe:

| `instrument` / `platform` / `resolution` | `PRODUCT` |
| --- | --- |
| `hscat` / `hy-2b` / `25km` | `KNMI_HSCAT_HY2B_25KM` |
| `hscat` / `hy-2c` / `25km` | `KNMI_HSCAT_HY2C_25KM` |
| `hscat` / `hy-2d` / `25km` | `KNMI_HSCAT_HY2D_25KM` |
| `ascat` / `metop-a` / `25km` | `KNMI_ASCAT_METOPA_25KM` |
| `ascat` / `metop-a` / `12.5km` | `KNMI_ASCAT_METOPA_12P5KM` |
| `ascat` / `metop-b` / `25km` | `KNMI_ASCAT_METOPB_25KM` |
| `ascat` / `metop-b` / `12.5km` | `KNMI_ASCAT_METOPB_12P5KM` |
| `ascat` / `metop-b` / `5.7km` | `KNMI_ASCAT_METOPB_5P7KM` |
| `ascat` / `metop-c` / `12.5km` | `KNMI_ASCAT_METOPC_12P5KM` |
| `karin` / `swot` / `2km` | `PODAAC_SWOT_KARIN_L2_WINDWAVE_<release>`, for example `PODAAC_SWOT_KARIN_L2_WINDWAVE_D2`: the release the run read (recipe key `swot_release`); the CRID (`PGD2`, `PID2`) and file version of each granule are in `reference_version` |
| `alti` / `cci` / `l2p` | `ESACCI_SEASTATE_L2P_V<release>`, for example `ESACCI_SEASTATE_L2P_V5` (all CCI altimeter missions of the root) |
| `alti` / `c3s` / `l2p` | `C3S_WAVE_L2P_INTERIM` (all C3S altimeter missions of the root; no release in the label) |
| `alti` / `cmems` / `l3` | `CMEMS_WAV_L3_ALTI_VAVH` (all CMEMS altimeter missions of the root; no release in the label) |
| `buoy` / `ndbc-tao-cmems` / `point` | `INSITU_NDBC_TAO_CMEMS_WIND` (NDBC buoys, TAO moorings and the CMEMS in situ buoys in neither) |
| `buoy_waves` / `cmems-cersat` / `point` | `INSITU_CMEMS_WAVE_CERSAT` (the wave buoys of the CERSAT/SIAM daily files of the CMEMS in situ wave collection) |
| `sailing_drone_wind` / `pmel_erddap` / `point` | `INSITU_PMEL_SAILING_DRONE_WIND` (the wind of the Saildrone and Oshen sailing drones of NOAA PMEL's ERDDAP; the platform is the source folder of `reference_root`) |

An IW scene matched to HY-2B HSCAT is named
`S1A_IW_OCN__2SDH_20250415T070725_20250415T070754_058764_0747A0_F658__KNMI_HSCAT_HY2B_25KM.json`.

An RCM GRD scene matched to HY-2B HSCAT is named
`RCM2_OK2266695_PK2487505_7_SC30MD_20230320_235803_HH_HV_GRD__KNMI_HSCAT_HY2B_25KM.json`.

A RADARSAT-2 acquisition matched to HY-2B HSCAT is named
`RS2_20250928_052734_SCNA_VV_VH_RAW_33846655__KNMI_HSCAT_HY2B_25KM.json`.

The same WV imagette matched to SWOT is named
`S1D_WV_OCN__2SSV_20260622T213558_20260622T214335_003354_005E47_1F38__IMG010__PODAAC_SWOT_KARIN_L2_WINDWAVE_PID0.json`.

The processing version of the reference files is not part of the name. The Item
records it per granule (`reference_version`).

The SAFE name already holds the product type (`OCN__2S`, `SLC__1S`), so the same
convention applies to every collection.

## 4. Reference points per SAR image

One Item per imagette holds every reference observation that passes the matching
rule in section 8: a measured cell, inside the footprint, within the time tolerance. Nothing is dropped for quality or ice flags, and nothing is reduced to a
single best point, except for the altimeter fallback of section 8.

- Points are grouped by reference granule in `sarmatchup:matchups` (section 7), with
  one group and one asset per granule.
- `sarmatchup:n_coloc_points` is the total. `sarmatchup:delta_diff_time_minutes_min`
  and `_max` summarise the signed time differences.
- An imagette without a point has no Item.
- Choosing one point per imagette, for example the one nearest the centre, is a
  downstream step. The footprint is the Item geometry, and each point has its position
  and time difference. The distance to the centre is not stored.

## 5. Mandatory STAC variables

STAC 1.0.0 requires these fields in an Item. Each was removed in turn from a real
Item and the result checked with stac-validator 4.2.2 against the STAC 1.0.0 Item
schema.

| Field | STAC 1.0.0 | Value here |
| --- | --- | --- |
| `stac_version` | required | `1.0.0` |
| `type` | required | `Feature` |
| `id` | required | local hash |
| `geometry` | required | `Polygon` or `MultiPolygon` |
| `bbox` | required (every Item has a geometry) | bounds of `geometry` |
| `properties` | required | object |
| `properties.datetime` | required key; `null` is accepted when `start_datetime` and `end_datetime` are both set (removing `end_datetime` is refused) | `null`, with the interval |
| `links` | required | `[]` |
| `assets` | required | object |
| `assets.*.href` | required | absolute `file:` URI |
| `stac_extensions` | optional | `[]` |
| `assets.*.type`, `roles`, `title` | optional | set on every asset |

The `sarmatchup:*` properties and everything under `sarmatchup:matchups` are not
required by STAC, and no schema checks them. If an Item links to a collection, the
STAC specification also requires its `collection` field. Our Items have no such link
yet (section 1).

The same Item with only `stac_version` set to `1.1.0` also passes (one Item tested).

## 6. Item

### Core fields

| Field | Value |
| --- | --- |
| `type` | `Feature` |
| `stac_version` | `1.0.0` |
| `stac_extensions` | `[]`. No extension schema is claimed. |
| `id` | `local_` plus a SHA-256 of the SAFE name and the measurement file's path inside the SAFE. Deterministic and unique per imagette. Not a CDSE UUID, and not equal to the file name. For an IW, EW or SM scene, a SHA-256 of the SAFE name and `scene`, so the id does not depend on whether the archive was given; for an RCM scene, the same with the product title; for a RADARSAT-2 scene, `eodms_` and the same with its scene name. |
| `geometry` | Imagette footprint in WGS84, `Polygon` or `MultiPolygon`. Positions are `[longitude, latitude]`, the GeoJSON order that STAC requires. |
| `bbox` | `[west, south, east, north]`, the bounds of `geometry`. |
| `properties.datetime` | `null`. The interval is in `start_datetime` and `end_datetime`. |
| `properties.start_datetime`, `end_datetime` | Imagette acquisition interval, UTC, from the `firstMeasurementTime` and `lastMeasurementTime` attributes of the OCN file (in parquet mode, the imagette's `ContentDate` in `WVImagettes`). For an IW, EW or SM scene, the product's `ContentDate` in the daily parquet file; for an RCM or RADARSAT-2 scene, its EODMS `acquisitionStartDate` and `acquisitionEndDate`. |
| `assets` | Source files, see section 9. |
| `links` | `[]`. No catalogue or collection URL is invented. |

A footprint that crosses the dateline remains one imagette, stored as a
`MultiPolygon` cut at ±180°. Its `bbox` is the bounds of that geometry,
`[-180, south, 180, north]`. `stac-check` 1.14 reports such a box as one that
"belts the globe".

### Properties

All project properties use the `sarmatchup:` prefix. They borrow names from the
SAR Matchup draft and do not claim compliance with it.

| Field | Meaning |
| --- | --- |
| `sarmatchup:sar_platform` | SAR platform, for example `sentinel-1a`, or `rcm-1`, `rcm-2`, `rcm-3`, or `radarsat-2`. |
| `sarmatchup:sar_instrument_mode` | `WV`, `IW`, `EW` or `SM`, from the SAFE name (an `S1_` to `S6_` beam name is `SM`). RCM: the beam of the product title, for example `SC50MB` or `SCLNA`. RADARSAT-2: the catalogue's beam (`position`), for example `SCWA` or `U15W2`. |
| `sarmatchup:sar_product_type` | `OCN`, `SLC` or `GRD` (RCM: `SLC` or `GRD`; RADARSAT-2: `RAW`). |
| `sarmatchup:sar_safe` | Full parent SAFE name; for RCM, the product title; for RADARSAT-2, the scene name (section 1). |
| `sarmatchup:other_instrument` | Reference source, for example `HY-2B HSCAT` or `SWOT KaRIn`. For the CCI, C3S and CMEMS altimeters, the missions of the Item joined by ` + `, for example `Jason-3 altimeter + Sentinel-3 A altimeter`. For buoys, the sources of the Item joined the same way, among `NDBC buoy`, `TAO mooring` and `CMEMS in situ`; for wave buoys, `CMEMS in situ wave`; for sailing drones, the makers of the Item joined the same way, `Saildrone`, `Oshen` or `Oshen + Saildrone`. |
| `sarmatchup:other_type` | `scatterometer` for ASCAT and HSCAT, `altimeter` for SWOT KaRIn and the CCI, C3S and CMEMS altimeters, `in_situ` for buoys, wave buoys and sailing drones. |
| `sarmatchup:other_geometry_type` | `MultiPoint`: the reference observations are points, given by `ref_lon` and `ref_lat`, not a swath outline. |
| `sarmatchup:searching_window_hours` | Time tolerance in hours, applied on each side of the acquisition interval. |
| `sarmatchup:lib_version` | `soba_matchups` version. |
| `sarmatchup:n_coloc_points` | Number of retained associations across all granule groups. |
| `sarmatchup:delta_diff_time_minutes_min`, `_max` | Smallest and largest signed point time difference in this Item. |
| `sarmatchup:imagette_index` | Imagette number from the measurement file name. WV only: absent from an IW, EW or SM Item (a scene). |
| `sarmatchup:measurement_name` | Name of the imagette NetCDF file. For an IW, EW or SM scene, the `-ocn-` NetCDF file of the archive SAFE, or `null` when the archive was not given or does not hold it. Always `null` for a GRD, SLC or RCM scene, whose product holds one image per polarization, and for a RADARSAT-2 acquisition, which has no file. |
| `sarmatchup:polarization` | The product's polarizations, from the SAFE name: `VV` or `HH` (single, `SV` / `SH`; every WV product), `VV+VH` or `HH+HV` (dual, `DV` / `DH`; most IW and EW products), or the one channel of a partial dual-polarization product (`HH`, `VV`, `HV`, `VH` in the name). An OCN product is processed on the co-polarization (the first one). RCM: the channels of the title joined by `+`, for example `HH+HV`, `CH+CV` (compact polarization) or `HH+HV+VH+VV`. RADARSAT-2: the catalogue's `polarization` joined the same way, for example `HH+HV` or `HH+VV+HV+VH`. |
| `sarmatchup:sar_orbit_direction` | IW, EW, SM, RCM and RADARSAT-2 only: the pass direction the SAR angles (RCM: the edge distances) rest on, `ascending` or `descending` (`null` when there is none). Absent from WV Items. |
| `sarmatchup:sar_orbit_direction_source` | IW, EW, SM, RCM and RADARSAT-2 only: `slice motion` (checked by the datatake's other slices) or `catalogue` (the `orbitDirection` attribute alone, unchecked; see section 8). Always `catalogue` for RCM and RADARSAT-2. Absent from WV Items. |
| `sarmatchup:sar_look_side` | RADARSAT-2 only: `right` or `left`, the catalogue's `lookOrientation` (`null` when it has none). The radar looks 90° clockwise of `sar_ground_heading` when right, counter-clockwise when left. Absent from other Items. |
| `sarmatchup:matchups` | Array of granule groups, section 7. |

`sarmatchup:n_coloc_points` counts associations, not distinct coordinates. Two
observations at one location stay two associations. Repeated identical associations
are discarded by their `record_id`.

## 7. Granule groups

Each object in `sarmatchup:matchups` describes one reference granule.

| Field | Meaning |
| --- | --- |
| `reference_asset` | Key of this granule in `assets`. |
| `reference_file` | Original granule file name. |
| `reference_source` | Validated `source` attribute (KNMI); `SWOT KaRIn` for SWOT; `<mission> altimeter` for CCI, C3S and CMEMS, one per reference file; the mission is the file's `platform` attribute, for example `Sentinel-3 A altimeter` (CCI) or `HaiYang-2B altimeter` (CMEMS). Buoys: `NDBC buoy`, `TAO mooring` or `CMEMS in situ`; wave buoys: `CMEMS in situ wave`; sailing drones: the maker the file states, `Saildrone` or `Oshen`. |
| `reference_version` | KNMI: `software_identification_wind` attribute, as a string. SWOT: processing level and version from the file name, for example `PID0_01`. CCI: dataset release from the file's `references` attribute and the `fv` number of the name, for example `v4.0_fv01`. C3S: the same, for example `v5.0_fv01`. CMEMS: product release from the file's `product_version` attribute and the generation stamp of the name, for example `v6.0_g20241221T050553`. Buoys: the program that wrote the file (`get_ncei_data 0.1.0`, `get_tao_data 0.1.0`), or for CMEMS in situ the channel and format, for example `013_030 history format 2.0`. Wave buoys: `CERSAT/SIAM daily files, rep` or `CERSAT/SIAM daily files, nrt`. Sailing drones: the program that wrote the drone-year file, from its `history`, for example `get_sailing_drone 0.1.0`. |
| `reference_resolution` | KNMI: `pixel_size_on_horizontal` attribute, for example `12.5 km`. SWOT: the recipe's resolution, `2 km`, since the file has no such attribute. CCI, C3S and CMEMS: `1 Hz`, the sampling of the points. Buoys and sailing drones: `point`. |
| `reference_platform` | Buoys and sailing drones (not wave buoys, whose platform is the point field `platform_id`): the station, site or platform code, for example `41046`, `T0N140W`, `6200001`; for a sailing drone the drone, for example `sd1036` or `oshenPC1`. |
| `reference_platform_type` | Buoys: the CMEMS platform type code, `MO` (moored) for NDBC and TAO, and for CMEMS that of the file name, `MO` or `DB` (drifting). Sailing drones: `sailing drone`, the file's `platform_type`. |
| `points` | Matched observations, section 8. |

For buoys a group is one station-year file (NDBC, TAO) or one CMEMS netCDF file, so one platform
can have two groups in an Item: a CMEMS history file and its monthly file, for example.

## 8. Points

### Common fields

| Field | Meaning |
| --- | --- |
| `record_id` | SHA-256 of the imagette id, the reference file checksum and the original flat cell index. |
| `ref_row_0based` | Row index in the reference NetCDF. |
| `ref_cell_0based` | Cross-track cell index in the reference NetCDF. |
| `ref_time_utc` | Observation time, UTC. |
| `ref_lon` | Longitude in degrees east, in [-180, 180). |
| `ref_lat` | Latitude in degrees north. |
| `delta_diff_time_minutes` | Observation time minus the imagette midpoint, in minutes. Positive means the observation is later. |
| `sar_distance_to_coast` | Distance in km from the point to the nearest ocean coast, read from the NASA GSFC grid named by the recipe key `distance_to_coast_file`. Negative over land. Null when the key is not set or the grid cannot be read; the run goes on and the manifest says why. |
| `sar_incidence_angle` | Incidence angle of the SAR acquisition at the point, in degrees from the local vertical. Computed by the `s1-geometry`. |
| `sar_elevation_angle` | Off-nadir angle measured at the satellite, in degrees (the ESA OCN convention), from `s1-geometry`. It is not an angle at the point, and it is not 90 degrees minus the incidence. |
| `sar_ground_heading` | Heading of the SAR track at the point, in degrees clockwise from north, from `s1-geometry`. |
| `sar_ground_heading_uncertainty` | Uncertainty of the heading in degrees. WV: the p95 of the `s1-geometry` WV heading error, 0.4. IW, EW, SM: the library's latitude- and hemisphere-dependent uncertainty of its IW heading model at the point. RCM: 0.15, `null` above 57° of latitude (section 8). RADARSAT-2: 0.15, `null` for a footprint centred outside 51° S to 57° N (section 8). |
| `sar_wv_subswath` | WV subswath of the imagette the model placed the point on, 1 or 2. It agrees with the `wv1` or `wv2` in the measurement file name; a point where it or the imagette number disagrees gets null angles. WV only: absent from IW, EW and SM points, which the incidence and elevation angles place across the swath. |
| `sar_distance_to_along_track_edge` | IW, EW, SM only. Distance in m from the point to the nearer along-track edge of the scene footprint (the near or far range line), great circle on a sphere of radius 6371008.8 m, the footprint's edges straight between its four corners. `null` when the point has no SAR angles' geometry (outside the footprint). |
| `sar_distance_to_cross_track_edge` | IW, EW, SM only. Distance in m from the point to the nearer cross-track edge (the first or last line), computed the same way. |

The SAR angle fields (incidence, elevation, heading, heading uncertainty, subswath) are null for a point outside the product footprint, which the library does not extrapolate to (for example an altimeter point kept by the 30 km fallback of section 8), and for every point of a product the library cannot handle. The run goes on in both cases; the products it could not handle are listed in `manifest.sar_angles.errors`.

### KNMI fields (ASCAT, HSCAT)

| Field | Meaning |
| --- | --- |
| `wind_speed` | m s-1 |
| `wind_direction_to` | Degrees, direction the wind blows toward. |
| `quality_flag` | Original numeric flag, `null` if not finite. |
| `ice_probability` | Original `ice_prob`, `null` if not finite. No unit conversion. |

### SWOT fields

| Field | Meaning |
| --- | --- |
| `swh_karin` | Significant wave height, m. |
| `swh_karin_qual` | Quality flag of the wave height, original integer. |
| `swh_karin_uncert` | Wave height uncertainty, m. |
| `wind_speed_karin`, `wind_speed_karin_2` | The two KaRIn wind speeds, m s-1. |
| `wind_speed_karin_qual`, `wind_speed_karin_2_qual` | Quality flags of the two wind speeds, original integers. |
| `dynamic_ice_flag`, `rain_flag` | Original integer flags. |

### ALTI CCI fields

| Field | Meaning |
| --- | --- |
| `swh` | Significant wave height from the altimeter retracker, without cross-mission bias correction, m. |
| `swh_adjusted` | Significant wave height, bias corrected, m. |
| `swh_denoised` | Significant wave height, bias corrected and denoised (EMD denoising by Quilfen et al.), m. |
| `swh_uncertainty` | Theoretical uncertainty from speckle noise and sampling in the 1 Hz average, m. |
| `swh_quality_level` | Quality of the wave height: 0 undefined, 1 bad, 2 acceptable, 3 good. Original integer. |
| `swh_rejection_flags` | Flags raised when the quality level was lowered, original integer bit mask: 1 too few valid values, 2 validity, 4 sea ice, 8 rms outlier, 16 outlier test. |
| `sea_ice_fraction` | Fraction of sea ice in the water, 1. |

### ALTI C3S fields

The C3S interim files are CCI Sea State L2P files, written as the days arrive. A point has the CCI
fields above except `swh_uncertainty`, which the files do not carry.

### ALTI CMEMS fields

| Field | Meaning |
| --- | --- |
| `VAVH` | Significant wave height, bias corrected and filtered, calibrated against buoys (Sepulveda et al., 2015), m. |
| `VAVH_UNFILTERED` | Significant wave height, bias corrected, calibrated against buoys (Sepulveda et al., 2015), m. |
| `WIND_SPEED` | Equivalent 10 m wind speed derived from the altimeter, bias corrected relative to a reference mission, m s-1. |

### Buoy fields (NDBC, TAO, CMEMS in situ)

Every buoy point has every field below. A field a source has no equivalent for is `null`. Values
are copied as the source gives them: nothing is converted to 10 m and nothing is filtered.

| Field | Meaning | NDBC (NCEI) | TAO | CMEMS in situ |
| --- | --- | --- | --- | --- |
| `wind_speed` | Wind speed at the anemometer height, m s-1. | `wind_speed`, as NDBC published it | `wind_speed` (delayed mode where it exists) | `WSPD` at the first depth level holding one, else `hypot(WSPE, WSPN)` |
| `wind_direction_from` | Direction the wind blows from, degrees clockwise from north. | `wind_direction` | `wind_direction` | `WDIR`, else `WTODIR` + 180, else from `WSPE`/`WSPN` |
| `anemometer_height` | m above the surface. | `anemometer_height` | `anemometer_height` | `-DEPH` of the level used; `null` for 0 (height lost) or beyond 100 m |
| `wind_speed_qc`, `wind_direction_qc` | Original integer QC flag; the scale is the source's. | QARTOD: 1 pass, 2 not evaluated, 3 suspect, 4 fail, 9 missing | 0 unknown, 1 good, 2 probably good, 3 questionable, 4 bad, 5 adjusted | OceanSITES/CMEMS: 1 good ... 9 missing |
| `wind_speed_qc_detail`, `wind_direction_qc_detail` | NDBC test that fired: `"0"` none, else its letter. | ✓ | `null` | `null` |
| `wind_speed_released`, `wind_direction_released` | `true` when NDBC released the value, `false` when withheld. | ✓ | `null` | `null` |
| `wind_speed_mode`, `wind_direction_mode` | Data mode. | `null` | `D` delayed, `R` real time | the file's data mode: `R`, `D` or `M` |
| `wind_speed_withdrawn`, `wind_direction_withdrawn` | `true` for a real-time value the delayed-mode file no longer holds. | `null` | ✓ | `null` |
| `wind_speed_bias_suspect` | `true` for real-time speeds of a 2020–2025 deployment (NDBC advisory DM 09.26-11). | `null` | ✓ | `null` |
| `position_source` | How the position was given. | `gps`, `nominal` or `nominal_whole_degree` | `gps` or `nominal` | `precise` (the record's own fix), `record` (its own position) or `file` (the file's single position) |
| `position_qc` | Position QC flag. | `gps_qc` | `null` | `POSITION_QC` |
| `position_offset_km` | Distance from the nominal mooring position, km. | ✓ | ✓ | `null` |

Which buoys are read:

- **NDBC:** the station-years of `get_ncei_data` under `<reference_root>/ncei/ncei_concat/wind`.
  Only buoys: NDBC numbers buoys with digits (`41046`). Land stations, named with letters
  (`bura1`), are left out and listed in `manifest.reference_selection`.
- **TAO:** the site-years of `get_tao_data` under `<reference_root>/tao/tao_concat`.
- **CMEMS in situ:** files of `INSITU_GLO_PHYBGCWAV_DISCRETE_MYNRT_013_030` under the recipe's
  `cmems_insitu_root` whose index row lists `WSPD` or both `WSPE` and `WSPN`, chosen from the
  dataset's `index_{history,monthly,latest}.txt`. Only buoys: the `MO` and `DB` types, and of
  those only platforms whose file states `source` = `moored surface buoy` or
  `drifting surface float`. `MO` also holds oil platforms, coastal and land masts, lightships
  and generic `mooring`s (mostly coastal stations), and `DB` ice buoys and `unknown` drifters;
  all of these are left out, as are ships (`FB`, `TS`), saildrones (`SD`) and tide gauges (`TG`). A platform is left out when its code is an NDBC station id (case-insensitive), a
  TAO site code, or a TAO or NDBC WMO number, also in its seven-digit CMEMS form (`5200013` is
  WMO `52013`). A monthly file is read only for records after the platform's history file ends,
  a latest file only after both, so no record is read twice. A platform distributed by two
  regions is read once, from `GL`.

### Wave buoy fields (CMEMS in situ waves, CERSAT/SIAM)

Reference `buoy_waves`, separate from the wind buoys. `reference_root` is the `wind_wave` folder of the
CERSAT provider tree: `rep/<year>/<day of year>/cmems_wave_*.parquet` (reprocessed) and
`nrt/<year>/<day of year>/cmems_wave_*.parquet` (near real time). A daily file holds every platform
of the day, so it is one reference granule and the platform is a field of each point. Every
platform in the files is read. Nothing is filtered or converted: empty heights, fill values such as
`99999` or `-7999`, and negative heights reach the Items, with their flags, for the curation to
decide.

| Field | Meaning | Source column |
| --- | --- | --- |
| `platform_id` | The platform of the record, for example `cw1300131` (`rep`) or `1301000` (`nrt`). | `id` |
| `swh` | Significant wave height, m, as the CERSAT/SIAM files give it. `null` when the record has none. | `swh` |
| `swh_rejection_flag` | The CERSAT/SIAM bit-coded flag, as given. | `swh_rejection_flag` |
| `vhm0`, `vhm0_qc` | Spectral significant wave height, m, and its CMEMS quality flag. | `VHM0`, `VHM0_QC` |
| `position_qc`, `time_qc` | CMEMS quality flags of the position and the time. | `POSITION_QC`, `TIME_QC` |
| `sensor_level` | Level index of the record in its file. | `z` |
| `data_mode` | `rep` or `nrt`, the tree the record was read from. | the folder |

The two trees overlap (`nrt` from July 2022 on has days that `rep` also holds). Where a
`nrt` record has the same platform, time and level as a `rep` record, the `rep` one is used and
the `nrt` one is not read. The platform ids of the two trees differ in form for some platforms
(`cw1300131` against `1301000`); they are written as the files give them. The files of the day
before and the day after the requested days are read too, so an imagette near midnight finds the
records within its time tolerance. The manifest's `reference_selection` gives the number of files
read per tree and the days read.

### Sailing drone fields (NOAA PMEL ERDDAP, get_sailing_drone)

Reference `sailing_drone_wind`, wind only. `reference_root` holds one folder per source, and the
recipe's `platform` names the source: `pmel_erddap` reads
`<reference_root>/pmel_erddap/pmel_erddap_concat/<drone>_<YYYY>.nc`, one CF trajectory file
(contiguous ragged array) per drone and calendar year, written by `get_sailing_drone` from NOAA
PMEL's ERDDAP; the mirror beside it (`pmel_erddap/pmel_erddap`) is not read. One file is one
reference granule: a drone, `reference_platform`, with every record of its source datasets that
year. A file is read when its year and its `time_coverage_start` / `time_coverage_end` attributes
meet the requested days, and when it has a wind variable; `start_date` and `stop_date` select the
days the records fall in. A file whose `source` attribute is not the recipe's `platform` is refused.

The files keep each source dataset's own variable names, so the wind has six naming conventions,
by maker and period. The wind of a record comes from the first convention, in this order, that
holds both a speed and a direction at that record; `wind_variable` names it.

| Order | Variables | Maker, years | Speed | Direction |
| --- | --- | --- | --- | --- |
| 1 | `UWND_MEAN`, `VWND_MEAN` | Saildrone 2017-2025 | `hypot(u, v)` | `atan2(-u, -v)`, in [0, 360) |
| 2 | `WIND_SPEED_MEAN`, `WIND_FROM_MEAN` | Saildrone 2020-2025 | as given | as given |
| 3 | `wind_speed`, `wind_dir` | Saildrone 2017-2020 | as given | as given |
| 4 | `wind_speed_world_filtered`, `wind_direction_world_filtered` | Saildrone 2026 | as given | as given |
| 5 | `wind_speed_mean`, `wind_from_direction_mean` | Oshen 2025 | as given | as given |
| 6 | `wind_speed_mean_motion_corrected`, `wind_from_direction_mean_motion_corrected` | Oshen 2026 | knots x 1852/3600 | as given |

The conventions agree where they overlap: on the records holding both 1 and 2, the speeds differ
by a median 0.0024 m/s, and the directions by a median 0.026 degrees (the 5.7 million of them
above 1 m/s).
Choosing by record, not by file, matters: 92,662 records have only convention 2. Over the whole
archive (2017 to 2026-12-10) the records read match the producer's own count of records with a
wind, 11,408,225, year by year.

Speeds are converted by the `units` the file states (`m s-1`, `m_per_sec`, `knot`); an unknown
unit is an error, and a speed with no `units` takes the convention's own (m s-1, knots for 6).

| Field | Meaning | Source |
| --- | --- | --- |
| `wind_speed` | Wind speed at the anemometer height, m s-1. | the convention used; knots converted |
| `wind_direction_from` | Direction the wind blows from, degrees clockwise from north. | the convention used |
| `ref_anemometer_height` | m above the surface; `null` where the file states none anywhere (10.7% of records: `sd1005`/`sd1006` 2017-2018, the 2019 Arctic `sd1033`-`sd1037` and `sd1041`, most of `sd3002`). No nominal value is assumed, nor one taken from another year of the same drone: the installed height changes between missions (`sd1036`: 4.9 m in 2021, 3.3 m in 2023). | `WIND_MEASUREMENT_HEIGHT_MEAN` or `wind_measurement_height_filtered` where the record has one, else the `installed_height` (Saildrone) or `sensor_height` (Oshen) attribute stated for the anemometer in that file: on the two wind variables used, else on another variable of the same anemometer (the other conventions' wind variables, `WWND_MEAN`, `GUST_WND_MEAN`, `wind_gust_filtered`, `wind_speed_of_gust`) |
| `ref_anemometer_height_source` | Where `ref_anemometer_height` comes from: the per-record variable (`WIND_MEASUREMENT_HEIGHT_MEAN`), or `<variable>.<attribute>` for a stated installation (`UWND_MEAN.installed_height`, `GUST_WND_MEAN.installed_height`, `wind_speed_mean.sensor_height`). `null` when the height is. | the adapter |
| `wind_variable` | The two variables the wind came from, for example `UWND_MEAN/VWND_MEAN`. | the convention used |
| `source_dataset` | The PMEL ERDDAP dataset of the record, for example `sd1036_hurricane_2024`. | the file's `dataset`, by trajectory |
| `wind_qc` | OceanSITES flag, as given: 0 missing, 1 highest quality, 2 default, 3 adjusted, 4 lower quality, 5 sensor failed. `null` without one. | `WND_QC` (2017-2020 missions only) |
| `wind_dm` | Data mode, as given: 1 real-time, 5 delayed-mode. `null` without one. | `WND_DM` (2017-2020 missions only) |
| `ref_air_temperature` | Air temperature, degree_C. | `TEMP_AIR_MEAN`, else `air_temperature_filtered`, else `air_temperature_mean` |
| `ref_relative_humidity` | Relative humidity, percent (0-100). | `RH_MEAN`, else `relative_humidity_filtered`, else `relative_humidity_mean` (Oshen, which states units `1` but writes 0-100) |
| `ref_air_pressure` | Air pressure at the sensor, hPa, not reduced to sea level. | `BARO_PRES_MEAN`, else `baro_pressure_filtered`, else `air_pressure_mean` |
| `ref_sea_water_temperature` | Bulk sea water temperature, degree_C, from the shallowest sensor holding one. | `TEMP_DEPTH_HALFMETER_MEAN`, `rbr_coda_t_temperature_filtered`, `TEMP_CTD_RBR_MEAN`, `TEMP_CTD_MEAN`, `TEMP_SBE37_MEAN`, `sbe37_temperature_filtered`, `sea_surface_temperature_mean`, `sst_mean`, in that order |
| `ref_<quantity>_height` | The height of the sensor the value came from, m above the surface, negative below it (`-0.5` for a thermistor 0.5 m deep). `null` without a value, or where the file states no height. | the `installed_height` (Saildrone) or `sensor_height` (Oshen) attribute of that variable |

Nothing is converted to 10 m: the `ref_` fields carry what a conversion needs, the anemometer
height and, for a stability-dependent one (COARE, for example), the air temperature, humidity,
pressure and sea temperature of the record with the height or depth of each sensor. Each comes
from the first of its variables holding a value at the record, in the order above, as the wind
does; units are checked, not converted, since all are already in degree_C, percent and hPa. Over
the whole archive they are present for 90.6% (air temperature and humidity), 87.5% (pressure) and
92.1% (sea temperature) of the wind records, 97 to 99% for Oshen. The infrared skin temperatures
of the files are uncompensated and are not read.

A record is read when it has a time, a position and a wind; nothing is filtered for its value
or its flags, and nothing is converted to 10 m. The anemometer of an Oshen C-Star is at
0.65 m against 3.2 to 5.2 m for a Saildrone, so an Oshen speed reads about 17 to 18% lower in
the same wind. A file can hold two source datasets of one period (a mission and its `_LWR`
dataset): records that share a time are all kept, and `source_dataset` tells them apart.
`ref_row_0based` is the record's position in the file's `obs` dimension. The manifest's
`reference_selection` gives the source, the years and files read, the drones, and the files left
out (outside the days, or without a wind variable).

### SAR angles of an IW, EW or SM scene

Everything comes from the daily parquet rows (`Name`, `GeoFootprint`, `Attributes`) and from
`s1-geometry`.

- **Pass direction (ascending or descending):** consecutive slices of one datatake (same
  mission, mode and datatake id in the SAFE name, ordered by start time) follow the flight, so
  the footprint moves north on an ascending pass and south on a descending one. Steps of
  0.05° of latitude or less are ignored. A product takes the direction of its remaining steps
  to the slices before and after it when they agree; one step is enough. A lone slice takes
  the catalogue's `orbitDirection`. A slice with neighbours whose steps disagree or are all
  below 0.05° is at the **turning latitude** and is rejected (see below).
- **Rejected scenes:** a scene with candidate cells whose along-track and cross-track edges
  cannot be told apart gives no Item, and is listed with its reason in the manifest's
  `scenes_rejected_geometry`: at the turning latitude, a footprint that is not four corners
  (for example clipped by the catalogue at 85.05° N), no pass direction (a lone slice with no
  catalogue direction), a lone slice whose footprint tilt contradicts the catalogue direction or
  is ambiguous, or a footprint `s1-geometry` reads in another direction than the pass once its
  corners are in the library's order (some SM scenes).
- **Footprint tilt (lone slices):** the range lines follow the ground track, whose bearing
  (`heading_from_lat` at the footprint's mean latitude) leans one way on an ascending pass and
  the other way on a descending one, about 24° apart at low latitude. The direction is the one
  whose bearing (modulo 180°) an edge follows best; when the two fits differ by less than 5° the
  tilt is ambiguous. Against the slice motion (S1A/S1C/S1D, 2025-04-10 → 17 and 2026-11-01 →
  08) it agreed on 99.6% of the unambiguous IW products (2% ambiguous) and 95% of EW ones (7%
  ambiguous). On the lone slices of those weeks it agreed with the catalogue on 264 of 264
  unambiguous IW ones, and disagreed on 17 of 123 EW ones: such checks reject about 0.1% of
  IW products and 1 – 2% of EW ones.
- **How much is rejected:** on those two weeks, every reason together rejected 0.7% of IW
  products (21 of 3,171 and 22 of 3,053) and 5.9% of EW ones (69 of 1,182, 62 of 1,048), nearly
  all poleward of 70°: mostly footprints `s1-geometry` reads in another direction (IW 0.5%,
  EW 3%), then lone slices (IW 0.1%, EW 1.6 – 2%) and the turning latitude (IW < 0.1%,
  EW 0.8 – 1.1%). Only scenes with candidate cells are tested in a run.
- **Slices published twice:** ESA publishes some slices twice (same start, two checksums). They
  count as one slice for the motion, at their mean latitude; otherwise a twin at the same
  latitude would leave the first or last slice of a datatake without a direction.
  - The manifest counts the first case (`discovery.orbit_direction_from_slices`), lists every
    product whose catalogue direction disagreed (`discovery.orbit_direction_corrected`) and every
    product whose direction is the catalogue's alone (`discovery.orbit_direction_from_catalogue`).
  - Each Item gives `sarmatchup:sar_orbit_direction` and `sarmatchup:sar_orbit_direction_source`;
    `sar_metadata.json` gives each product's `OrbitDirection` and `OrbitDirectionSource`.
  - A direction from the catalogue alone is checked against the footprint tilt (below): if it
    were wrong, near and far range would swap, incidence would be wrong by several degrees and
    the heading by about 160°, and the library would not notice, since the corners are ordered
    for that direction and it reads it back. The catalogue is least reliable on S1C EW.
  - The last slice of a datatake just past the turning latitude has only its previous step,
    which can be on the other side of the turn, so it can take the wrong direction.
  - Checked against the OCN files' `owiHeading`. On S1B IW/EW, January 2021, the slice motion
    was right on all 2,569 products that had one, and the catalogue was wrong on 14. On S1A/S1C,
    April 2025, the slice motion was wrong on 4 of 1,188, and the catalogue on 82: 73 of them S1C
    EW, about one in five.
- **Heading:** `heading_from_lat(lat, direction)` at each point, with its uncertainty
  `sar_ground_heading_uncertainty(lat)`. The library's heading depends only on latitude and pass
  direction.
- **Incidence and elevation:** `estimate_incidence_elevation(corners, lon, lat, mode)`, with for
  SM the beam of the SAFE name (`beam="S1"` to `"S6"`). The library reads the pass direction, and
  so which edges are the range lines, from the vertex order. So the corners are put in its
  standard order, built from their positions for the pass direction: last-near, first-near,
  first-far, last-far. The range lines are the pair of opposite edges most parallel to the
  flight. The flight's bearing (the library's heading at the scene's mean latitude) only has to
  be within 45°, so the roles hold near the turning latitude, where that heading is
  extrapolated. The radar looks right of the flight, so near range is the range line on the
  left.
  - The catalogue's own order cannot be used. On S1A/S1B it is one corner off for ascending
    passes, which the library misreads on about a quarter of ascending EW footprints, and S1C
    uses yet another order.
  - With the standard order the library read the right direction on every S1B IW and EW scene of
    January 2021, and on 72 of 80 SM scenes.
  - When it still reads another direction (some SM scenes), the scene is rejected.
  - The same happens when the swath width the library measured differs by more than 10% from the
    scene's own across-track width (near-range line to far-range line): it then measured across
    the wrong pair of edges. On the runs below this flagged 6 of about 1,870 products, 5 of
    which the direction rule already left without incidence.
- **Footprint:** the catalogue cuts footprints at the dateline (sometimes at 179.99999°) and adds
  two vertices where a scene crosses longitude 0. The pieces are joined in cyclic order and the
  added vertices dropped, so the library gets the four corners. In the Item geometry a cut at
  179.99999° is moved onto 180° exactly, so the matching joins the two pieces across the
  dateline and a point on the cut is not lost in the gap between them. A footprint that is not four
  corners is rejected.
- **Distances to the edges:** with the corners in that order, each point inside the footprint
  gets its great-circle distance in metres to the nearer range line
  (`sar_distance_to_along_track_edge`) and to the nearer of the first and last lines
  (`sar_distance_to_cross_track_edge`).
- All these cases are listed in `manifest.sar_angles.errors`.

Checked against the `owiIncidenceAngle` and `owiHeading` grids of the OCN files the archive
holds, at the cell nearest each point (within 2 km). This was a check only: the Items use the
model, never the files.
- **Runs:** IW and EW on 2025-04-15 (S1A + S1C) and 2021-01-01 to 07 (S1B); SM over January
  2021 (S1A + S1B, tested on the older `daily_parquet_files`, since `daily_parquet_files_v2` lists
  no SM product yet). All against HY-2B HSCAT.

| Mode | Where | Points | Incidence error, median / p95 / max | Heading error, median / p95 / max |
| --- | --- | --- | --- | --- |
| IW | latitude below 50° | 9,941–10,546 | 0.57–0.72 / 1.29–1.90 / 2.15° | 0.32–0.40 / 0.89–1.05 / 2.16° |
| IW | 50° and above | 6,725 | 0.54–0.65 / 1.51–1.67 / 4.07° | 1.00–1.23 / 2.20–3.14 / 6.69° |
| EW | latitude below 50° | 3,433 | 1.50 / 2.46 / 2.77° | 0.52 / 1.71 / 2.53° |
| EW | 50° and above | 19,740 | 2.00–2.12 / 4.69–5.20 / 9.27° | 2.38–2.95 / 6.03–6.63 / 21.41° |
| EW | across the dateline | 743 | 3.38 / 7.12 / 8.92° | 2.21 / 6.45 / 7.08° |
| SM | latitude below 50° | 735 | 0.74 / 0.87 / 0.98° | 0.26 / 1.05 / 14.27° |
| SM | 50° and above | 71 | 0.71 / 1.23 / 1.39° | 2.81 / 4.01 / 4.15° |

Ranges are over the two IW or EW runs.
- **Heading outliers:** the largest EW heading errors are near the pole, where the library's EW
  heading (a documented extrapolation of its IW model) is weakest. The SM maximum comes from cells
  of one OCN file whose `owiHeading` reads 0–10° while the rest of the scene reads 191°.

Coverage:

| Run | Points | With incidence | With heading | Directions from slices / corrected |
| --- | --- | --- | --- | --- |
| IW, 2025-04-15 | 8,632 | 8,597 (99.6%) | all | 395 of 418 products / 9 |
| IW, 2021-01-01 to 07 | 15,572 | 14,965 (96.1%) | all | 978 of 1,008 / 0 |
| EW, 2025-04-15 | 7,668 | 7,643 (99.7%) | all | 115 of 126 / 6 |
| EW, 2021-01-01 to 07 | 22,399 | 22,207 (99.1%) | all | 212 of 238 / 6 |
| SM, January 2021 | 901 | 846 (93.9%) | all | 12 of 135 / 0 |

The incidence is missing where the library could not invert the footprint (IW 2021: 17
products) or, for SM, still read another direction (5 products). The angles are recorded as the
model gives them, never clipped.

### SAR fields of an RCM scene

RCM points carry the same fields as IW, EW and SM points plus `sar_angles_extrapolated`, all
from `s1-geometry`'s RCM model (`s1_geometry.rcm`, `estimate_rcm_angles`). It needs the four
catalogue corners, the catalogue pass direction and the beam of the title, nothing else. It was
validated against the annotations of 1,689 RCM L1 products (3 satellites, 39 beams, up to 57°
of latitude).

- **Heading:** the flight direction is the footprint's along-track edges, the family most
  parallel to RCM's ground track, so it does not depend on the vertex order. At each point the
  model adds the turn across the swath from the converging meridians. Error against the L1
  geolocation grid: 0.08° RMSE over every sampled point. `sar_ground_heading_uncertainty` is
  0.15 (its p95), and `null` above 57° of latitude, where nothing is validated.
- **Incidence and elevation:** each beam has a cubic profile across the swath (0 on the near
  range line, 1 on the far one), calibrated on the L1 annotations: 0.08° RMSE for incidence
  and 0.07° for elevation, leave-one-product-out, on the 9 beams with 50 or more products.
  `sar_incidence_angle_uncertainty` and `sar_elevation_angle_uncertainty` are that RMSE for the
  point's beam, `null` for a beam with fewer than 5 calibration products. A beam with no
  profile (39 have one; on 2025-09-10 only SC100MHVC/HVD lacked it) leaves both angles `null`,
  and the product is listed in `manifest.sar_angles.errors`.
- **`sar_angles_extrapolated`:** `true` when the point lies more than 10° of latitude outside
  its beam's calibration data, `false` otherwise, `null` without incidence. The incidence error
  grows with latitude, and 36% of the catalogue lies above 67°. On 2025-09-10, 48% of matched
  points were extrapolated and 57% were above 57°.
- **`sar_angles_coarse`** is `false` whenever there are angles. The coarse estimate belongs to
  the Sentinel-1 model.
- **The catalogue's `incidenceAngle` is not used.** It is one value per beam *mode*, not per
  scene: 52 for both SC50MA (18.9–46.1° across the swath) and SC50MC (34.2–54.9°), and 0 on
  every SC50ME product.
- **Edge distances:** `sar_distance_to_along_track_edge` and `sar_distance_to_cross_track_edge`
  are computed as for IW, EW and SM. The along-track edges are the ones the RCM model picked.
- **Points with null angles:** the model works in a flat frame tangent at the scene's centre.
  At high latitude that frame departs from the footprint's straight lon/lat edges, so a point
  just inside the footprint can fall outside the model's own footprint. Such a point keeps its
  edge distances, its angles are null, and the product is listed in `manifest.sar_angles.errors`.
  On 2025-09-10 this happened to 26 of 21,807 points, all above 62°.
- **No rejection:** the pass direction comes from the catalogue alone (an RCM product has no
  datatake slices to check it against). No scene is rejected on the Sentinel-1 footprint
  reading, so `scenes_rejected_geometry` stays empty. A product without a pass direction or
  without four corners keeps null fields and is listed in `manifest.sar_angles.errors`.

### SAR fields of a RADARSAT-2 scene

RADARSAT-2 points carry the RCM fields plus `sar_angles_anchor`, from `s1-geometry`'s RADARSAT-2
model (`s1_geometry.rs2`, `add_rs2_angles`). Its inputs are the four catalogue corners, the
catalogue pass direction, the look side (`lookOrientation`), the beam (`position`) and, for a
beam without calibration, the catalogue's `incidenceAngle`. No product is opened.

- **Heading:** the flight direction is the footprint's along-track edge family, in a
  great-circle frame on the unit sphere, and the turn across the swath comes from the converging
  meridians. Against the L1 geolocation grids of the 540 archive products tied to a record, the
  error is 0.017° RMSE at the scene centre and 0.085° over every sampled point (0.041° on the 13
  left-looking products). `sar_ground_heading_uncertainty` is 0.15, its p95, for a footprint
  centred between 51° S and 57° N, which is the latitude span of the archive. Elsewhere it is
  `null`, and the heading is still written.
- **Above 80° no angles:** the model tells the along-track edges from the across-track ones by
  the circular-orbit azimuth. That azimuth is undefined beyond the orbit's turning latitude
  (81.4° for RADARSAT-2). It was checked against the direction of the datatake itself (the
  bearing from one scene's centre to the next scene's, for contiguous records of one beam and
  pass, 2009-2026). By the footprint's highest latitude, the wrong pair is picked on under 1% of
  the footprints up to 80°, 3.3% at 80-81° and 42-73% beyond. The right picks still agree to
  0.1-0.45° (median). A footprint reaching beyond 80° therefore keeps every angle field `null`
  (4.2% of the catalogue) and is listed in `manifest.sar_angles.errors` as a warning.
- **Incidence and elevation, calibrated beams** (`sar_angles_anchor` `beam`): the model places
  the satellite with a height harmonic of the argument of latitude and carries one measured
  far-edge elevation per beam. Only the ScanSAR beams SCWA (534 products), SCWB, SCNA and SCNB
  (two each) have one. For SCWA the leave-one-product-out RMSE is 0.074° for incidence and 0.063°
  for elevation, and these are `sar_incidence_angle_uncertainty` and
  `sar_elevation_angle_uncertainty`. The other three beams have no held-out figure, so their
  uncertainties are `null`. `sar_angles_extrapolated` is `true` more than 10° of latitude
  outside the beam's calibration data.
- **Incidence and elevation, other beams** (`sar_angles_anchor` `catalogue`): the far-edge
  incidence is the catalogue's integer `incidenceAngle` plus 0.55°. That offset was measured on
  the four ScanSAR beams (0.41-0.72°), never on the beams it is applied to. The result is an
  estimate, not a calibration: `sar_angles_extrapolated` is always `true` and both uncertainties
  are 0.3°, the width of the integer's quantisation. A beam with neither a calibration nor a
  catalogue value keeps its heading and edges, and the product is listed in
  `manifest.sar_angles.errors` as a warning.
- **Look side:** it decides which range line is near. A scene without one keeps its heading
  and edges but no incidence, and is listed as a warning.
- **`sar_angles_coarse`** is `false` whenever there are angles.
- **Edge distances** are computed as for RCM, along the edges the RADARSAT-2 model picked.
- **Points with null angles:** a point inside the catalogue footprint that the model places
  outside its own keeps its edge distances. Its angles are null, and the product is listed in
  `manifest.sar_angles.errors`.

### Matching rule

```
imagette_start - tolerance < observation_time < imagette_end + tolerance
```

For every reference, an observation matches when it is inside this time window and strictly
inside the footprint of the same imagette. For IW, EW and SM the imagette is the scene: its footprint
and its `ContentDate` interval; for RCM and RADARSAT-2, its footprint and acquisition start and end. The dateline is not a footprint boundary: a cell at
179.9° and a cell at -179.9° both match a footprint that straddles it. Quality and ice flags are
recorded, never used to filter. Where a reference differs:

- **SWOT:** the time test is made on each line's time (shared by the line's pixels) and the
  footprint test on each pixel's centre. A run reads one release, the recipe key
  `swot_release` (`D0` or `D2`), from the folders `PG<release>` (ground reprocessing) and
  `PI<release>` (forward processing) under `reference_root`, either of which may be missing:
  one file per cycle and pass, from `PG` when the pass is in both (same processor), then the
  highest version number. Releases are never mixed: AVISO moved the forward processing from
  PID0 to PID2 at cycle 059 pass 130 (2026-11-17), so a pass can be in D0 and in D2, and each
  release is matched by its own run into its own folder (section 2). The CRID and version of
  each granule are in `reference_version`, for example `PGD2_01` or `PID2_01`.
- **ALTI (CCI, C3S and CMEMS):** all points inside the footprint are kept. If none is inside, the
  tool keeps one point: among those within 30 km of the imagette's OSW cell centre (for an IW or
  EW scene, the centroid of its footprint) and inside
  the time window, the one closest in time to the imagette midpoint, over all missions and files.
- **Buoys:** every record of a buoy inside the footprint and the time window is kept, so a buoy
  reporting every 10 minutes gives about six points per imagette at a 30 minute tolerance.
  Choosing the record nearest the imagette midpoint is a downstream step. `start_date` and
  `stop_date` select the days the records fall in, not the days the files start on.
- **Wave buoys:** the same, over all the platforms of the daily files, kept with their flags
  and without any value filter. A `nrt` record is left out only when a `rep` record has the same
  platform, time and level.
- **Sailing drones:** the same as buoys: every wind record of a drone inside the footprint and
  the time window is kept, so a Saildrone reporting every minute gives up to about sixty points
  per imagette at a 30 minute tolerance, and an Oshen every two minutes about thirty.

## 9. Assets

| Key | Points to | Role | Type | Checksum |
| --- | --- | --- | --- | --- |
| `sar` | The imagette NetCDF in the SAR archive. For an IW, EW or SM scene, its NetCDF when the archive holds it; otherwise the SAFE folder (no `type`), or the bare SAFE name when no archive was given. For an RCM scene, its product folder when the archive holds it, otherwise its title (no `type`). For a RADARSAT-2 scene, the archive product folder processed from it when `sar_archive_root` holds one, titled with its name; otherwise its EODMS record (`thisRecordUrl`, `.../rapi/record/Radarsat2RawProducts/<record id>`), titled with the EODMS title (no `type`) | `data` | `application/x-netcdf` | none |
| `sar_manifest` | The SAFE `manifest.safe` | `metadata` | `application/xml` | `sarmatchup:sha256` |
| `reference_001`, `reference_002`, ... | Each contributing reference granule | `data` | `application/x-netcdf`, `application/gzip` for `.nc.gz`, or `application/vnd.apache.parquet` for the buoy station-years | `sarmatchup:sha256` |

Every `href` is an absolute `file:` URI. The reference `href` starts with the recipe's
`reference_root`, so it names the real file only if `reference_root` is the real path.
In a container, bind the KNMI tree at its real path and use that path as
`reference_root`. The tool copies no data into the output folder.

## 10. Run files

- `diagnostics.json`: for each imagette and reference granule, the number of
  candidate and retained cells.
- `sar_metadata.json`: the SAFEs and imagettes read from the archive, with the
  identity of each input file.
- `manifest.json`: the resolved recipe, the checksum and size of every input,
  `reference_product` (the label in the file names), `reference_versions` (each version used in the run), `reference_cells` (cells read from the reference files that carry a measurement), counts, the matching rules,
  `distance_to_coast` (status, identity of the grid file, error text if any),
  `sar_angles` (the `s1-geometry` version used and the products it could not handle),
  known limitations, and the checksum of every output file. Reference inputs carry
  the `source`, `version` and `resolution` read from the file, not the requested ones.
  Buoy runs add `reference_selection`: the three source folders, the number of files read from
  each, the NDBC land stations left out, the number of CMEMS platforms of each non-buoy type
  (`cmems_types_left_out`), the `MO`/`DB` platforms that are not buoys with their `source`
  (`cmems_not_buoys_left_out`), the CMEMS platforms already read elsewhere with the reason
  (`NDBC station in NCEI`, `TAO site`, `TAO site T0N140W (WMO number)`, ...), the CMEMS
  platforms read from another region, and the files the CMEMS index lists but the disk lacks.
  Files with no wind record in the requested days are in `reference_files_skipped`, as are the
  altimeter and SWOT files that cannot be opened (a damaged file); a file that opens but is
  wrong still stops the run.
  `schema_version` is 28: `sar_platform` can be `rs2`. A RADARSAT-2 run (section 1) has the shape
  of an RCM run, with `discovery.source` `eodms_rs2_daily_parquet` and, with an archive,
  `discovery.archive_products_unreadable`; its Items carry `sarmatchup:sar_look_side` and its
  points `sar_angles_extrapolated` and `sar_angles_anchor` (section 8). Since 27, a reference granule whose header starts on `stop_date`, less than an
  hour after midnight, is kept in the run that reads its folder instead of failing it (KNMI files
  a granule under the day of its name, e.g. `hscat_20240524_235912_hy_2b__28043_..._l2.nc` in
  `2024/145` starts at 2024-05-25 00:02:13, and the next day's folder does not hold it); the
  manifest lists them in `reference_files_starting_after_stop_date`. Since 26, a GRD run keeps one resolution per acquisition. When products of a
  better resolution (H, then M, then F) of the same mission and datatake cover the whole time
  span of a GRD product (SAFE name times), it is left out and listed in
  `discovery.grd_superseded` with the products that cover it; the manifest counts them in
  `grd_superseded`. CDSE lists EW GRDH and GRDM of the same acquisitions until 2021-02; it lists
  no IW GRDM since 2020-06-30. MetOp-A ASCAT 25 km and 12.5 km are reference products
  (`KNMI_ASCAT_METOPA_25KM`, `KNMI_ASCAT_METOPA_12P5KM`). Since 25, the manifest gives `sar_platform` (`sentinel-1` or `rcm`), and an
  RCM run (section 1) records `sar_mode` `null`, `discovery.source` `eodms_daily_parquet`,
  `discovery.sar_beams`, `discovery.duplicates_dropped` (the repeats of one acquisition segment
  left out, each with the product kept) and `discovery.sar_archive_root` as a list. RCM points
  carry `sar_angles_extrapolated` (section 8). Since 24,
  IW, EW and SM points also carry `sar_incidence_angle_uncertainty`
  and `sar_elevation_angle_uncertainty` (degrees), s1-geometry's empirical uncertainty of the
  angles (68th percentile of the difference to ESA L2 OCN angles). Since 23, IW, EW and SM
  points carry `sar_angles_coarse`, true when the
  footprint width is just outside s1-geometry's orbit-altitude band and the angles are its
  coarse estimate (satellite distance clamped to the band); those products are listed in
  `sar_angles.coarse`. Since 22, `product_type = "SLC"` also matches IW, EW and SM SLC scenes, one
  Item per SLC SAFE linking its SAFE folder (MPC cache), like GRD. Since 21,
  `product_type = "GRD"` matches the IW, EW and SM Level-1 GRD
  scenes (GRDH, GRDM, GRDF, standard class; the `_COG.SAFE` copies are not read), one Item
  per GRD SAFE linking its SAFE folder in the MPC cache, `sarmatchup:sar_product_type` `GRD`.
  Since 20, only standard products are read (class `S`: `OCN__2S`, `SLC__1S`);
  CDSE also lists annotation products (class `A`), next to their standard twins during the S1D
  commissioning (2025-11 to 2026-04), which gave duplicated Items. Names with a partial
  dual-polarization code (`HH`, `VV`, `HV`, `VH`: one channel of a dual-polarization acquisition,
  e.g. `S1C_IW_OCN__2SVV_...`) are read, `sarmatchup:polarization` being that channel. A product
  whose name cannot be decoded is listed in `discovery.safes_skipped` instead of stopping the run.
  Since 19, IW, EW and SM Items no longer carry `sarmatchup:imagette_index` nor,
  on their points, `sar_wv_subswath` (WV only); their points give
  `sar_distance_to_along_track_edge` and `sar_distance_to_cross_track_edge` (m);
  `sarmatchup:polarization` is the product's own (`VV+VH` for an `SDV` product, was `VV`);
  scenes whose along-track and cross-track edges cannot be told apart (turning latitude, not
  four corners, no pass direction, footprint read in another direction) are rejected and listed
  in `scenes_rejected_geometry` with their reason; `sar_archive_layout` selects the provider
  tree, recorded in `discovery.sar_archive_layout`. Since 18, SWOT runs read one release (`recipe.swot_release`, D0 or D2, ground
  processing preferred over forward), which ends the SWOT label
  (`PODAAC_SWOT_KARIN_L2_WINDWAVE_D2`); schema 17 read one CRID (`swot_crid`, label `..._PID2`).
  Since 16, the manifest
  gives `sar_mode`, and IW, EW and SM runs write one Item per scene. Since 15, point values may be text or true/false, and granule groups may carry fields
  of their own (`reference_platform`). In IW, EW and SM runs, `discovery.imagettes_unavailable`
  lists scenes (one entry per SAFE whose measurement file the archive lacks) and
  `discovery.safes_skipped` the products whose footprint pieces do not form one polygon.
  They also give `discovery.orbit_direction_from_slices`, `discovery.orbit_direction_corrected`
  and `discovery.orbit_direction_from_catalogue` (the pass direction, section 8).

## 11. Validation status

`stac-check` 1.14.0 passes every Item against the STAC 1.0.0 Item schema. That check
covers the core fields only. The `sarmatchup:*` properties, the granule groups and the
points are not described by any schema, so no tool checks their content.

Messages from `stac-check` on a normal Item:

- File name differs from `id`. The name carries the SAFE, imagette and reference
  product, which the hash does not.
- `datetime` is `null`. The interval is in `start_datetime` and `end_datetime`, as
  STAC allows.
- "Coordinates may be in the wrong order". This is a heuristic that fires for any
  position with |longitude| > 90 and |longitude| > 2 × |latitude|. The order is
  `[longitude, latitude]`.
