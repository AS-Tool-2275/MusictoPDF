import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from scoreflow_agents import AgentOrchestrator, AgentStatus, TaskSpec, build_scoreflow_orchestrator
from scoreflow_agents.pipeline import SCORE_FLOW_TASKS, TASK_DEPENDENCIES

class ScoreFlowAgentOrchestratorTests(unittest.TestCase):
    def test_independent_tasks_run_in_parallel_and_dependants_wait(self):
        lock = threading.Lock()
        active = 0
        peak = 0
        def worker(context):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.04)
            with lock:
                active -= 1
            return {"stage": context.task_name}
        tasks = [
            TaskSpec("source", worker), TaskSpec("lyrics", worker, ("source",)),
            TaskSpec("chords", worker, ("source",)),
            TaskSpec("merge", worker, ("lyrics", "chords")),
        ]
        result = AgentOrchestrator(tasks, max_workers=2).run(run_id="parallel-test")
        self.assertEqual(result.status, AgentStatus.PASS)
        self.assertGreaterEqual(peak, 2)
        self.assertEqual(result.results["merge"].output["stage"], "merge")

    def test_failure_blocks_only_downstream_branch(self):
        def fail(_context):
            raise RuntimeError("controlled failure")
        def okay(context):
            return {"stage": context.task_name}
        tasks = [
            TaskSpec("bad", fail), TaskSpec("good", okay),
            TaskSpec("downstream", okay, ("bad",)),
            TaskSpec("independent", okay, ("good",)),
        ]
        result = AgentOrchestrator(tasks, max_workers=2).run()
        self.assertEqual(result.status, AgentStatus.FAIL)
        self.assertEqual(result.results["bad"].status, AgentStatus.FAIL)
        self.assertEqual(result.results["downstream"].status, AgentStatus.BLOCKED)
        self.assertEqual(result.results["independent"].status, AgentStatus.PASS)

    def test_explicit_qa_fail_status_blocks_dependants(self):
        tasks = [
            TaskSpec("qa", lambda _ctx: {"status": "FAIL", "issues": ["bad score"]}),
            TaskSpec("release", lambda _ctx: {"status": "PASS"}, ("qa",)),
        ]
        result = AgentOrchestrator(tasks).run()
        self.assertEqual(result.status, AgentStatus.FAIL)
        self.assertEqual(result.results["qa"].status, AgentStatus.FAIL)
        self.assertEqual(result.results["release"].status, AgentStatus.BLOCKED)

    def test_review_is_nonfatal_but_visible(self):
        tasks = [
            TaskSpec("inspect", lambda _ctx: {"status": "REVIEW", "issues": ["uncertain"]}),
            TaskSpec("followup", lambda ctx: {"seen": ctx.dependencies["inspect"]["issues"]},
                     ("inspect",)),
        ]
        result = AgentOrchestrator(tasks).run()
        self.assertEqual(result.status, AgentStatus.REVIEW)
        self.assertEqual(result.results["followup"].status, AgentStatus.PASS)

    def test_bounded_repair_then_revalidation(self):
        qa_calls = {"count": 0}
        repair_calls = {"count": 0}
        def qa(_context):
            qa_calls["count"] += 1
            if qa_calls["count"] == 1:
                return {"status": "REVIEW", "issues": [{"code": "LAYOUT_OVERLAP"}]}
            return {"status": "PASS", "checks": ["layout"]}
        def repair(_context, finding):
            repair_calls["count"] += 1
            self.assertEqual(finding.status, AgentStatus.REVIEW)
            return {"status": "PASS", "action": "deterministic_spacing_adjustment"}
        task = TaskSpec("layout_qa", qa, repair_handler=repair, max_repair_attempts=1)
        result = AgentOrchestrator([task]).run()
        self.assertEqual(result.status, AgentStatus.PASS)
        self.assertEqual(qa_calls["count"], 2)
        self.assertEqual(repair_calls["count"], 1)
        self.assertEqual(result.results["layout_qa"].remediation_history[0]["status"], "PASS")

    def test_repair_attempts_are_bounded_and_unresolved_review_stays_review(self):
        qa_calls = {"count": 0}
        def qa(_context):
            qa_calls["count"] += 1
            return {"status": "REVIEW", "issues": ["ambiguous notation"]}
        task = TaskSpec(
            "musicxml_qa", qa,
            repair_handler=lambda _ctx, _finding: {"status": "PASS", "action": "attempted"},
            max_repair_attempts=2,
        )
        result = AgentOrchestrator([task]).run()
        self.assertEqual(result.status, AgentStatus.REVIEW)
        self.assertEqual(qa_calls["count"], 3)
        self.assertEqual(len(result.results["musicxml_qa"].remediation_history), 2)

    def test_unknown_explicit_status_is_review_not_pass(self):
        result = AgentOrchestrator([
            TaskSpec("odd", lambda _ctx: {"status": "SUCCESS"})
        ]).run()
        self.assertEqual(result.results["odd"].status, AgentStatus.REVIEW)

    def test_skipped_stage_is_a_successful_noop(self):
        result = AgentOrchestrator([
            TaskSpec("skip", lambda _ctx: {"status": "SKIPPED"})
        ]).run()
        self.assertEqual(result.results["skip"].status, AgentStatus.PASS)

    def test_checkpoint_exposes_running_state_then_final_status(self):
        entered = threading.Event()
        release = threading.Event()
        def wait_worker(_context):
            entered.set()
            release.wait(timeout=2)
            return {"status": "PASS"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "live.json"
            holder = {}
            thread = threading.Thread(
                target=lambda: holder.setdefault(
                    "result",
                    AgentOrchestrator([TaskSpec("live", wait_worker)]).run(checkpoint_path=path),
                )
            )
            thread.start()
            self.assertTrue(entered.wait(timeout=2))
            running = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(running["tasks"]["live"]["status"], "RUNNING")
            release.set()
            thread.join(timeout=2)
            final = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(final["tasks"]["live"]["status"], "PASS")
            self.assertEqual(final["status"], "PASS")

    def test_checkpoint_is_valid_json(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            tasks = [TaskSpec("one", lambda _ctx: {"status": "PASS"})]
            result = AgentOrchestrator(tasks).run(checkpoint_path=path, run_id="checkpoint")
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["run_id"], result.run_id)
            self.assertEqual(saved["tasks"]["one"]["status"], "PASS")
            self.assertIn("remediation_history", saved["tasks"]["one"])

    def test_rejects_unknown_dependency_and_cycles(self):
        with self.assertRaises(ValueError):
            AgentOrchestrator([TaskSpec("a", lambda _ctx: None, ("missing",))])
        with self.assertRaises(ValueError):
            AgentOrchestrator([
                TaskSpec("a", lambda _ctx: None, ("b",)),
                TaskSpec("b", lambda _ctx: None, ("a",)),
            ])

    def test_pipeline_requires_every_real_handler(self):
        with self.assertRaises(ValueError):
            build_scoreflow_orchestrator({})
        self.assertEqual(len(SCORE_FLOW_TASKS), 16)

    def test_pipeline_accepts_only_known_repair_routes(self):
        handlers = {name: (lambda _ctx: {"status": "PASS"}) for name in SCORE_FLOW_TASKS}
        with self.assertRaises(ValueError):
            build_scoreflow_orchestrator(handlers, repair_handlers={"made_up_stage": lambda *_: {}})

    def test_musicxml_writers_are_serialized_and_read_only_qa_is_parallel(self):
        dependencies = dict(TASK_DEPENDENCIES)
        self.assertIn("omr", dependencies["lyrics_ocr"])
        self.assertIn("lyrics_ocr", dependencies["omr_rest_reconciliation"])
        self.assertIn("section_lyric_normalization", dependencies["source_metadata_apply"])
        self.assertIn("source_metadata", dependencies["source_metadata_apply"])
        self.assertIn("chord_ocr", dependencies["typography_resolution"])
        self.assertEqual(dependencies["musicxml_qa"], ("layout",))
        self.assertEqual(dependencies["musicxml_theory_qa"], ("musicxml_qa",))
        self.assertEqual(dependencies["musicxml_integrity_qa"], ("musicxml_qa",))
        self.assertIn("musicxml_theory_qa", dependencies["render_pdf"])
        self.assertIn("musicxml_integrity_qa", dependencies["render_pdf"])
        self.assertEqual(
            dependencies["independent_validator"],
            ("musicxml_qa", "musicxml_theory_qa", "musicxml_integrity_qa", "pdf_visual_qa"),
        )

    def test_graph_rejects_orphan_stage_that_cannot_reach_final_validator(self):
        from scoreflow_agents.pipeline import _validate_terminal_connectivity
        graph = (
            ("input", ()),
            ("orphan", ()),
            ("final", ("input",)),
        )
        with self.assertRaisesRegex(ValueError, "orphan"):
            _validate_terminal_connectivity(graph, "final")

if __name__ == "__main__":
    unittest.main()
