import unittest

from scoreflow_agents.adapters import build_runtime_handlers
from scoreflow_agents.pipeline import SCORE_FLOW_TASKS, build_scoreflow_orchestrator


class RuntimeAdapterTests(unittest.TestCase):
    def test_factory_exposes_exactly_the_declared_pipeline_stages(self):
        handlers = build_runtime_handlers(omr_runner=lambda *args, **kwargs: {})
        self.assertEqual(set(handlers), set(SCORE_FLOW_TASKS))
        orchestrator = build_scoreflow_orchestrator(handlers)
        self.assertEqual(set(orchestrator.tasks), set(SCORE_FLOW_TASKS))

    def test_factory_does_not_require_omr_until_an_omr_stage_runs(self):
        handlers = build_runtime_handlers(omr_runner=None)
        self.assertTrue(callable(handlers["omr"]))

    def test_runtime_inputs_are_explicit(self):
        handlers = build_runtime_handlers(omr_runner=lambda *args, **kwargs: {})
        self.assertTrue(callable(handlers["layout"]))
        self.assertTrue(callable(handlers["independent_validator"]))


if __name__ == "__main__":
    unittest.main()
