# Combat Policy A/B Compare

- compared_at_utc: 2026-04-19T13:21:02.865143+00:00
- dataset_rows: 1047

## Headline Metrics

| metric | old_promoted | new_candidate | delta (b-a) |
|---|---:|---:|---:|
| accuracy | 0.3171 | 0.6667 | +0.3496 |
| pairwise_accuracy | 0.5835 | 0.8878 | +0.3042 |
| top3_accuracy | 0.6046 | 0.9112 | +0.3066 |
| avg_regret_weighted_error | 3.8743 | 3.3144 | -0.5599 |

## Focus Intent Metrics

| intent | old_promoted | new_candidate | delta (b-a) |
|---|---:|---:|---:|
| output_mid_loss | 0.3109 | 0.5636 | +0.2527 |
| transition_setup | 0.1200 | 0.7029 | +0.5829 |
| cycle_setup | 0.1304 | 0.4783 | +0.3478 |
| output_zero_loss | 0.3731 | 0.8458 | +0.4726 |

## Focus Capture-Tag Metrics

| tag | old_promoted | new_candidate | delta (b-a) |
|---|---:|---:|---:|
| live_coach | 0.3503 | 0.5000 | +0.1497 |
| piles_present | 0.3659 | 0.3171 | -0.0488 |
| pressure_none | 0.4800 | 0.3200 | -0.1600 |
| pressure_high | 0.3538 | 0.5708 | +0.2170 |
| multi_enemy | 0.2847 | 0.3819 | +0.0972 |
| single_enemy | 0.4059 | 0.6000 | +0.1941 |
