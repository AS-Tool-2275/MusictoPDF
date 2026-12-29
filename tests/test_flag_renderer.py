from __future__ import annotations

import pytest

from scoreflow.engraving.flags import FLAG_GLYPHS, FlagDirection, FlagSpec


def test_smufl_flag_codepoints_are_mapped_for_both_directions():
    assert ord(FLAG_GLYPHS[(1, FlagDirection.UP)]) == 0xE240
    assert ord(FLAG_GLYPHS[(1, FlagDirection.DOWN)]) == 0xE241
    assert ord(FLAG_GLYPHS[(4, FlagDirection.UP)]) == 0xE246
    assert ord(FLAG_GLYPHS[(4, FlagDirection.DOWN)]) == 0xE247


def test_flag_spec_returns_directional_glyph():
    assert ord(FlagSpec(2, FlagDirection.DOWN).glyph) == 0xE243


def test_flag_spec_rejects_unsupported_count():
    with pytest.raises(ValueError):
        FlagSpec(5)
