from pathlib import Path

import pytest


def test_toml_recipe_preserves_legacy_keys_and_resolves_relative_paths(tmp_path):
    from soba_matchups.config import load_recipe

    (tmp_path / "reference").mkdir()
    (tmp_path / "esa").mkdir()
    recipe = tmp_path / "hscat.toml"
    recipe.write_text("""instrument = "hscat"
platform = "hy-2b"
resolution = "25km"
reference_root = "reference"
start_date = "2020-01-10"
stop_date = "2020-01-11"
sar_missions = ["S1A", "S1B"]
time_tolerance_minutes = 60
sar_archive_root = "esa"
output_dir = "run"
""")
    config = load_recipe(recipe)
    assert (config.instrument, config.platform, config.resolution) == ("hscat", "hy-2b", "25km")
    assert config.reference_root == tmp_path / "reference"
    assert config.output_dir == tmp_path / "run"
    assert config.sar_archive_root == tmp_path / "esa"
    recipe.write_text(recipe.read_text() + 'satellite = "hy-2b"\n')
    with pytest.raises(ValueError, match="satellite"):
        load_recipe(recipe)
    recipe.write_text(recipe.read_text().replace('satellite = "hy-2b"', "").replace("60", "nan"))
    with pytest.raises(ValueError, match="tolerance"):
        load_recipe(recipe)


def test_unsupported_product_is_not_silently_accepted(tmp_path):
    from soba_matchups.config import load_recipe

    example = Path(__file__).parents[1] / "examples/hscat.toml"
    recipe = tmp_path / "other.toml"
    recipe.write_text(example.read_text().replace('instrument = "hscat"', 'instrument = "ascat"'))
    with pytest.raises(ValueError, match="supported"):
        load_recipe(recipe)


PRODUCTS = [
    ("ascat", "metop-a", "25km", "3202"),
    ("ascat", "metop-a", "12.5km", "3202"),
    ("ascat", "metop-b", "25km", "3202"),
    ("ascat", "metop-b", "12.5km", "3301"),
    ("ascat", "metop-b", "5.7km", "3307"),
    ("ascat", "metop-c", "12.5km", "3203"),
    ("hscat", "hy-2b", "25km", "4008"),
    ("hscat", "hy-2c", "25km", "2202"),
    ("hscat", "hy-2d", "25km", "4006"),
]


@pytest.mark.parametrize("sensor,platform,resolution,version", PRODUCTS)
def test_available_knmi_products(local_recipe, sensor, platform, resolution, version):
    from soba_matchups.config import load_recipe

    text = local_recipe.read_text()
    for old, new in [
        ("hscat", sensor),
        ("hy-2b", platform),
        ("25km", resolution),
        ("2202", version),
    ]:
        text = text.replace(f'"{old}"', f'"{new}"')
    local_recipe.write_text(text)
    config = load_recipe(local_recipe)
    assert (config.instrument, config.platform, config.resolution) == (sensor, platform, resolution)


@pytest.mark.parametrize(
    "old,new",
    [
        ('platform = "hy-2b"', 'platform = "metop-d"'),
        ('resolution = "25km"', 'resolution = "12.5km"'),
        ('resolution = "25km"', 'resolution = "25km"\nreference_version = "2202"'),
    ],
)
def test_invalid_knmi_selection(local_recipe, old, new):
    from soba_matchups.config import load_recipe

    local_recipe.write_text(local_recipe.read_text().replace(old, new))
    with pytest.raises(ValueError, match="supported|reference_version"):
        load_recipe(local_recipe)


