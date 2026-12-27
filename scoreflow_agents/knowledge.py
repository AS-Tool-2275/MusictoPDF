"""Evidence-gated knowledge store. It never edits scores or promotes unverified claims."""
from __future__ import annotations
from datetime import datetime, timezone
from contextlib import contextmanager
import hashlib, json, os, re, tempfile, time
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

SCHEMA_VERSION = 1
TRUSTED_HOSTS = ("w3.org", "musicxml.com", "book.verovio.org", "verovio.org")
DEFAULT_TOPICS = (
    "MusicXML lyrics, syllabic and melisma semantics",
    "Tie, slur, accidental, repeat and pickup preservation",
    "Verovio page geometry, system breaks and vertical spacing",
    "Engraving clearance and projection typography",
    "OMR confidence, source provenance and independent validation",
)
SEED_PATH = Path(__file__).resolve().parents[1] / "knowledge" / "verified_principles.json"

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().casefold())

def _fingerprint(topic: str, claim: str) -> str:
    return hashlib.sha256((_norm(topic) + "\n" + _norm(claim)).encode()).hexdigest()

def _trusted(url: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").casefold()
    return p.scheme == "https" and any(host == h or host.endswith("." + h) for h in TRUSTED_HOSTS)

def assess_finding(raw: Mapping[str, Any]) -> dict[str, Any]:
    item = dict(raw)
    claim, topic = str(item.get("claim", "")).strip(), str(item.get("topic_key", "")).strip()
    title, excerpt = str(item.get("source_title", "")).strip(), str(item.get("evidence_excerpt", "")).strip()
    urls = item.get("source_urls", [])
    if isinstance(urls, str): urls = [urls]
    if not isinstance(urls, list): urls = []
    urls = list(dict.fromkeys(str(u).strip() for u in urls if str(u).strip()))
    authority = str(item.get("source_authority", "")).casefold()
    kind = str(item.get("evidence_type", "")).casefold()
    item.update({"claim":claim,"topic_key":topic,"source_title":title,"evidence_excerpt":excerpt,
                 "source_urls":urls,"assessed_at":_now()})
    if not all((claim,topic,title,excerpt,urls)):
        item.update(curation_status="PENDING",curation_reason="Missing claim/topic/source/evidence.")
    elif len(claim)>1200 or len(excerpt)>600:
        item.update(curation_status="REJECTED",curation_reason="Evidence field exceeds storage limit.")
    elif not all(_trusted(u) for u in urls):
        item.update(curation_status="PENDING",curation_reason="Source outside trusted registry.")
    else:
        hosts={urlparse(u).hostname.casefold() for u in urls if urlparse(u).hostname}
        normative=(authority=="normative" and kind in {"normative_spec","standard"}
                   and all((urlparse(u).hostname or "").casefold().endswith("w3.org") for u in urls))
        official=(authority=="official" and kind in {"official_documentation","official_reference"}
                  and ((str(item.get("scope","")).casefold()=="product_specific" and len(hosts)>=1)
                       or len(hosts)>=2))
        if normative or official:
            item.update(curation_status="VERIFIED",curation_reason="Trusted evidence threshold satisfied.",
                        fingerprint=_fingerprint(topic,claim))
        else:
            item.update(curation_status="PENDING",
                        curation_reason="Require one W3C normative source or two independent official hosts.")
    return item

def _seed() -> list[dict[str, Any]]:
    if not SEED_PATH.is_file(): return []
    payload=json.loads(SEED_PATH.read_text(encoding="utf-8"))
    return [dict(x) for x in payload.get("items",[]) if isinstance(x,Mapping)]

def _load(path: Path) -> dict[str, Any]:
    if path.is_file():
        data=json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data,dict) or data.get("schema_version")!=SCHEMA_VERSION:
            raise ValueError("Invalid/unsupported knowledge store; refusing overwrite.")
        for key in ("items","pending","experiences","experience_candidates","audit_log"):
            data.setdefault(key,[])
        return data
    return {"schema_version":SCHEMA_VERSION,"created_at":_now(),"updated_at":_now(),
            "items":_seed(),"pending":[],"experiences":[],"experience_candidates":[],
            "audit_log":[{"event":"INITIALIZED_FROM_VERIFIED_SEED","at":_now()}]}

