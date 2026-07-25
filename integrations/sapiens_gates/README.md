# OPTIONAL: SAPIENS discovery-gates second opinion

**Status: opt-in, side-by-side, OFF by default. Nothing in `slate_core` imports
this directory, and this directory never imports `slate_core`.**

SLATE already has its own trading gating — Monte Carlo survival, out-of-sample
testing (CSCV/CPCV), forward looks, and backtests with brutally honest costs.
**This layer does not replace, wrap, or modify any of that.** It is an extra,
independent evidence-hygiene lens borrowed from scientific-discovery vetting:
the `sapiens.gates` subpackage (DG-0..DG-5) from
[thebeastagi/SAPIENS](https://github.com/thebeastagi/SAPIENS) (Apache-2.0,
stdlib-only).

What it adds when you point it at a *family* of strategy candidates:

| Gate machinery | What it means for strategies |
|---|---|
| Null provenance (Phase 1) | every candidate must state *which* null its p-value came from; "no null" is logged and forces UNCALIBRATED — never a silent pass |
| Family-wide BH-FDR | multiplicity control across the whole sweep family, not per-candidate |
| ENTRY / RANK decoupling | admission needs significance + holdout; maturity (mechanism, forward test, cross-asset confirmation) only affects rank |
| Bounded shortlist | top-K throttle — a 5000-variant sweep can't flood you with "winners" |
| Anti-gaming guards | e.g. missing holdout can't slip in as "not applicable"; cherry-picked subsets don't get robust-σ credit |

## Honesty contract

- **Discoveries claimed: 0. Profits claimed: 0.** This layer only triages
  evidence; it cannot make a strategy good.
- All evidence fields default to the *weakest* value (False / no null →
  UNCALIBRATED). You must explicitly assert what your run actually verified.
- Tilanthi's own SLATE flow does not need this and is not expected to adopt
  it; it exists so the two vetting philosophies can be compared side-by-side.

## Install (only if you want it)

```bash
pip install 'git+https://github.com/thebeastagi/SAPIENS'
```

Without it, SLATE runs exactly as before; the adapter raises a clear
ImportError with this hint, and its tests auto-skip.

## Run

```bash
# from the repo root
python -m integrations.sapiens_gates.adapter \
    integrations/sapiens_gates/example_candidates.json my-run-id
```

Input = JSON list of candidate dicts (schema documented at the top of
[`adapter.py`](./adapter.py) — id, `mc_p_value` + `null_description`,
`no_lookahead_verified`, `costs_modeled`, `oos_passed`,
`forward_test_passed`, `cross_asset_confirmed`, `has_mechanism`, optional
surprise inputs). Output = the gates' `FamilyResult` JSON (per-candidate
tier / entered / rank / calibration + bounded shortlist) plus an explicit
honesty banner.

To feed it real SLATE output, export your sweep/validation results to that
JSON shape (e.g. from `honest_sweep_results.csv` + your MC validation
p-values) — by design there is no automatic hook into SLATE internals.

## Tests

```bash
pytest integrations/sapiens_gates/ -q   # auto-skips if sapiens not installed
```
