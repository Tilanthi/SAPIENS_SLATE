"""Tests for the OPTIONAL SAPIENS-gates adapter.

Entire module is skipped when the optional 'sapiens' dependency is absent —
SLATE's own suite must never depend on it.
"""
import json
import pathlib
import sys

import pytest

pytest.importorskip("sapiens", reason="optional SAPIENS gates layer not installed")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from integrations.sapiens_gates import adapter  # noqa: E402

HERE = pathlib.Path(__file__).parent


def _base(**kw):
    d = {
        "id": "cand",
        "mc_p_value": 0.001,
        "null_description": "block-shuffled MC n=1000",
        "no_lookahead_verified": True,
        "costs_modeled": True,
        "oos_passed": True,
        "has_mechanism": True,
    }
    d.update(kw)
    return d


def test_no_null_forces_uncalibrated_and_not_entered():
    out = adapter.evaluate_candidates(
        [_base(id="no-null", mc_p_value=None, null_description=None)]
    )
    (o,) = out["outcomes"]
    assert o["calibration_status"] == "uncalibrated"
    assert o["entered"] is False


def test_null_without_description_rejected():
    with pytest.raises(ValueError, match="null_description"):
        adapter.candidate_to_gate_inputs(_base(null_description=""))


def test_missing_oos_never_maps_to_not_applicable():
    gi = adapter.candidate_to_gate_inputs(_base(oos_passed=None))
    assert gi.holdout_passed is False  # not None — holdout always applicable


def test_strong_ranks_above_weak_and_weak_never_enters():
    out = adapter.evaluate_candidates(
        [
            _base(id="strong"),
            _base(id="weak", mc_p_value=None, null_description=None,
                  no_lookahead_verified=False, oos_passed=None),
        ]
    )
    by_id = {o["candidate_id"]: o for o in out["outcomes"]}
    assert by_id["weak"]["entered"] is False
    assert by_id["strong"]["rank_score"] > by_id["weak"]["rank_score"]


def test_honesty_banner_present():
    out = adapter.evaluate_candidates([_base()])
    assert out["honesty"]["discoveries_claimed"] == 0
    assert out["honesty"]["profits_claimed"] == 0


def test_example_file_runs_end_to_end():
    cands = json.loads((HERE / "example_candidates.json").read_text())
    out = adapter.evaluate_candidates(cands, run_id="example")
    assert len(out["outcomes"]) == 3
    by_id = {o["candidate_id"]: o for o in out["outcomes"]}
    assert by_id["overfit-sweep-winner-4711"]["entered"] is False
