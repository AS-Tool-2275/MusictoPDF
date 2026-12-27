import json, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from scoreflow_agents.knowledge import assess_finding, curate_knowledge, _assess_experience, _seed

class KnowledgeCurationTests(unittest.TestCase):
    def finding(self, **changes):
        item={"topic_key":"musicxml.test.extend",
            "claim":"MusicXML extend represents lyric word extension and melisma lines.",
            "source_title":"MusicXML 4.0 — The extend element",
            "source_urls":["https://www.w3.org/2021/06/musicxml40/musicxml-reference/elements/extend/"],
            "source_authority":"normative","evidence_type":"normative_spec",
            "evidence_excerpt":"The extend element represents lyric word extension and melisma lines."}
        item.update(changes); return item
    def test_normative_w3c_source_verified_independently_of_provider_status(self):
        self.assertEqual(assess_finding(self.finding(curation_status="REJECTED"))["curation_status"],"VERIFIED")
    def test_untrusted_and_insufficient_sources_remain_pending(self):
        self.assertEqual(assess_finding(self.finding(source_urls=["https://example.com/doc"]))["curation_status"],"PENDING")
        self.assertEqual(assess_finding(self.finding(source_authority="official",evidence_type="official_documentation"))["curation_status"],"PENDING")
    def test_two_official_hosts_meet_threshold(self):
        item=assess_finding(self.finding(source_authority="official",evidence_type="official_documentation",
            source_urls=["https://book.verovio.org/advanced-topics/layout-options.html","https://www.musicxml.com/for-developers/"]))
        self.assertEqual(item["curation_status"],"VERIFIED")
    def test_product_specific_official_documentation_can_be_primary_source(self):
        item=assess_finding(self.finding(topic_key="verovio.option",source_authority="official",
            evidence_type="official_documentation",scope="product_specific",
            source_title="Verovio official docs",source_urls=["https://book.verovio.org/advanced-topics/layout-options.html"]))
        self.assertEqual(item["curation_status"],"VERIFIED")
    def test_curator_deduplicates_and_quarantines_conflicts(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"kb.json"; first=self.finding(); conflict=self.finding(claim="A conflicting claim.")
            report=curate_knowledge(path,[first,first,conflict],run_id="r1",
                validator_report={"status":"REVIEW","source_content_confirmed":False},integrity_report={"status":"PASS"})
            data=json.loads(path.read_text())
        self.assertEqual(report["verified_findings_added"],1); self.assertEqual(report["duplicates_ignored"],1)
        self.assertEqual(report["conflicts_quarantined"],1)
        self.assertEqual(data["pending"][0]["curation_status"],"PENDING_CONFLICT")
    def test_exact_seed_claim_is_deduplicated_by_topic_and_claim(self):
        item=next(x for x in _seed() if x["topic_key"]=="musicxml.lyric.extend")
        finding={key:item[key] for key in ("topic_key","claim","source_title","source_urls","source_authority","evidence_type","evidence_excerpt")}
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"kb.json"
            report=curate_knowledge(path,[finding],run_id="dedup",
                validator_report={"status":"REVIEW","source_content_confirmed":False},integrity_report={"status":"PASS"})
            data=json.loads(path.read_text())
        self.assertEqual(report["duplicates_ignored"],1); self.assertEqual(report["verified_findings_added"],0)
        self.assertEqual(len(data["items"]),4)
    def test_experience_requires_confirmed_validator_and_integrity_pass(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"kb.json"; xml=Path(td)/"out.musicxml"; xml.write_text("<score-partwise/>")
            no=curate_knowledge(path,[],run_id="review",validator_report={"status":"REVIEW","source_content_confirmed":True},
                integrity_report={"status":"PASS"},final_musicxml_path=xml)
            yes=curate_knowledge(path,[],run_id="pass",validator_report={"status":"PASS","source_content_confirmed":True},
                integrity_report={"status":"PASS"},final_musicxml_path=xml)
            data=json.loads(path.read_text())
        self.assertFalse(no["experience_recorded"]); self.assertTrue(yes["experience_recorded"])
        self.assertEqual(data["experiences"][0]["promotion_status"],"OBSERVATION_ONLY")

    def test_verified_knowledge_loader_exposes_seed_but_not_pending_items(self):
        from scoreflow_agents.knowledge import load_verified_knowledge
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "knowledge.json"
            data = {
                "schema_version": 1, "items": [
                    {"topic_key":"ok","claim":"verified","curation_status":"VERIFIED"},
                    {"topic_key":"wait","claim":"not yet verified","curation_status":"PENDING"},
                ],
                "pending": [], "experiences": [], "experience_candidates": [], "audit_log": [],
            }
            path.write_text(json.dumps(data), encoding="utf-8")
            items = load_verified_knowledge(path)
        self.assertEqual([x["topic_key"] for x in items], ["ok"])


    def test_concurrent_curators_do_not_lose_verified_findings(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "shared.json"
            def curate(index):
                finding = self.finding(
                    topic_key=f"concurrent.topic.{index}",
                    claim=f"Verified independent fact {index}.",
                )
                return curate_knowledge(
                    path, [finding], run_id=f"parallel-{index}",
                    validator_report={"status":"REVIEW","source_content_confirmed":False},
                    integrity_report={"status":"PASS"},
                )
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(curate, range(8)))
            data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(sum(item["verified_findings_added"] for item in results), 8)
        saved = {item["topic_key"] for item in data["items"]}
        self.assertTrue({f"concurrent.topic.{i}" for i in range(8)}.issubset(saved))

    def test_generalized_experience_requires_three_runs_backtests_and_regression(self):
        weak=_assess_experience({"claim":"Rule","supporting_run_ids":["a"],"backtest_results":[{"status":"PASS"}],"regression_test_ids":[]})
        strong=_assess_experience({"claim":"Rule","supporting_run_ids":["a","b","c"],
            "backtest_results":[{"status":"PASS"}]*3,"regression_test_ids":["test_rule"]})
        self.assertEqual(weak["curation_status"],"PENDING_EXPERIENCE")
        self.assertEqual(strong["curation_status"],"VERIFIED_EXPERIENCE")

if __name__=="__main__": unittest.main()
