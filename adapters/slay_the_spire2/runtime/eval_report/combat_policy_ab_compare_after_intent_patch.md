# Combat Policy A/B Compare

- compared_at_utc: 2026-04-19T13:29:55.021249+00:00
- dataset_rows: 843

## Headline Metrics

| metric | old_promoted | new_candidate | delta (b-a) |
|---|---:|---:|---:|
| accuracy | 0.3843 | 0.7900 | +0.4057 |
| pairwise_accuracy | 0.5818 | 0.8252 | +0.2434 |
| top3_accuracy | 0.7011 | 0.9288 | +0.2278 |
| avg_regret_weighted_error | 2.7322 | 2.2029 | -0.5293 |

## Focus Intent Metrics

| intent | old_promoted | new_candidate | delta (b-a) |
|---|---:|---:|---:|
| output_mid_loss | 0.3107 | 0.7680 | +0.4573 |
| transition_setup | - | - | - |
| cycle_setup | - | - | - |
| output_zero_loss | 0.9630 | 0.9630 | +0.0000 |

## Focus Capture-Tag Metrics

| tag | old_promoted | new_candidate | delta (b-a) |
|---|---:|---:|---:|
| live_coach | 0.4268 | 0.8505 | +0.4237 |
| piles_present | 0.4421 | 0.7895 | +0.3474 |
| pressure_none | 0.3916 | 0.7902 | +0.3986 |
| pressure_high | 0.4286 | 0.8776 | +0.4490 |
| multi_enemy | 0.3560 | 0.7906 | +0.4346 |
| single_enemy | 0.4543 | 0.8761 | +0.4217 |