def _atomic_write(path: Path, data: Mapping[str,Any]) -> None:
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=f".{path.name}.",suffix=".tmp",dir=str(path.parent))
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as stream:
            json.dump(data,stream,ensure_ascii=False,indent=2,sort_keys=True)
            stream.flush(); os.fsync(stream.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def default_knowledge_store_path() -> Path:
    configured = os.environ.get("SCOREFLOW_KNOWLEDGE_STORE")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(__file__).resolve().parents[1] / "knowledge" / "knowledge_base.json"


def load_verified_knowledge(store_path: str | Path | None = None) -> list[dict[str, Any]]:
    """Expose only curated facts to every ScoreFlow worker; never pass pending claims as rules."""
    path = Path(store_path).expanduser().resolve() if store_path else default_knowledge_store_path()
    store = _load(path)
    verified = []
    seen = set()
    for item in store["items"]:
        if item.get("curation_status") not in {"VERIFIED", "VERIFIED_EXPERIENCE"}:
            continue
        key = (str(item.get("topic_key", "")), _norm(str(item.get("claim", ""))))
        if key in seen:
            continue
        seen.add(key)
        verified.append({
            "topic_key": item.get("topic_key"),
            "claim": item.get("claim"),
            "source_title": item.get("source_title"),
            "source_urls": item.get("source_urls", []),
            "curation_status": item.get("curation_status"),
            "fingerprint": item.get("fingerprint"),
        })
    return verified

def _assess_experience(raw: Mapping[str,Any]) -> dict[str,Any]:
    item=dict(raw)
    raw_runs=item.get("supporting_run_ids",[])
    raw_tests=item.get("backtest_results",[])
    raw_regressions=item.get("regression_test_ids",[])
    runs=list(dict.fromkeys(str(x) for x in raw_runs if str(x))) if isinstance(raw_runs,list) else []
    tests=raw_tests if isinstance(raw_tests,list) else []
    regressions=list(dict.fromkeys(str(x) for x in raw_regressions if str(x))) if isinstance(raw_regressions,list) else []
    passed=isinstance(tests,list) and len(tests)>=3 and all(
        isinstance(x,Mapping) and str(x.get("status","")).upper()=="PASS" for x in tests)
    verified=len(runs)>=3 and passed and bool(regressions) and bool(str(item.get("claim","")).strip())
    item.update(curation_status="VERIFIED_EXPERIENCE" if verified else "PENDING_EXPERIENCE",
                curation_reason="Promotion threshold satisfied." if verified else
                "Need >=3 supporting runs, >=3 PASS backtests and >=1 regression test.",
                assessed_at=_now())
    return item


@contextmanager
def _knowledge_store_lock(path: Path, timeout_seconds: float = 60.0):
    """Serialize read-modify-write curation across concurrent Streamlit runs."""
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            if stream.read(1) == b"":
                stream.seek(0)
                stream.write(b"0")
                stream.flush()
            deadline = time.monotonic() + timeout_seconds
            while True:
                try:
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for knowledge-store lock: {lock_path}")
                    time.sleep(0.05)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

def _curate_knowledge_locked(store_path: str|Path, findings: list[Mapping[str,Any]]|None, *,
    run_id: str, validator_report: Mapping[str,Any], integrity_report: Mapping[str,Any],
    experience_candidates: list[Mapping[str,Any]]|None=None,
    final_musicxml_path: str|Path|None=None) -> dict[str,Any]:
    path=Path(store_path).expanduser().resolve(); store=_load(path)
    known={str(x.get("fingerprint")) for x in store["items"] if x.get("fingerprint")}
    topics={}
    seen_claims=set()
    for x in store["items"]:
        topic=str(x.get("topic_key","")); claim=_norm(str(x.get("claim","")))
        topics.setdefault(topic,{}).setdefault(claim,True)
        seen_claims.add((topic,claim))
    added=pending=duplicates=conflicts=0
    for raw in findings or []:
        if not isinstance(raw,Mapping): continue
        item=assess_finding(raw)
        if item["curation_status"]!="VERIFIED":
            store["pending"].append(item); pending+=1; continue
        topic=item["topic_key"]; claim=_norm(item["claim"])
        if (topic,claim) in seen_claims:
            duplicates+=1
            continue
        if topics.get(topic) and claim not in topics[topic]:
            item.update(curation_status="PENDING_CONFLICT",
                        curation_reason="Conflicts with verified claim; human review required.")
            store["pending"].append(item); pending+=1; conflicts+=1; continue
        if item["fingerprint"] in known: duplicates+=1; continue
        store["items"].append(item); known.add(item["fingerprint"])
        topics.setdefault(topic,{})[claim]=True
        seen_claims.add((topic,claim)); added+=1
    validator=str(validator_report.get("status","UNKNOWN")).upper()
    integrity=str(integrity_report.get("status","UNKNOWN")).upper()
    recorded=False
    if validator=="PASS" and integrity=="PASS" and validator_report.get("source_content_confirmed") is True:
        digest=None
        if final_musicxml_path and Path(final_musicxml_path).is_file():
            h=hashlib.sha256()
            with Path(final_musicxml_path).open("rb") as stream:
                for chunk in iter(lambda:stream.read(1024*1024),b""): h.update(chunk)
            digest=h.hexdigest()
        if not any(x.get("run_id")==run_id for x in store["experiences"]):
            store["experiences"].append({"run_id":run_id,"recorded_at":_now(),
                "musicxml_sha256":digest,"source_content_confirmed":True,
                "validator_status":validator,"integrity_status":integrity,
                "experience_type":"validated_run_observation","promotion_status":"OBSERVATION_ONLY",
                "note":"Evidence of one accepted run; not a generalized rule or model-weight update."})
            recorded=True
    promoted=waiting=0
    for raw in experience_candidates or []:
        if not isinstance(raw,Mapping): continue
        item=_assess_experience(raw)
        item["fingerprint"]=_fingerprint(str(item.get("topic_key","experience")),str(item.get("claim","")))
        target=store["items"] if item["curation_status"]=="VERIFIED_EXPERIENCE" else store["experience_candidates"]
        if not any(x.get("fingerprint")==item["fingerprint"] for x in target):
            target.append(item)
            if item["curation_status"]=="VERIFIED_EXPERIENCE": promoted+=1
            else: waiting+=1
    store["updated_at"]=_now()
    store["audit_log"].append({"event":"KNOWLEDGE_CURATED","at":store["updated_at"],"run_id":run_id,
        "verified_findings_added":added,"pending_findings":pending,"duplicates_ignored":duplicates,
        "conflicts_quarantined":conflicts,"experience_recorded":recorded,
        "experience_rules_promoted":promoted,"experience_rules_pending":waiting})
    _atomic_write(path,store)
    return {"status":"PASS","store_path":str(path),"verified_findings_added":added,
        "pending_findings":pending,"duplicates_ignored":duplicates,"conflicts_quarantined":conflicts,
        "experience_recorded":recorded,"experience_rules_promoted":promoted,
        "experience_rules_pending":waiting,"verified_knowledge_count":len(store["items"]),
        "experience_record_count":len(store["experiences"])}


def curate_knowledge(store_path: str|Path, findings: list[Mapping[str,Any]]|None, *,
    run_id: str, validator_report: Mapping[str,Any], integrity_report: Mapping[str,Any],
    experience_candidates: list[Mapping[str,Any]]|None=None,
    final_musicxml_path: str|Path|None=None) -> dict[str,Any]:
    """Atomically serialize the complete knowledge-store read/curate/write cycle."""
    path = Path(store_path).expanduser().resolve()
    with _knowledge_store_lock(path):
        return _curate_knowledge_locked(
            path, findings, run_id=run_id, validator_report=validator_report,
            integrity_report=integrity_report,
            experience_candidates=experience_candidates,
            final_musicxml_path=final_musicxml_path,
        )
