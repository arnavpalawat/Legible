"""suggest.build applies the same reportable filter as the report UI."""
import json

from suggest.build import main


def _finding(fid, did, source, x=0):
    return {
        "finding_id": fid, "side": "human", "issue": "cta_unclear", "title": fid, "detail": "d",
        "severity": "medium", "claim": "prediction", "source": source,
        "anchor": {"page_url": "https://s.example/", "bbox": [x, 0, 100, 100]},
        "summary": "s", "fix": "f", "evidence": {"detection_id": did},
    }


def _run(tmp_path, scan_meta=None):
    hf = tmp_path / "human_findings.json"
    hf.write_text(json.dumps([
        _finding("a", "foveacast.delayed_cta_discovery", "foveacast", x=0),
        _finding("b", "d1_rule.typography_readability", "d1_rule", x=500),
        _finding("c", "tribe.attention_drop", "tribe", x=1000),
    ]))
    args = ["--page", "https://s.example/", "--human-findings", str(hf), "--out", str(tmp_path / "s.json")]
    if scan_meta is not None:
        scan = tmp_path / "scan.json"
        scan.write_text(json.dumps({"meta": scan_meta}))
        args += ["--human", str(scan)]
    main(args)
    rep = json.loads((tmp_path / "s.json").read_text())
    return {fid for s in rep["suggestions"] for fid in s["finding_ids"]}


def test_low_signal_dropped_tribe_kept_without_scan(tmp_path):
    ids = _run(tmp_path)
    assert "b" not in ids and "a" in ids and "c" in ids


def test_tribe_dropped_when_scan_says_synthetic(tmp_path):
    ids = _run(tmp_path, {"tribe_real": False})
    assert "c" not in ids and "a" in ids


def test_tribe_kept_when_scan_says_real(tmp_path):
    ids = _run(tmp_path, {"tribe_real": True})
    assert "c" in ids
