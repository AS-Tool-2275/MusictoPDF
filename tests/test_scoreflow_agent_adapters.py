import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scoreflow_agents import AgentContext
from scoreflow_agents.adapters import (
    build_runtime_handlers, _musicxml_integrity_report,
    _resolve_confirmed_musicxml_baseline, _apply_tv_layout_contract,
    _protected_music_event_signature, _engraving_annotation_signature,
    _lyric_assignment_signature, _qa_gate_states,
    _music_model_note_anchor_guard, _music_model_note_anchor_signature,
    _music_model_lyric_mapping_index, _music_model_chord_mapping_index,
    _music_model_harmony_identity_signature,
)
from scoreflow_agents.pipeline import SCORE_FLOW_TASKS, build_scoreflow_orchestrator


class RuntimeAdapterTests(unittest.TestCase):

    def test_research_agent_is_skipped_without_provider_and_does_not_claim_research(self):
        with tempfile.TemporaryDirectory() as directory:
            context = AgentContext(run_id="research-skip", task_name="knowledge_research",
                inputs={"scoreflow": {"workdir": directory}}, dependencies={})
            result = build_runtime_handlers(omr_runner=None)["knowledge_research"](context)
        self.assertEqual(result["status"], "SKIPPED")
        self.assertEqual(result["report"]["research_state"], "NO_PROVIDER")

    def test_research_agent_passes_findings_to_curator_without_self_verifying(self):
        seen = {}
        def provider(request):
            seen.update(request)
            return {"provider": "test-provider", "findings": [{
                "topic_key": "musicxml.test", "claim": "Claim",
                "source_title": "W3C source", "source_urls": ["https://www.w3.org/TR/prov-dm/"],
                "source_authority": "normative", "evidence_type": "normative_spec",
                "evidence_excerpt": "Evidence", "curation_status": "VERIFIED_BY_PROVIDER",
            }]}
        with tempfile.TemporaryDirectory() as directory:
            context = AgentContext(run_id="research-test", task_name="knowledge_research",
                inputs={"scoreflow": {"workdir": directory}}, dependencies={})
            result = build_runtime_handlers(omr_runner=None, knowledge_researcher=provider)["knowledge_research"](context)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["report"]["findings_received"], 1)
        self.assertIn("trusted_hosts", seen)
        self.assertEqual(result["report"]["findings"][0]["curation_status"], "VERIFIED_BY_PROVIDER")


    def test_every_runtime_adapter_receives_verified_knowledge_context(self):
        from scoreflow_agents.adapters import _config
        with tempfile.TemporaryDirectory() as directory:
            context = AgentContext(run_id="kb-context", task_name="source_metadata",
                inputs={"scoreflow":{"workdir":directory}}, dependencies={})
            cfg = _config(context)
        self.assertEqual(cfg["knowledge_context_state"], "LOADED")
        self.assertGreaterEqual(len(cfg["verified_knowledge"]), 1)
        self.assertTrue(all(x["curation_status"] in {"VERIFIED","VERIFIED_EXPERIENCE"}
                            for x in cfg["verified_knowledge"]))

    def test_factory_exposes_exactly_the_declared_pipeline_stages(self):
        handlers = build_runtime_handlers(omr_runner=lambda *args, **kwargs: {})
        self.assertEqual(set(handlers), set(SCORE_FLOW_TASKS))
        orchestrator = build_scoreflow_orchestrator(handlers)
        self.assertEqual(set(orchestrator.tasks), set(SCORE_FLOW_TASKS))


    def test_integrity_qa_allows_only_exact_note_type_and_dot_metadata_repairs(self):
        source_xml = """<?xml version="1.0"?>
        <score-partwise version="4.0">
          <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
          <part id="P1"><measure number="1">
            <attributes><divisions>1</divisions><key><fifths>-1</fifths></key>
              <time><beats>3</beats><beat-type>4</beat-type></time>
              <clef><sign>G</sign><line>2</line></clef></attributes>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration>
              <voice>1</voice><type>2048</type><notations><slur type="start" number="1"/></notations>
              <lyric><syllabic>single</syllabic><text>Hồng</text></lyric></note>
            <note><rest/><duration>1</duration><voice>1</voice><type>quarter</type></note>
            <barline location="right"><bar-style>light-heavy</bar-style>
              <repeat direction="backward" times="2"/></barline>
          </measure></part>
        </score-partwise>"""
        candidate_xml = source_xml.replace(
            "<type>2048</type>", "<type>eighth</type><dot/>", 1
        )
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.musicxml"
            candidate = Path(directory) / "candidate.musicxml"
            source.write_text(source_xml, encoding="utf-8")
            candidate.write_text(candidate_xml, encoding="utf-8")
            result = _musicxml_integrity_report(source, candidate)
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["structural_signature_preserved"])
        self.assertTrue(result["pickup_flags_preserved"])

    def test_integrity_qa_rejects_duration_rest_repeat_slur_and_accidental_changes(self):
        source_xml = """<score-partwise version="4.0"><part-list/>
        <part id="P1"><measure number="1">
          <attributes><divisions>1</divisions><key><fifths>0</fifths></key></attributes>
          <note><pitch><step>F</step><alter>1</alter><octave>4</octave></pitch>
            <duration>2</duration><voice>1</voice><accidental>sharp</accidental>
            <notations><slur type="start" number="1"/></notations></note>
          <note><rest/><duration>1</duration><voice>1</voice></note>
          <barline location="right"><repeat direction="backward"/></barline>
        </measure></part></score-partwise>"""
        mutations = [
            source_xml.replace("<duration>2</duration>", "<duration>3</duration>", 1),
            source_xml.replace("<rest/>", "<pitch><step>G</step><octave>4</octave></pitch>", 1),
            source_xml.replace('direction="backward"', 'direction="forward"', 1),
            source_xml.replace('type="start"', 'type="stop"', 1),
            source_xml.replace("<accidental>sharp</accidental>", "<accidental>natural</accidental>", 1),
        ]
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.musicxml"
            candidate = Path(directory) / "candidate.musicxml"
            source.write_text(source_xml, encoding="utf-8")
            for changed in mutations:
                candidate.write_text(changed, encoding="utf-8")
                result = _musicxml_integrity_report(source, candidate)
                self.assertEqual(result["status"], "FAIL", result)

    def test_integrity_qa_allows_pickup_annotation_only_on_user_declared_partial(self):
        source_xml = """<score-partwise version="4.0"><part-list/>
        <part id="P1"><measure number="1"><note><rest/><duration>1</duration></note></measure></part>
        </score-partwise>"""
        candidate_xml = source_xml.replace(
            '<measure number="1">', '<measure number="1" implicit="yes" non-controlling="yes">'
        )
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.musicxml"
            candidate = Path(directory) / "candidate.musicxml"
            source.write_text(source_xml, encoding="utf-8")
            candidate.write_text(candidate_xml, encoding="utf-8")
            allowed = _musicxml_integrity_report(source, candidate, allow_partial_measure_flags=["1"])
            denied = _musicxml_integrity_report(source, candidate)
        self.assertEqual(allowed["status"], "PASS")
        self.assertEqual(denied["status"], "FAIL")


    def test_global_protected_signature_ignores_text_and_layout_but_preserves_music(self):
        source_xml = """<score-partwise version="4.0"><part-list/>
        <part id="P1"><measure number="1">
          <attributes><divisions>1</divisions><key><fifths>-1</fifths></key>
            <time><beats>4</beats><beat-type>4</beat-type></time>
            <clef><sign>G</sign><line>2</line></clef></attributes>
          <note><pitch><step>F</step><alter>1</alter><octave>4</octave></pitch>
            <duration>2</duration><voice>1</voice><staff>1</staff>
            <accidental>sharp</accidental><tie type="start"/>
            <notations><tied type="start"/><slur type="start" number="1" default-x="5" placement="above"/></notations>
            <type>half</type></note>
          <note><rest/><duration>2</duration><voice>1</voice><staff>1</staff></note>
          <barline location="right"><repeat direction="backward" times="2"/></barline>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.musicxml"
            candidate = Path(directory) / "candidate.musicxml"
            source.write_text(source_xml, encoding="utf-8")
            baseline = _protected_music_event_signature(source)

            # OCR may add lyrics/chords and layout may add print directives;
            # these are not musical-event mutations.
            display_only = source_xml.replace(
                'default-x="5" placement="above"',
                'default-x="15" placement="below"',
            ).replace(
                "</measure>",
                '<direction><direction-type><words>Allegro</words></direction-type></direction>'
                '<harmony><root><root-step>C</root-step></root></harmony>'
                '<print new-system="yes"/></measure>',
            ).replace(
                '<type>half</type>', '<type>half</type><lyric><text>Hồng</text></lyric>'
            )
            candidate.write_text(display_only, encoding="utf-8")
            self.assertEqual(_protected_music_event_signature(candidate), baseline)

            mutations = (
                source_xml.replace("<accidental>sharp</accidental>", "<accidental>natural</accidental>"),
                source_xml.replace('<tie type="start"/>', '<tie type="stop"/>'),
                source_xml.replace(
                    '<slur type="start" number="1" default-x="5" placement="above"/>',
                    '<slur type="stop" number="1" default-x="5" placement="above"/>',
                ),
                source_xml.replace('direction="backward"', 'direction="forward"'),
                source_xml.replace("<duration>2</duration>", "<duration>3</duration>", 1),
                source_xml.replace("<divisions>1</divisions>", "<divisions>2</divisions>"),
                source_xml.replace("<rest/><duration>2</duration>", "<duration>2</duration>", 1),
            )
            for changed in mutations:
                candidate.write_text(changed, encoding="utf-8")
                self.assertNotEqual(
                    _protected_music_event_signature(candidate),
                    baseline,
                    changed,
                )

    def test_engraving_annotations_ignore_layout_coordinates_but_preserve_source_meaning(self):
        source_xml = """<score-partwise version="4.0">
        <work><work-title>Hồng ân Chúa</work-title></work>
        <movement-title>Hồng ân Chúa</movement-title>
        <identification><creator type="composer">Fa lê</creator><encoding><software>Old Editor</software></encoding></identification>
        <credit page="1"><credit-words default-y="10" font-size="12">Hồng ân Chúa</credit-words></credit>
        <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
        <part id="P1"><measure number="1">
          <direction placement="above"><direction-type>
            <words default-x="10" font-size="11">Allegro</words>
            <dynamics><f/></dynamics>
          </direction-type><offset>0</offset><sound tempo="120"/></direction>
          <harmony default-y="12"><root><root-step>C</root-step></root>
            <kind text="C">major</kind></harmony>
          <figured-bass><figure><figure-number>6</figure-number></figure></figured-bass>
        </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.musicxml"
            candidate = Path(directory) / "candidate.musicxml"
            source.write_text(source_xml, encoding="utf-8")
            baseline = _engraving_annotation_signature(source)

            # Engraving may move/re-style text and chords, but must retain their
            # words, tempo, dynamics, root, quality and figured-bass semantics.
            moved = source_xml.replace('default-x="10"', 'default-x="30"').replace(
                'font-size="11"', 'font-size="14"'
            ).replace('default-y="12"', 'default-y="-8"').replace(
                'placement="above"', 'placement="below"'
            ).replace('default-y="10"', 'default-y="20"').replace(
                'font-size="12"', 'font-size="14"'
            ).replace('page="1"', 'page="2"')
            candidate.write_text(moved, encoding="utf-8")
            self.assertEqual(_engraving_annotation_signature(candidate), baseline)

            mutations = (
                source_xml.replace("Hồng ân Chúa", "Ân tình Chúa", 1),
                source_xml.replace("Fa lê", "Nguyễn Văn A"),
                source_xml.replace("Allegro", "Adagio"),
                source_xml.replace('tempo="120"', 'tempo="100"'),
                source_xml.replace("<root-step>C</root-step>", "<root-step>D</root-step>"),
                source_xml.replace("<kind text=" + '"C"' + ">major</kind>",
                                   "<kind text=" + '"Cm"' + ">minor</kind>"),
                source_xml.replace("<figure-number>6</figure-number>", "<figure-number>5</figure-number>"),
            )
            for changed in mutations:
                candidate.write_text(changed, encoding="utf-8")
                self.assertNotEqual(_engraving_annotation_signature(candidate), baseline, changed)

    def test_lyric_text_verse_syllables_extenders_and_note_assignment_are_protected(self):
        lyric = (
            '<lyric number="1" placement="below" default-y="-10">'
            '<syllabic>begin</syllabic><text default-x="2">Hồng</text>'
            '<extend type="start"/></lyric>'
        )
        note_one = (
            '<note><pitch><step>C</step><octave>4</octave></pitch>'
            '<duration>1</duration><voice>1</voice><staff>1</staff>'
            + lyric + '</note>'
        )
        note_two = (
            '<note><pitch><step>D</step><octave>4</octave></pitch>'
            '<duration>1</duration><voice>1</voice><staff>1</staff></note>'
        )
        prefix = (
            '<score-partwise version="4.0"><part-list/>'
            '<part id="P1"><measure number="1">'
        )
        suffix = '</measure></part></score-partwise>'
        source_xml = prefix + note_one + note_two + suffix
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.musicxml"
            candidate = Path(directory) / "candidate.musicxml"
            source.write_text(source_xml, encoding="utf-8")
            baseline = _lyric_assignment_signature(source)

            moved_display = source_xml.replace('default-y="-10"', 'default-y="-16"').replace(
                'default-x="2"', 'default-x="8"'
            ).replace('placement="below"', 'placement="above"')
            candidate.write_text(moved_display, encoding="utf-8")
            self.assertEqual(_lyric_assignment_signature(candidate), baseline)

            moved_to_next_note = prefix + note_one.replace(lyric, "") + note_two.replace(
                '</note>', lyric + '</note>'
            ) + suffix
            mutations = (
                source_xml.replace(">Hồng</text>", ">Hôn</text>"),
                source_xml.replace("<syllabic>begin</syllabic>", "<syllabic>single</syllabic>"),
                source_xml.replace('<extend type="start"/>', '<extend type="stop"/>'),
                source_xml.replace('number="1"', 'number="2"'),
                moved_to_next_note,
            )
            for changed in mutations:
                candidate.write_text(changed, encoding="utf-8")
                self.assertNotEqual(_lyric_assignment_signature(candidate), baseline, changed)

    def test_unconfirmed_image_source_requires_review(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "scan.pdf"
            source.touch()
            omr = Path(directory) / "score.omr.musicxml"
            omr.write_text("<score-partwise/>", encoding="utf-8")
            path, confirmed, method = _resolve_confirmed_musicxml_baseline(
                {"input_kind": "pdf"}, [source], omr
            )
        self.assertEqual(path, omr)
        self.assertFalse(confirmed)
        self.assertEqual(method, "unconfirmed_omr_provisional_baseline")

    def test_uploaded_musicxml_is_confirmed_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "score.musicxml"
            source.write_text("<score-partwise/>", encoding="utf-8")
            provisional = Path(directory) / "score.omr.musicxml"
            provisional.write_text("<score-partwise/>", encoding="utf-8")
            path, confirmed, method = _resolve_confirmed_musicxml_baseline(
                {}, [source], provisional
            )
        self.assertEqual(path, source)
        self.assertTrue(confirmed)
        self.assertEqual(method, "uploaded_musicxml_source")

    def test_explicit_confirmed_musicxml_reference_takes_precedence(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "scan.pdf"
            source.touch()
            reference = Path(directory) / "approved.musicxml"
            reference.write_text("<score-partwise/>", encoding="utf-8")
            provisional = Path(directory) / "score.omr.musicxml"
            provisional.write_text("<score-partwise/>", encoding="utf-8")
            path, confirmed, method = _resolve_confirmed_musicxml_baseline(
                {"confirmed_source_musicxml_path": str(reference)}, [source], provisional
            )
        self.assertEqual(path, reference)
        self.assertTrue(confirmed)
        self.assertEqual(method, "explicit_confirmed_musicxml_reference")

    def test_user_attestation_confirms_omr_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "scan.pdf"
            source.touch()
            omr = Path(directory) / "score.omr.musicxml"
            omr.write_text("<score-partwise/>", encoding="utf-8")
            path, confirmed, method = _resolve_confirmed_musicxml_baseline(
                {"source_music_content_confirmed": True}, [source], omr
            )
        self.assertEqual(path, omr)
        self.assertTrue(confirmed)
        self.assertEqual(method, "user_attested_omr_recognition")



    def test_tv_layout_contract_forces_16_9_and_global_15_percent_autofit(self):
        options = _apply_tv_layout_contract({
            "page_width_mm": 210.0,
            "page_height_mm": 297.0,
            "lyric_font_size_pt": 32.95,
            "auto_fit_lyric_size": False,
            "minimum_lyric_font_size_pt": 10.0,
            "automation_mode": "manual",
        })
        self.assertEqual(options["page_width_mm"], 406.4)
        self.assertEqual(options["page_height_mm"], 228.6)
        self.assertTrue(options["auto_fit_lyric_size"])
        self.assertEqual(options["automation_mode"], "automatic")
        self.assertEqual(options["minimum_lyric_font_size_pt"], 28.01)
        self.assertEqual(options["lyric_font_size_pt"], 32.95)

    def test_tv_layout_contract_uses_projection_default_and_rejects_nonpositive_font(self):
        defaulted = _apply_tv_layout_contract({})
        self.assertEqual(defaulted["lyric_font_size_pt"], 32.95)
        self.assertEqual(defaulted["minimum_lyric_font_size_pt"], 28.01)
        with self.assertRaisesRegex(ValueError, "must be positive"):
            _apply_tv_layout_contract({"lyric_font_size_pt": 0})


    def test_multi_agent_pdf_qa_passes_musicxml_syllabic_word_sequences(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            musicxml = work / "score.musicxml"
            pdf = work / "score.pdf"
            musicxml.write_text("<score-partwise/>", encoding="utf-8")
            pdf.write_bytes(b"%PDF-test")

            word_sequences = [["Alpha", "Beta"]]
            inspector = Mock(return_value={"status": "PASS", "text_geometry_status": "PASS"})
            fake_modules = {
                "scoreflow_direct_verovio": SimpleNamespace(
                    _musicxml_lyric_texts=Mock(return_value=["Al", "pha", "Beta"])
                ),
                "pdf_visual_qa": SimpleNamespace(
                    musicxml_lyric_word_sequences=Mock(return_value=word_sequences),
                    musicxml_chord_tokens=Mock(return_value=["C"]),
                    TARGET_PAGE_SIZE_MM=(406.4, 228.6),
                    inspect_pdf_layout=inspector,
                ),
            }
            context = AgentContext(
                run_id="pdf-qa-word-boundaries",
                task_name="pdf_visual_qa",
                inputs={"scoreflow": {
                    "source_paths": [str(musicxml)],
                    "workdir": str(work),
                    "input_kind": "musicxml",
                }},
                dependencies={
                    "render_pdf": {
                        "status": "PASS",
                        "artifacts": {"pdf": str(pdf)},
                    },
                    "musicxml_qa": {
                        "status": "PASS",
                        "artifacts": {"musicxml": str(musicxml)},
                    },
                    "layout": {
                        "status": "PASS",
                        "report": {
                            "system_count": 1,
                            "systems_per_page_actual": [1],
                        },
                    },
                },
            )

            with patch("scoreflow_agents.adapters._load_modules", return_value=fake_modules):
                result = build_runtime_handlers(omr_runner=None)["pdf_visual_qa"](context)

        self.assertEqual(result["status"], "PASS")
        inspector.assert_called_once()
        kwargs = inspector.call_args.kwargs
        self.assertEqual(kwargs["lyric_word_sequences"], word_sequences)
        self.assertEqual(kwargs["lyric_tokens"], ["Al", "pha", "Beta"])
        self.assertEqual(kwargs["chord_tokens"], ["C"])

    def test_independent_qa_gates_include_ocr_metadata_rest_and_layout_review(self):
        dependencies = {
            "source_metadata_apply": {
                "status": "REVIEW",
                "report": {
                    "status": "REVIEW",
                    "title_resolution": {"status": "NOT_RESOLVED"},
                },
            },
            "lyrics_ocr": {"status": "REVIEW", "report": {"status": "REVIEW"}},
            "chord_ocr": {"status": "REVIEW", "report": {"status": "REVIEW"}},
            "layout": {"status": "PASS", "report": {"status": "PASS"}},
            "musicxml_qa": {"status": "PASS", "report": {"status": "PASS"}},
            "pdf_visual_qa": {"status": "PASS", "report": {"status": "PASS"}},
            "knowledge_research": {"status": "SKIPPED", "report": {"research_state": "NO_PROVIDER"}},
        }

        failed, reviewed = _qa_gate_states(dependencies)

        self.assertEqual(failed, [])
        self.assertEqual(
            reviewed,
            ["lyrics_ocr", "source_metadata_apply", "chord_ocr"],
        )

    def test_independent_qa_gates_propagate_failure_and_ignore_optional_skips(self):
        dependencies = {
            "omr_rest_reconciliation": {"status": "FAIL"},
            "typography_resolution": {"status": "SKIPPED"},
            "pdf_visual_qa": {"status": "REVIEW", "report": {"status": "REVIEW"}},
        }

        failed, reviewed = _qa_gate_states(dependencies)

        self.assertEqual(failed, ["omr_rest_reconciliation"])
        self.assertEqual(reviewed, ["pdf_visual_qa"])

    def test_factory_does_not_require_omr_until_an_omr_stage_runs(self):
        handlers = build_runtime_handlers(omr_runner=None)
        self.assertTrue(callable(handlers["omr"]))

    def test_runtime_inputs_are_explicit(self):
        handlers = build_runtime_handlers(omr_runner=lambda *args, **kwargs: {})
        self.assertTrue(callable(handlers["layout"]))
        self.assertTrue(callable(handlers["independent_validator"]))

    def test_musicxml_input_skips_image_omr_stages_without_importing_streamlit(self):
        handlers = build_runtime_handlers(omr_runner=None)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.musicxml"
            source.write_text(
                '<?xml version="1.0"?><score-partwise version="4.0"/>',
                encoding="utf-8",
            )
            config = {"scoreflow": {
                "source_paths": [str(source)],
                "workdir": directory,
                "input_kind": "musicxml",
            }}
            context = AgentContext(
                run_id="adapter-test", task_name="source_metadata",
                inputs=config, dependencies={},
            )
            self.assertEqual(handlers["source_metadata"](context)["status"], "SKIPPED")
            self.assertEqual(handlers["source_preprocess"](context)["status"], "SKIPPED")
            omr_result = handlers["omr"](context)
            self.assertEqual(omr_result["status"], "SKIPPED")
            self.assertTrue(Path(omr_result["artifacts"]["musicxml"]).is_file())
            lyrics_context = AgentContext(
                run_id="adapter-test", task_name="lyrics_ocr",
                inputs=config, dependencies={"omr": omr_result},
            )
            lyrics_result = handlers["lyrics_ocr"](lyrics_context)
            self.assertEqual(lyrics_result["status"], "SKIPPED")
            rest_context = AgentContext(
                run_id="adapter-test", task_name="omr_rest_reconciliation",
                inputs=config,
                dependencies={"lyrics_ocr": lyrics_result, "omr": omr_result},
            )
            self.assertEqual(
                handlers["omr_rest_reconciliation"](rest_context)["status"],
                "SKIPPED",
            )

    def test_mxl_is_rejected_even_when_input_kind_says_musicxml(self):
        handlers = build_runtime_handlers(omr_runner=None)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.mxl"
            source.write_bytes(b"PK\\x03\\x04")
            context = AgentContext(
                run_id="adapter-test", task_name="source_metadata",
                inputs={"scoreflow": {
                    "source_paths": [str(source)],
                    "workdir": directory,
                    "input_kind": "musicxml",
                }},
                dependencies={},
            )
            with self.assertRaisesRegex(ValueError, "Compressed .mxl"):
                handlers["source_metadata"](context)

    def test_typed_music_model_signature_matches_raw_pitch_duration_and_voice_order(self):
        from scoreflow_agents.adapters import (
            _music_model_pitched_signature, _raw_musicxml_pitched_signature,
        )
        xml = """<score-partwise version="4.0"><part-list/>
          <part id="P1"><measure number="1">
            <attributes><divisions>4</divisions></attributes>
            <note><pitch><step> C </step><alter> 0 </alter><octave> 4 </octave></pitch>
              <duration> 4 </duration><voice> 1 </voice><staff> 1 </staff></note>
            <backup><duration>4</duration></backup>
            <note><pitch><step> E </step><alter> -1 </alter><octave> 3 </octave></pitch>
              <duration> 2 </duration><voice> 2 </voice><staff> 2 </staff></note>
            <forward><duration>2</duration><voice>2</voice><staff>2</staff></forward>
            <note><rest/><duration>2</duration><voice>2</voice><staff>2</staff></note>
          </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "typed_model_signature.musicxml"
            path.write_text(xml, encoding="utf-8")
            signature = _music_model_pitched_signature(path)
            raw_signature = _raw_musicxml_pitched_signature(path)
        self.assertEqual(signature, raw_signature)
        self.assertEqual(signature, [
            ("C", "0", "4", "4", "1", "1"),
            ("E", "-1", "3", "2", "2", "2"),
        ])

    def test_typed_music_model_rebuilds_raw_annotation_and_lyric_signatures(self):
        from scoreflow_agents.adapters import (
            _engraving_annotation_signature,
            _lyric_assignment_signature,
            _music_model_annotation_signature,
            _music_model_lyric_assignment_signature,
        )
        xml = """<score-partwise version="4.0">
          <work><work-title>Test</work-title></work>
          <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
          <part id="P1"><measure number="1">
            <attributes><divisions>1</divisions><clef><sign>G</sign><line>2</line></clef></attributes>
            <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration>
              <voice>1</voice><staff>1</staff>
              <lyric number="1" default-y="-35"><syllabic>begin</syllabic><text font-size="12">Hồng</text></lyric>
            </note>
            <harmony placement="above"><root><root-step>D</root-step></root><kind text="Dm">minor</kind>
              <degree><degree-value>7</degree-value><degree-alter>0</degree-alter><degree-type>add</degree-type></degree>
            </harmony>
            <direction placement="above"><direction-type>
              <words font-family="Noto Sans" font-size="18" font-weight="bold">Dm</words>
              <dynamics><f/></dynamics>
            </direction-type><sound tempo="96"/></direction>
          </measure></part>
        </score-partwise>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "typed_annotation_signatures.musicxml"
            path.write_text(xml, encoding="utf-8")
            raw_annotations = _engraving_annotation_signature(path)
            raw_lyrics = _lyric_assignment_signature(path)
            typed_annotations = _music_model_annotation_signature(path)
            typed_lyrics = _music_model_lyric_assignment_signature(path)
        self.assertEqual(typed_annotations, raw_annotations[2])
        self.assertEqual(typed_lyrics, raw_lyrics)




    def test_raw_and_typed_semantic_signatures_handle_xml_comments_and_processing_instructions(self):
        from scoreflow_agents.adapters import (
            _raw_musicxml_pitched_signature, _music_model_pitched_signature,
            _engraving_annotation_signature, _music_model_annotation_signature,
            _lyric_assignment_signature, _music_model_lyric_assignment_signature,
        )
        xml = """<?xml version="1.0"?>
        <score-partwise version="4.0">
          <!-- header comment -->
          <?score-editor source="test"?>
          <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
          <part id="P1"><measure number="1">
            <!-- before first note -->
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration>
              <voice>1</voice><staff>1</staff>
              <lyric number="1"><syllabic>single</syllabic><text>Ánh</text></lyric>
            </note>
            <!-- between note and harmony -->
            <harmony><root><root-step>C</root-step></root><kind text="C">major</kind></harmony>
            <direction><direction-type><words>C</words></direction-type></direction>
          </measure></part>
        </score-partwise>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "xml_comments.musicxml"
            path.write_text(xml, encoding="utf-8")
            self.assertEqual(_music_model_pitched_signature(path), _raw_musicxml_pitched_signature(path))
            raw_annotations = _engraving_annotation_signature(path)
            raw_lyrics = _lyric_assignment_signature(path)
            self.assertEqual(_music_model_annotation_signature(path), raw_annotations[2])
            self.assertEqual(_music_model_lyric_assignment_signature(path), raw_lyrics)

    def test_structured_music_model_tree_matches_raw_xml_with_namespaces_comments_pi_and_all_event_kinds(self):
        from scoreflow_agents.adapters import (
            _music_model_tree_signature, _raw_musicxml_tree_signature,
        )
        xml = """<?xml version="1.0"?>
        <score-partwise xmlns="http://www.musicxml.org/ns/musicxml" version="4.0">
          <!-- header comment -->
          <?score-editor source="tree-test"?>
          <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
          <part id="P1"><measure number="1" width="180">
            <attributes><divisions>2</divisions><clef><sign>G</sign><line>2</line></clef></attributes>
            <!-- note comment -->
            <note default-x="12"><pitch><step>C</step><octave>4</octave></pitch>
              <duration>2</duration><voice>1</voice><staff>1</staff>
              <lyric number="1"><syllabic>single</syllabic><text>Ánh</text></lyric>
            </note>
            <backup><duration>2</duration></backup>
            <harmony placement="above"><root><root-step>C</root-step></root><kind text="C">major</kind></harmony>
            <direction placement="above"><direction-type><words font-size="12">C</words></direction-type>
              <offset>1</offset><staff>1</staff><sound tempo="88"/></direction>
            <figured-bass><figure><figure-number>6</figure-number></figure></figured-bass>
            <barline location="right"><bar-style>light-heavy</bar-style></barline>
          </measure></part>
        </score-partwise>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "complete_semantic_tree.musicxml"
            path.write_text(xml, encoding="utf-8")
            raw = _raw_musicxml_tree_signature(path)
            typed = _music_model_tree_signature(path)
        self.assertEqual(typed, raw)
        self.assertEqual(typed[0], "score-partwise")
        self.assertEqual(typed[1], "http://www.musicxml.org/ns/musicxml")


    def test_note_anchor_guard_allows_lyric_and_harmony_mapping_but_preserves_note_identity(self):
        source_xml = """<score-partwise version="4.0"><part-list/>
          <part id="P1"><measure number="1">
            <attributes><divisions>4</divisions><clef><sign>G</sign><line>2</line></clef></attributes>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration>
              <tie type="start"/><voice>1</voice><type>quarter</type>
              <accidental>natural</accidental>
              <notations><tied type="start" number="1"/><slur type="start" number="1"/></notations>
              <lyric number="1"><syllabic>begin</syllabic><text>Ánh</text></lyric>
            </note>
          </measure></part></score-partwise>"""
        mapped_xml = source_xml.replace("<text>Ánh</text>", "<text>Hồng</text>").replace(
            "</measure>",
            '<harmony><root><root-step>C</root-step></root><kind text="C">major</kind></harmony>'
            '<direction><direction-type><words>C</words></direction-type></direction></measure>',
        )
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "before_mapping.musicxml"
            candidate = Path(directory) / "after_mapping.musicxml"
            source.write_text(source_xml, encoding="utf-8")
            candidate.write_text(mapped_xml, encoding="utf-8")
            result = _music_model_note_anchor_guard("lyrics_and_chord_mapping", source, candidate)
            before = _music_model_note_anchor_signature(source)
            after = _music_model_note_anchor_signature(candidate)
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["note_order_and_semantics_preserved"])
        self.assertEqual(before, after)
        self.assertEqual(result["source_note_count"], 1)

    def test_note_anchor_guard_fails_when_pitch_duration_staff_or_notation_changes(self):
        source_xml = """<score-partwise version="4.0"><part-list/>
          <part id="P1"><measure number="1">
            <attributes><divisions>4</divisions><clef><sign>G</sign><line>2</line></clef></attributes>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration>
              <tie type="start"/><voice>1</voice><type>quarter</type>
              <notations><tied type="start" number="1"/></notations>
            </note>
          </measure></part></score-partwise>"""
        changed_xml = source_xml.replace("<step>C</step>", "<step>D</step>")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "original.musicxml"
            candidate = Path(directory) / "changed.musicxml"
            source.write_text(source_xml, encoding="utf-8")
            candidate.write_text(changed_xml, encoding="utf-8")
            result = _music_model_note_anchor_guard("layout", source, candidate)
        self.assertEqual(result["status"], "FAIL")
        self.assertFalse(result["note_order_and_semantics_preserved"])
        self.assertEqual(result["first_difference"]["part"], "P1")
        self.assertEqual(result["first_difference"]["measure"], "1")
        self.assertEqual(result["first_difference"]["note_index"], 0)


    def test_music_model_lyric_mapping_index_binds_syllables_to_note_position(self):
        xml = """<score-partwise version="4.0"><part-list/>
          <part id="P1"><measure number="5">
            <attributes><divisions>4</divisions></attributes>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration>
              <voice>2</voice><staff>1</staff>
              <lyric number="1"><syllabic>begin</syllabic><text>Ánh</text><extend type="start"/></lyric>
              <lyric number="2"><syllabic>single</syllabic><text>Hồng</text></lyric>
            </note>
          </measure></part></score-partwise>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "lyric_index.musicxml"
            path.write_text(xml, encoding="utf-8")
            index = _music_model_lyric_mapping_index(path)
        self.assertEqual(index["lyric_block_count"], 2)
        self.assertEqual(index["notes_with_multiple_lyric_blocks"], 1)
        mapping = index["mappings"][0]
        self.assertEqual((mapping["part"], mapping["measure"], mapping["note_index"]), ("P1", "5", 1))
        self.assertEqual((mapping["voice"], mapping["staff"]), ("2", "1"))
        self.assertEqual(mapping["pitch"], {"step": "C", "alter": "0", "octave": 4})
        self.assertEqual(mapping["lyrics"][0]["syllabics"], ["begin"])
        self.assertEqual(mapping["lyrics"][0]["extend_type"], "start")
        self.assertEqual(mapping["lyrics"][1]["text"], "Hồng")

    def test_music_model_chord_index_separates_quality_display_and_protects_identity(self):
        base_xml = """<score-partwise version="4.0"><part-list/>
          <part id="P1"><measure number="1">
            <harmony placement="above"><root><root-step>C</root-step></root>
              <kind text="C">major</kind><inversion>0</inversion>
              <degree><degree-value>7</degree-value><degree-alter>0</degree-alter><degree-type>add</degree-type></degree>
              <offset>2</offset><staff>1</staff>
            </harmony>
          </measure></part></score-partwise>"""
        display_xml = base_xml.replace('text="C"', 'text="Cmaj7"')
        changed_identity_xml = display_xml.replace("<degree-value>7</degree-value>", "<degree-value>9</degree-value>")
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / f"chord_{n}.musicxml" for n in range(3)]
            for path, xml in zip(paths, (base_xml, display_xml, changed_identity_xml)):
                path.write_text(xml, encoding="utf-8")
            base_index = _music_model_chord_mapping_index(paths[0])
            display_index = _music_model_chord_mapping_index(paths[1])
            base_identity = _music_model_harmony_identity_signature(paths[0])
            display_identity = _music_model_harmony_identity_signature(paths[1])
            changed_identity = _music_model_harmony_identity_signature(paths[2])
        self.assertEqual(base_index["harmony_count"], 1)
        self.assertEqual(base_index["mappings"][0]["quality"], "major")
        self.assertEqual(base_index["mappings"][0]["display_text"], "C")
        self.assertEqual(display_index["mappings"][0]["display_text"], "Cmaj7")
        self.assertEqual(base_identity, display_identity)
        self.assertNotEqual(display_identity, changed_identity)


if __name__ == "__main__":
    unittest.main()
