"""OPTIONAL adapter: SLATE strategy candidates -> SAPIENS discovery gates.

This module is a *second-opinion* evaluation layer, NOT part of SLATE's own
trading gating (Monte Carlo survival, OoS/CSCV, forward looks, honest-cost
backtests). It never imports ``slate_core`` and nothing in ``slate_core``
imports it — the two are coupled only through plain JSON/dicts you pass in.

It maps each strategy candidate onto the domain-neutral ``GateInputs`` of the
SAPIENS gates subpackage (github.com/thebeastagi/SAPIENS, Apache-2.0) and runs
the whole family through ENTRY / RANK / shortlist with family-wide BH-FDR.

HONESTY CONTRACT
----------------
* Nothing here makes a strategy profitable or "discovered". The gates only
  add evidence-hygiene triage (null provenance, holdout status, FDR across
  the family, bounded shortlist). Discoveries claimed: 0. Profits claimed: 0.
* Every evidence field defaults to the *weakest* honest value (False / no
  null constructed -> UNCALIBRATED). You must explicitly assert what your
  SLATE run actually verified.
* If ``sapiens`` is not installed, importing this module still works; calling
  the evaluation functions raises a clear error with install instructions.

Candidate dict schema (all evidence keys explicit; weak defaults):

  id                    str   (required) unique candidate id
  mc_p_value            float|None  p-value from SLATE's Monte Carlo /
                              permutation null (e.g. rigorous_validation).
                              None => "no null constructed" => UNCALIBRATED.
  null_description      str   REQUIRED when mc_p_value is given — say which
                              null (e.g. "block-shuffled returns MC, n=1000").
  no_lookahead_verified bool  default False  } provenance_ok = both True
  costs_modeled         bool  default False  } (honest costs + no lookahead)
  method_integrity      float default 0.5   analysis soundness in [0,1]
  oos_passed            bool|None default None  out-of-sample holdout verdict
                              (CSCV/CPCV/forward window). None = not run.
                              NOTE: in gates semantics holdout_passed=None is
                              the "holdout not applicable" class; for trading
                              strategies a holdout is ALWAYS applicable, so
                              None is mapped to False (holdout missing = not
                              passed), never to the not-applicable class.
  forward_test_passed   bool  default False  live/paper forward look passed
                              -> has_replication
  cross_asset_confirmed bool  default False  independently confirmed on a
                              different asset/venue/timeframe
                              -> orthogonal_confirmation
  has_mechanism         bool  default False  documented economic rationale
  observed_sharpe       float|None   optional G-03 surprise inputs: only used
  expected_sharpe       float|None   when observed+expected+expected_sigma+
  expected_sharpe_sigma float|None   citation are ALL provided
  expectation_citation  str|None
  notes                 str   free text (dossier only)

Usage:
  python -m integrations.sapiens_gates.adapter candidates.json [run_id]
"""

from __future__ import annotations

import json
import sys
from typing import Any

_INSTALL_HINT = (
    "The optional SAPIENS gates layer requires the 'sapiens' package "
    "(Apache-2.0):\n"
    "  pip install 'git+https://github.com/thebeastagi/SAPIENS'\n"
    "SLATE itself runs fine without it — this layer is opt-in."
)


def _require_sapiens():
    try:
        from sapiens import gates  # noqa: F401
        return gates
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise ImportError(_INSTALL_HINT) from exc


def candidate_to_gate_inputs(cand: dict[str, Any]):
    """Map one SLATE candidate dict to a ``sapiens.gates.GateInputs``."""
    g = _require_sapiens()

    if "id" not in cand or not str(cand["id"]).strip():
        raise ValueError("candidate needs a non-empty 'id'")

    mc_p = cand.get("mc_p_value")
    if mc_p is not None:
        desc = (cand.get("null_description") or "").strip()
        if not desc:
            raise ValueError(
                f"{cand['id']}: mc_p_value given without null_description — "
                "say which null was constructed (honesty requirement)"
            )
        if not (0.0 < float(mc_p) <= 1.0):
            raise ValueError(f"{cand['id']}: mc_p_value must be in (0, 1]")
        null = g.NullProvenance(
            kind=g.NullKind.BEST_AVAILABLE,
            description=desc,
            external_data_required=False,
            external_data_fetched=False,
            sigma_under_null=g.pvalue_to_sigma(float(mc_p)),
            notes="p-value from SLATE Monte Carlo/permutation validation",
        )
    else:
        # Explicit "no null constructed" record -> forces UNCALIBRATED.
        null = g.no_null()

    mi = float(cand.get("method_integrity", 0.5))
    if not (0.0 <= mi <= 1.0):
        raise ValueError(f"{cand['id']}: method_integrity must be in [0,1]")

    # Holdout is ALWAYS applicable to a trading strategy; never map to the
    # gates' "not-applicable" (None) class, which is for deductive/single-obs
    # domains and would soften the entry gate here.
    oos = cand.get("oos_passed")
    holdout_passed = bool(oos) if oos is not None else False

    observed = cand.get("observed_sharpe")
    expected = cand.get("expected_sharpe")
    exp_sigma = cand.get("expected_sharpe_sigma")
    citation = cand.get("expectation_citation")
    if None not in (observed, expected, exp_sigma) and citation:
        observed_value = float(observed)
        expectation = g.LiteratureExpectation(
            expected=float(expected),
            expected_sigma=float(exp_sigma),
            citation=str(citation),
        )
    else:
        observed_value, expectation = None, None

    return g.GateInputs(
        candidate_id=str(cand["id"]),
        domain=g.Domain.GENERIC.value,
        provenance_ok=bool(cand.get("no_lookahead_verified", False))
        and bool(cand.get("costs_modeled", False)),
        method_integrity=mi,
        null=null,
        has_mechanism=bool(cand.get("has_mechanism", False)),
        has_replication=bool(cand.get("forward_test_passed", False)),
        orthogonal_confirmation=bool(cand.get("cross_asset_confirmed", False)),
        holdout_passed=holdout_passed,
        observed_value=observed_value,
        literature_expectation=expectation,
        notes=str(cand.get("notes", "")),
        tags=("slate-strategy",),
    )


def evaluate_candidates(
    candidates: list[dict[str, Any]], run_id: str = "slate-gates-run"
) -> dict[str, Any]:
    """Run a family of SLATE candidate dicts through the SAPIENS gates.

    Returns ``FamilyResult.to_dict()`` plus an explicit honesty banner.
    """
    g = _require_sapiens()
    inputs = [candidate_to_gate_inputs(c) for c in candidates]
    result = g.evaluate_family(inputs, run_id=run_id)
    out = result.to_dict()
    out["honesty"] = {
        "layer": "optional second opinion — does NOT replace SLATE's own "
        "MC-survival/OoS/forward/honest-cost gating",
        "discoveries_claimed": 0,
        "profits_claimed": 0,
    }
    return out


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 2
    with open(argv[0], "r", encoding="utf-8") as fh:
        candidates = json.load(fh)
    if not isinstance(candidates, list):
        raise SystemExit("input JSON must be a list of candidate objects")
    run_id = argv[1] if len(argv) > 1 else "slate-gates-run"
    print(json.dumps(evaluate_candidates(candidates, run_id=run_id), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
