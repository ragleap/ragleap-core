# Public machine-condition dataset review

**Checked:** 2026-12-15
**Scope:** public dataset records and their stated terms. File sizes and field descriptions below come from the linked UCI Machine Learning Repository records.

| Dataset | License and size | What it measures | Decision |
|---|---|---|---|
| [AI4I 2020 Predictive Maintenance](https://archive.ics.uci.edu/dataset/601/ai4i%2B2020%2Bpredictive%2Bmaintenance%2Bdataset), DOI [10.24432/C5HS5C](https://doi.org/10.24432/C5HS5C) | CC BY 4.0; 10,000 rows, 14 features; UCI lists the CSV at about 509.8 KB. The downloaded archive's CSV member is 522,048 bytes. | Synthetic process and machine-condition records, including temperatures, rotational speed, torque, tool wear, and machine/failure labels. UDI is a row identifier; the source has no timestamp column. | Selected for a bounded local replay. The adapter maps UDI order to synthetic replay seconds and explicitly does not claim source time. No source rows are committed. |
| [Condition Monitoring of Hydraulic Systems](https://archive.ics.uci.edu/ml/datasets/condition%2Bmonitoring%2Bof%2Bhydraulic%2Bsystems), DOI [10.24432/C5CW21](https://doi.org/10.24432/C5CW21) | CC BY 4.0; 2,205 instances; UCI lists a 73.1 MB archive. | Hydraulic test-rig pressures, flows, temperatures, vibration, cooling efficiency, and fault conditions. | Not selected: the archive exceeds the CSV replay adapter's 5,000,000-byte hard cap and uses a different multi-file layout. |
| [MetroPT-3](https://archive.ics.uci.edu/dataset/791/metropt%2B3%2Bdataset), DOI [10.24432/C5VW3R](https://doi.org/10.24432/C5VW3R) | CC BY 4.0; 1,516,948 rows, 15 features; UCI lists the CSV at 208.2 MB. | Timestamped operational metro-train compressor measurements, including pressure, temperature, current, and digital sensor signals. | Not selected: the source file is far above the adapter's hard size cap. A reviewed excerpt could be considered separately. |

## Selected source and attribution

The adapter supports the AI4I 2020 CSV published by S. Matzka through the UCI Machine Learning Repository, DOI [10.24432/C5HS5C](https://doi.org/10.24432/C5HS5C), licensed under [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). UCI cites “Explainable Artificial Intelligence for Predictive Maintenance Applications,” International Conference on Artificial Intelligence for Industries. The official archive is [ai4i2020.csv](https://archive.ics.uci.edu/static/public/601/ai4i+2020+predictive+maintenance+dataset.zip).

The package does not include the dataset. Tests use an invented two-row fixture with the source header. The real UCI archive was streamed locally for a one-time loader check; it was not saved in the repository.

## Limits

- AI4I is synthetic, not recorded from a real machine.
- UDI is an identifier, not elapsed time. The adapter uses row order with a synthetic one-second interval. `sim_time_s` is not a measured timestamp.
- The loader emits rotational speed converted from rpm to rad/s, torque in N*m, tool wear converted from minutes to seconds, and the dimensionless failure flags. It ignores the temperature and categorical columns.
- The adapter remains observe-only and inherits the generic CSV parser's byte, row, field, range, and time-span caps. It makes no maintenance, failure-prediction, or safety claim.
