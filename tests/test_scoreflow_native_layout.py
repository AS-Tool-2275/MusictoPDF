from scoreflow_native_layout import SystemBlock, layout_systems_sequentially


def test_places_staff_and_lyrics_as_one_sequential_block():
    result = layout_systems_sequentially(
        [
            SystemBlock("S1", 30, (8, 8), chord_lane_height_mm=5, gap_after_mm=4),
            SystemBlock("S2", 30, (8,), chord_lane_height_mm=5),
        ],
        page_height_mm=120,
        top_margin_mm=10,
        bottom_margin_mm=10,
    )
    first, second = result.placements
    assert first.page_number == second.page_number == 1
    assert first.lyric_bottom_mm <= second.top_mm + 1e-9
    assert first.staff_top_mm == first.top_mm + 5
    assert first.lyric_top_mm == first.staff_top_mm + 30


def test_scales_lyrics_only_when_needed_to_fit_remaining_page():
    result = layout_systems_sequentially(
        [
            SystemBlock("S1", 30, (10, 10), gap_after_mm=5),
            SystemBlock("S2", 30, (10, 10)),
        ],
        page_height_mm=110,
        top_margin_mm=10,
        bottom_margin_mm=10,
        minimum_lyric_scale=0.85,
    )
    first, second = result.placements
    assert first.lyric_scale == 1.0
    assert second.page_number == 1
    assert 0.85 <= second.lyric_scale < 1.0


def test_moves_complete_block_to_next_page_when_minimum_scale_is_not_enough():
    result = layout_systems_sequentially(
        [
            SystemBlock("S1", 35, (10, 10), gap_after_mm=5),
            SystemBlock("S2", 35, (10, 10), chord_lane_height_mm=8),
        ],
        page_height_mm=100,
        top_margin_mm=10,
        bottom_margin_mm=10,
        minimum_lyric_scale=0.85,
    )
    first, second = result.placements
    assert first.page_number == 1
    assert second.page_number == 2
    assert second.lyric_scale == 1.0


def test_reports_system_that_cannot_fit_even_on_empty_page():
    result = layout_systems_sequentially(
        [SystemBlock("OVERSIZE", 70, (20, 20), chord_lane_height_mm=10)],
        page_height_mm=100,
        top_margin_mm=10,
        bottom_margin_mm=10,
    )
    assert result.page_count == 1
    assert result.warnings
    assert "OVERSIZE" in result.warnings[0]


def test_empty_score_has_no_pages():
    result = layout_systems_sequentially(
        [], page_height_mm=100, top_margin_mm=10, bottom_margin_mm=10
    )
    assert result.placements == ()
    assert result.page_count == 0
