from fabtop.graph import BRAILLE_BLANK, axis, bar, braille_area, gradient, nice_max


def test_braille_area_full_and_empty_columns():
    # 2 samples -> 1 cell; left column full, right column empty, 1 row of 4 levels
    assert braille_area([4, 0], rows=1, vmax=4) == [chr(BRAILLE_BLANK + 0x01 + 0x02 + 0x04 + 0x40)]


def test_braille_area_fills_from_the_bottom():
    top, bottom = braille_area([4, 4], rows=2, vmax=8)  # half height: only the bottom row is filled
    assert top == chr(BRAILLE_BLANK)
    assert bottom == chr(BRAILLE_BLANK + 0xFF)


def test_braille_area_small_values_still_show_a_dot():
    (line,) = braille_area([0.01, 0], rows=1, vmax=100)
    assert line == chr(BRAILLE_BLANK + 0x40)  # bottom-left dot


def test_bar_uses_eighth_blocks_top_first():
    assert bar(8, 16, rows=2) == [" ", "█"]
    assert bar(12, 16, rows=2) == ["▄", "█"]
    assert bar(0, 16, rows=2) == [" ", " "]


def test_nice_max():
    assert [nice_max(v) for v in (0, 0.5, 3, 7, 12, 99, 101)] == [1, 1, 5, 10, 20, 100, 200]


def test_gradient_endpoints():
    g = gradient(("#000000", "#ffffff"), 3)
    assert g == ["#000000", "#808080", "#ffffff"]


def test_axis_places_labels_left_middle_right():
    line = axis(20, [(0, "-2h"), (0.5, "-1h"), (1, "now")])
    assert len(line) == 20
    assert line.startswith("-2h")
    assert line.endswith("now")
    assert "-1h" in line