def test_a_recipe_needs_the_archive_the_parquet_folder_or_both(tmp_path):
    from soba_matchups.config import load_recipe

    for name in ("reference", "esa", "parquet"):
        (tmp_path / name).mkdir()
    base = """instrument = "hscat"
platform = "hy-2b"
resolution = "25km"
reference_root = "reference"
start_date = "2020-01-10"
stop_date = "2020-01-11"
sar_missions = ["S1A"]
time_tolerance_minutes = 60
output_dir = "run"
"""
    recipe = tmp_path / "r.toml"
    recipe.write_text(base)
    with pytest.raises(ValueError, match="sar_archive_root, sar_parquet_root, or both"):
        load_recipe(recipe)
    recipe.write_text(base + 'sar_archive_root = "esa"\n')
    config = load_recipe(recipe)
    assert config.sar_archive_root == tmp_path / "esa" and config.sar_parquet_root is None
    recipe.write_text(base + 'sar_parquet_root = "parquet"\n')
    config = load_recipe(recipe)
    assert config.sar_archive_root is None and config.sar_parquet_root == tmp_path / "parquet"
    recipe.write_text(base + 'sar_archive_root = "esa"\nsar_parquet_root = "parquet"\n')
    config = load_recipe(recipe)
    assert config.sar_archive_root and config.sar_parquet_root


def test_product_type_defaults_to_ocn_and_slc_needs_the_parquet_folder(tmp_path):
    from soba_matchups.config import load_recipe

    base = """instrument = "hscat"
platform = "hy-2b"
resolution = "25km"
reference_root = "reference"
start_date = "2020-01-10"
stop_date = "2020-01-11"
sar_missions = ["S1A"]
time_tolerance_minutes = 60
output_dir = "run"
"""
    (tmp_path / "reference").mkdir()
    (tmp_path / "parquet").mkdir()
    (tmp_path / "esa").mkdir()
    recipe = tmp_path / "r.toml"
    recipe.write_text(base + 'sar_archive_root = "esa"\n')
    assert load_recipe(recipe).product_type == "OCN"
    recipe.write_text(base + 'sar_archive_root = "esa"\nproduct_type = "SLC"\n')
    with pytest.raises(ValueError, match="SLC needs sar_parquet_root"):
        load_recipe(recipe)
    recipe.write_text(base + 'sar_parquet_root = "parquet"\nproduct_type = "SLC"\n')
    assert load_recipe(recipe).product_type == "SLC"
    recipe.write_text(base + 'sar_parquet_root = "parquet"\nproduct_type = "L1"\n')
    with pytest.raises(ValueError, match="product_type must be one of"):
        load_recipe(recipe)
    # SLC is also read per IW, EW or SM scene.
    scene = 'sar_parquet_root = "parquet"\nproduct_type = "SLC"\nsar_mode = "IW"\n'
    recipe.write_text(base + scene)
    assert load_recipe(recipe).product_type == "SLC"


def _karin(local_recipe, extra):
    local_recipe.write_text(
        local_recipe.read_text()
        .replace('instrument = "hscat"', 'instrument = "karin"')
        .replace('platform = "hy-2b"', 'platform = "swot"')
        .replace('resolution = "25km"', 'resolution = "2km"')
        + extra
    )
    return local_recipe


def test_swot_release_is_required_for_karin_and_checked(local_recipe):
    from soba_matchups.config import load_recipe

    original = local_recipe.read_text()
    assert load_recipe(_karin(local_recipe, 'swot_release = "D2"\n')).swot_release == "D2"
    local_recipe.write_text(original)
    with pytest.raises(ValueError, match="swot_release is required for instrument 'karin'"):
        load_recipe(_karin(local_recipe, ""))


@pytest.mark.parametrize("value", ['"PID2"', '"d2"', '"D1"', '["D0", "D2"]'])
def test_swot_release_must_be_d0_or_d2(local_recipe, value):
    from soba_matchups.config import load_recipe

    with pytest.raises(ValueError, match="swot_release must be one of"):
        load_recipe(_karin(local_recipe, f"swot_release = {value}\n"))


def test_swot_release_is_rejected_for_other_instruments(local_recipe):
    from soba_matchups.config import load_recipe

    local_recipe.write_text(local_recipe.read_text() + 'swot_release = "D0"\n')
    only = "swot_release is required for instrument 'karin' and only"
    with pytest.raises(ValueError, match=only):
        load_recipe(local_recipe)
