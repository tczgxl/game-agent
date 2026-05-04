# Combat Policy A/B Compare

- compared_at_utc: 2026-04-19T13:21:31.440807+00:00
- dataset_rows: 1047

## Headline Metrics

| metric | mlp_candidate | linear_intent | delta (b-a) |
|---|---:|---:|---:|
| accuracy | 0.6667 | 0.5110 | -0.1557 |
| pairwise_accuracy | 0.8878 | 0.7503 | -0.1375 |
| top3_accuracy | 0.9112 | 0.8367 | -0.0745 |
| avg_regret_weighted_error | 3.3144 | 2.8608 | -0.4537 |

## Focus Intent Metrics

| intent | mlp_candidate | linear_intent | delta (b-a) |
|---|---:|---:|---:|
| output_mid_loss | 0.5636 | 0.3509 | -0.2127 |
| transition_setup | 0.7029 | 0.6057 | -0.0971 |
| cycle_setup | 0.4783 | 0.3913 | -0.0870 |
| output_zero_loss | 0.8458 | 0.7562 | -0.0896 |

## Focus Capture-Tag Metrics

| tag | mlp_candidate | linear_intent | delta (b-a) |
|---|---:|---:|---:|
| live_coach | 0.5000 | 0.0955 | -0.4045 |
| piles_present | 0.3171 | 0.0244 | -0.2927 |
| pressure_none | 0.3200 | 0.1600 | -0.1600 |
| pressure_high | 0.5708 | 0.1038 | -0.4670 |
| multi_enemy | 0.3819 | 0.0764 | -0.3056 |
| single_enemy | 0.6000 | 0.1118 | -0.4882 |
