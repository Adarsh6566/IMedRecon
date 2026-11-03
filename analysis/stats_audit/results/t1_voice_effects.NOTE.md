# Note on `t1_voice_effects.csv` (added in v0.3.6; the CSV itself is unchanged)

For the rows with `scenario = random_voice` the column `estimand` (0.01999 for `rho_param` 0.02, 0.02 for 0.05) is the value fitted by `sim_t1.py`
on 200 voice multipliers drawn once. Each simulated run draws new multipliers, so the population mean that the runs actually target is different:
**1.972% (`rho_param` 0.02) and 1.979% (0.05)**, from a deterministic calculation with 4,000,000 draws (SE 0.002 points) in
`audit_01d_claims_v035.py` (items T1h2, T1h5; output `audit_01d_claims_v035.json`). The `false_cert` of those rows is therefore the certification rate at about
1.97-1.98%, not at 2.00%. A lower target makes certification more likely, so the reported rates (12.4% and 16.4%) are somewhat higher than they would be at
exactly 2.00%; the size of the difference was not quantified because no simulation was rerun. The fixed-voice rows were calibrated on their exact (non-random) targets and are not affected.
