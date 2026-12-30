"""Tests for the isolated HOMR MusicXML adapter."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest
from unittest.mock import patch

from PIL import Image

from scoreflow.recognition.homr_engine import (
    HomrConfig,
    HomrExecutionError,
    HomrMusicRecognitionEngine,
    _parse_musicxml,
)
from scoreflow.source import analyze_source


def make_page():
    image = Image.new("RGB", (400, 300), "white")
    output = BytesIO()
    image.save(output, format="PNG")
    return analyze_source(output.getvalue(), "homr-fixture.png").pages[0]


class HomrMusicXmlAdapterTests(unittest.TestCase):
    def test_parses_pitch_duration_tie_and_approximate_imgpos_as_review_observation(self):
        page = make_page()
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <score-partwise version="4.0">
          <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
          <part id="P1"><measure number="1">
            <attributes><divisions>4</divisions></attributes>
            <!-- imgpos: 120, 80 -->
            <note>
              <pitch><step>F</step><alter>1</alter><octave>4</octave></pitch>
              <duration>2</duration><tie type="start"/>
              <voice>1</voice><staff>1</staff>
              <type>eighth</type><dot/>
              <accidental>sharp</accidental>
            </note>
            <!-- imgpos: 180, 90 -->
            <note><rest/><duration>4</duration><voice>1</voice><staff>1</staff><type>quarter</type></note>
          </measure></part>
        </score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "page.musicxml"
            path.write_text(xml, encoding="utf-8")
            result = _parse_musicxml(path, page, radius=5)

        self.assertEqual(len(result.symbols), 2)
        note, rest = result.symbols
        self.assertEqual(note.pitch.step, "F")
        self.assertEqual(note.pitch.octave, 4)
        self.assertEqual(note.pitch.alter, 1)
        self.assertEqual(note.duration.quarter_units, 1 / 2)
        self.assertTrue(note.tie_start)
        self.assertEqual(note.dots, 1)
        self.assertEqual(note.staff_index, 1)
        self.assertEqual(note.confidence, 0.0)
        self.assertTrue(rest.is_rest)
        self.assertEqual(rest.duration.quarter_units, 1)
        self.assertEqual(note.onset, 0)
        self.assertEqual(rest.onset, 1 / 2)
        self.assertTrue(any("approximate attention points" in item for item in result.warnings))

    def test_backup_and_forward_use_one_shared_measure_cursor_across_voices(self):
        page = make_page()
        xml = """<score-partwise version="4.0">
          <part id="P1"><measure number="1">
            <attributes><divisions>4</divisions></attributes>
            <!-- imgpos: 30, 40 -->
            <note><pitch><step>C</step><octave>4</octave></pitch>
              <duration>8</duration><voice>1</voice><staff>1</staff></note>
            <backup><duration>8</duration></backup>
            <forward><duration>4</duration></forward>
            <!-- imgpos: 90, 100 -->
            <note><pitch><step>E</step><octave>4</octave></pitch>
              <duration>4</duration><voice>2</voice><staff>1</staff></note>
          </measure></part>
        </score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "cursor.musicxml"
            path.write_text(xml, encoding="utf-8")
            result = _parse_musicxml(path, page, radius=5)

        self.assertEqual(len(result.symbols), 2)
        self.assertEqual(result.symbols[0].onset, 0)
        self.assertEqual(result.symbols[1].onset, 1)
        self.assertEqual([item.voice for item in result.symbols], ["1", "2"])

    def test_divisions_are_inherited_across_measures_and_updated_in_place(self):
        page = make_page()
        xml = """<score-partwise version="4.0">
          <part id="P1">
            <measure number="1">
              <attributes><divisions>2</divisions></attributes>
              <!-- imgpos: 30, 40 -->
              <note><pitch><step>C</step><octave>4</octave></pitch>
                <duration>2</duration><voice>1</voice></note>
            </measure>
            <measure number="2">
              <!-- imgpos: 50, 60 -->
              <note><pitch><step>D</step><octave>4</octave></pitch>
                <duration>2</duration><voice>1</voice></note>
              <attributes><divisions>4</divisions></attributes>
              <!-- imgpos: 70, 80 -->
              <note><pitch><step>E</step><octave>4</octave></pitch>
                <duration>4</duration><voice>1</voice></note>
            </measure>
          </part>
        </score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "divisions.musicxml"
            path.write_text(xml, encoding="utf-8")
            result = _parse_musicxml(path, page, radius=5)

        self.assertEqual(len(result.symbols), 3)
        self.assertEqual([item.duration.quarter_units for item in result.symbols], [1, 1, 1])
        self.assertEqual([item.onset for item in result.symbols], [0, 0, 1])

    def test_flags_tuplets_slurs_lyrics_and_repeats_as_unsupported_semantics(self):
        page = make_page()
        xml = """<score-partwise><part id="P1"><measure number="1">
          <attributes><divisions>1</divisions></attributes>
          <!-- imgpos: 120, 80 -->
          <note>
            <pitch><step>C</step><octave>4</octave></pitch>
            <duration>1</duration><voice>1</voice><staff>1</staff><type>eighth</type>
            <time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>
            <lyric number="1"><text>Lạy</text></lyric>
            <notations><slur type="start" number="1"/></notations>
          </note>
          <barline location="right"><bar-style>light-light</bar-style><repeat direction="backward"/></barline>
        </measure></part></score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "unsupported.musicxml"
            path.write_text(xml, encoding="utf-8")
            result = _parse_musicxml(path, page, radius=5)

        blockers = [warning for warning in result.warnings
                    if warning.startswith("UNSUPPORTED_SEMANTIC:")]
        self.assertGreaterEqual(len(blockers), 4)
        self.assertTrue(any("<slur>" in warning for warning in blockers))
        self.assertTrue(any("<lyric>" in warning for warning in blockers))
        self.assertTrue(any("<time-modification>" in warning for warning in blockers))
        self.assertTrue(any("Repeats" in warning for warning in blockers))

    def test_rejects_multiple_parts_instead_of_dropping_part_identity(self):
        page = make_page()
        xml = """<score-partwise>
          <part id="P1"><measure number="1"/></part>
          <part id="P2"><measure number="1"/></part>
        </score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "multi-part.musicxml"
            path.write_text(xml, encoding="utf-8")
            with self.assertRaisesRegex(HomrExecutionError, "multiple parts"):
                _parse_musicxml(path, page, radius=5)

    def test_rejects_backup_that_crosses_measure_start(self):
        page = make_page()
        xml = """<score-partwise><part id="P1"><measure number="1">
          <attributes><divisions>4</divisions></attributes>
          <backup><duration>1</duration></backup>
        </measure></part></score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "underflow.musicxml"
            path.write_text(xml, encoding="utf-8")
            with self.assertRaisesRegex(HomrExecutionError, "crosses the beginning"):
                _parse_musicxml(path, page, radius=5)

    def test_skips_events_without_imgpos_instead_of_inventing_geometry(self):
        page = make_page()
        xml = """<score-partwise><part id="P1"><measure number="1">
        <attributes><divisions>1</divisions></attributes>
        <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
        </measure></part></score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "page.musicxml"
            path.write_text(xml, encoding="utf-8")
            result = _parse_musicxml(path, page, radius=5)
        self.assertEqual(result.symbols, ())
        self.assertTrue(any("without HOMR imgpos" in item for item in result.warnings))

    def test_rejects_imgpos_outside_source_raster(self):
        page = make_page()
        xml = """<score-partwise><part id="P1"><measure number="1">
        <!-- imgpos: 900, 900 -->
        <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
        </measure></part></score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "page.musicxml"
            path.write_text(xml, encoding="utf-8")
            with self.assertRaisesRegex(HomrExecutionError, "outside the source page"):
                _parse_musicxml(path, page, radius=5)

    def test_config_rejects_invalid_timeout(self):
        with self.assertRaises(ValueError):
            HomrConfig(timeout_seconds=0)

    def test_resolve_executable_reports_homr_readiness(self):
        engine = HomrMusicRecognitionEngine(HomrConfig(executable="homr"))
        with patch("scoreflow.recognition.homr_engine.shutil.which", return_value="/isolated/bin/homr"):
            self.assertEqual(engine.resolve_executable(), "/isolated/bin/homr")
        with patch("scoreflow.recognition.homr_engine.shutil.which", return_value=None):
            self.assertIsNone(engine.resolve_executable())

    def test_uv_builds_pinned_isolated_cpu_homr_command(self):
        engine = HomrMusicRecognitionEngine(HomrConfig(
            executable="uv",
            uv_python="3.12",
            uv_package_spec="homr[cpu]==1.0.0",
        ))
        command = engine.build_command("/usr/local/bin/uv", Path("/tmp/page-1.png"))
        self.assertEqual(command, [
            "/usr/local/bin/uv",
            "tool", "run",
            "--python", "3.12",
            "--from", "homr[cpu]==1.0.0",
            "--isolated",
            "homr",
            "/tmp/page-1.png",
        ])
        self.assertTrue(engine.uses_uv)
        self.assertFalse(engine.uses_uvx)

    def test_uvx_builds_pinned_isolated_cpu_homr_command(self):
        engine = HomrMusicRecognitionEngine(HomrConfig(executable="uvx"))
        command = engine.build_command("/usr/local/bin/uvx", Path("/tmp/page-1.png"))
        self.assertEqual(command[:7], [
            "/usr/local/bin/uvx", "--python", "3.12",
            "--from", "homr[cpu]==1.0.0", "--isolated", "homr",
        ])
        self.assertEqual(command[-1], "/tmp/page-1.png")
        self.assertTrue(engine.uses_uvx)

    def test_engine_invokes_isolated_cli_and_parses_its_output(self):
        page = make_page()
        xml = """<score-partwise><part id="P1"><measure number="1">
          <attributes><divisions>1</divisions></attributes>
          <!-- imgpos: 120, 80 -->
          <note><pitch><step>G</step><octave>4</octave></pitch>
            <duration>1</duration><voice>1</voice></note>
        </measure></part></score-partwise>"""
        with patch("scoreflow.recognition.homr_engine.shutil.which", return_value="/isolated/bin/homr"):
            with patch("scoreflow.recognition.homr_engine.subprocess.run") as run:
                def fake_run(args, *, cwd, **kwargs):
                    Path(cwd, "page-1.musicxml").write_text(xml, encoding="utf-8")
                    return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
                run.side_effect = fake_run
                result = HomrMusicRecognitionEngine(
                    HomrConfig(executable="homr")
                ).recognize_page(page)

        self.assertEqual(len(result.symbols), 1)
        self.assertEqual(result.symbols[0].pitch.step, "G")
        args, kwargs = run.call_args
        self.assertEqual(args[0][0], "/isolated/bin/homr")
        self.assertEqual(kwargs["timeout"], 900)
        self.assertTrue(kwargs["capture_output"])
        self.assertNotIn("shell", kwargs)

    def test_engine_invokes_uv_for_isolated_cpu_homr_and_parses_output(self):
        page = make_page()
        xml = """<score-partwise><part id="P1"><measure number="1">
          <attributes><divisions>1</divisions></attributes>
          <!-- imgpos: 120, 80 -->
          <note><pitch><step>A</step><octave>4</octave></pitch>
            <duration>1</duration><voice>1</voice></note>
        </measure></part></score-partwise>"""
        with patch("scoreflow.recognition.homr_engine.shutil.which", return_value="/usr/local/bin/uv"):
            with patch("scoreflow.recognition.homr_engine.subprocess.run") as run:
                def fake_run(args, *, cwd, **kwargs):
                    Path(cwd, "page-1.musicxml").write_text(xml, encoding="utf-8")
                    return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
                run.side_effect = fake_run
                engine = HomrMusicRecognitionEngine(HomrConfig(executable="uv"))
                result = engine.recognize_page(page)

        self.assertEqual(len(result.symbols), 1)
        self.assertEqual(result.symbols[0].pitch.step, "A")
        command = run.call_args.args[0]
        self.assertEqual(command[:7], [
            "/usr/local/bin/uv", "tool", "run", "--python", "3.12",
            "--from", "homr[cpu]==1.0.0",
        ])
        self.assertIn("--isolated", command)
        self.assertEqual(command[-2], "homr")
        self.assertTrue(command[-1].endswith("page-1.png"))
        self.assertEqual(run.call_args.kwargs["timeout"], 900)
        self.assertTrue(run.call_args.kwargs["capture_output"])
        self.assertNotIn("shell", run.call_args.kwargs)

    def test_engine_reports_missing_executable(self):
        page = make_page()
        with patch("scoreflow.recognition.homr_engine.shutil.which", return_value=None):
            with self.assertRaisesRegex(HomrExecutionError, "was not found"):
                HomrMusicRecognitionEngine(HomrConfig(executable="homr-missing")).recognize_page(page)

    def test_engine_surfaces_timeout_and_nonzero_exit(self):
        page = make_page()
        with patch("scoreflow.recognition.homr_engine.shutil.which", return_value="/isolated/bin/homr"):
            with patch(
                "scoreflow.recognition.homr_engine.subprocess.run",
                side_effect=subprocess.TimeoutExpired(["homr"], 5),
            ):
                with self.assertRaisesRegex(HomrExecutionError, "exceeded"):
                    HomrMusicRecognitionEngine(HomrConfig(timeout_seconds=5)).recognize_page(page)

            with patch(
                "scoreflow.recognition.homr_engine.subprocess.run",
                return_value=subprocess.CompletedProcess(["homr"], 3, stdout="", stderr="bad input"),
            ):
                with self.assertRaisesRegex(HomrExecutionError, "bad input"):
                    HomrMusicRecognitionEngine().recognize_page(page)


if __name__ == "__main__":
    unittest.main()
