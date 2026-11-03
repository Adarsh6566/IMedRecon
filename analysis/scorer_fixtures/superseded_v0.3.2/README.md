# Superseded v0.3.2 scorer-fixture reports (do not use)

`fixture_report.json`, `fuzz_report.json` and `fuzz_results.txt` here were produced by `fuzz_gaming.py` before v0.3.3 changed its
comparison helper (an undefined IAR was converted to 0.0, which counted cases with no accepted field as comparable). The current
reports are one folder up. Nothing reads this folder; `analysis/check_consistency.py` checks that.
