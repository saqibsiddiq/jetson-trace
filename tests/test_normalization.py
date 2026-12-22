import pytest

from trace_ingest import normalize as N


@pytest.mark.parametrize(
    "raw,lo,hi",
    [
        ("15–40 W", 15, 40),
        ("12-24 V", 12, 24),
        ("8~35V", 8, 35),
        ("7.5–15 W", 7.5, 15),
        ("-25 to 80 °C", -25, 80),
        ("−20–60 °C", -20, 60),
        ("10 W – 20 W", 10, 20),
    ],
)
def test_ranges(raw, lo, hi):
    unit = "°C" if "C" in raw else ("V" if "V" in raw else "W")
    a, b = N.parse_range(raw, unit)
    assert (a.value, b.value) == (lo, hi)


def test_range_min_greater_than_max_is_rejected():
    with pytest.raises(N.ParseError):
        N.parse_range("40–15 W", "W")


@pytest.mark.parametrize(
    "raw,unit,val",
    [
        ("1,792", "cores", 1792),
        ("2,070 TFLOPS", "TFLOPS", 2070),
        ("204.8", "GB/s", 204.8),
        ("-20 °C", "°C", -20),
        ("0.5 TB", "GB", 500),
        ("472 GFLOPS", "TFLOPS", 0.472),
        ("2,700 g", "g", 2700),
    ],
)
def test_quantities_and_unit_conversion(raw, unit, val):
    assert N.parse_quantity(raw, unit, unit_optional=True).value == val


@pytest.mark.parametrize(
    "raw,qual",
    [("≥ 20 W", "at least"), ("≤ 35 W", "at most"), ("± 5 V", "tolerance"), ("up to 60 W", "maximum")],
)
def test_operators_are_kept_as_qualifiers(raw, qual):
    p = N.parse_quantity(raw, raw.split()[-1])
    assert any(qual in q for q in p.qualifiers), p.qualifiers


def test_incompatible_unit_is_rejected_not_coerced():
    with pytest.raises(N.ParseError):
        N.parse_quantity("40 W", "GB")


@pytest.mark.parametrize("raw", ["Optional", "Yes/No", "", "TBD"])
def test_flag_does_not_guess(raw):
    with pytest.raises(N.ParseError):
        N.parse_flag(raw)


def test_explicit_no_is_false_and_yes_is_true():
    assert N.parse_flag("No").value is False
    assert N.parse_flag("Yes").value is True


def test_ethernet_speeds():
    assert N.parse_ethernet_speed("1GbE").value == 1
    assert N.parse_ethernet_speed("25GbE").value == 25
    assert N.parse_ethernet_speed("100 Mbps").value == 0.1


def test_dimensions_keep_printed_order():
    a, b, c = N.parse_dimensions("115 × 41 × 227.2 mm")
    assert (a.value, b.value, c.value) == (115, 41, 227.2)


def test_basis():
    p = N.parse_basis("INT8 TOPS (sparse, Base)")
    assert p.value == "INT8; sparse" and "applies to: base" in p.qualifiers
    assert N.parse_basis("INT8 TOPS (dense)").value == "INT8; dense"
    assert N.parse_basis("FP4 TFLOPS").value == "FP4; sparsity not stated"


def test_wrapped_cells_are_joined():
    assert N.clean("Max AI Performance, Super mode\n(TOPS)") == "Max AI Performance, Super mode (TOPS)"


@pytest.mark.parametrize(
    "parser,args",
    [
        (N.parse_quantity, ("1,5 W", "W")),
        (N.parse_range, ("12 W–24 V", "V")),
        (N.parse_quantity, ("32 Gb/s", "GB/s")),
        (N.parse_integer, ("1,2",)),
    ],
)
def test_no_implicit_unit_or_locale_guess(parser, args):
    with pytest.raises(N.ParseError):
        parser(*args)
