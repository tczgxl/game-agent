# Combat High-Disagreement Review Queue

- item_count: 40
- transition_rows_seen: 45
- queue_candidates: 42
- routine_filtered_out: 3
- capture_matches: 40

## Written Categories

- defeat_review: 9
- teacher_actual_disagreement: 17
- teacher_uncertain_review: 10
- combat_high_disagreement_review: 4

## Router Routes

- global_default: 45

## Top Items

- [238.0] defeat_review turn=4 teacher=end_turn:结束回合 actual=play_card:岿然不动 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn4_20260416_012209.json scene=c5e5852ba41415edca532ad4150b7a4dbc52cf41
  teacher_top#1 end_turn:结束回合 target=#None score=67.6 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:痛击 target=化石追踪者#0 score=49.84 rel_conf=0.45 gap=17.76
  teacher_top#3 play_card:岿然不动 target=#None score=49.6 rel_conf=0.4 gap=18.0
- [237.0] defeat_review turn=4 teacher=end_turn:结束回合 actual=play_card:防御 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn4_20260416_012207.json scene=de389bdfee32a0ed247895e4c4cd9092cc1988e1
  teacher_top#1 end_turn:结束回合 target=#None score=59.8 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=化石追踪者#0 score=42.34 rel_conf=0.45 gap=17.46
  teacher_top#3 play_card:痛击 target=化石追踪者#0 score=42.24 rel_conf=0.45 gap=17.56
- [236.0] defeat_review turn=3 teacher=end_turn:结束回合 actual=play_card:防御 router=play_card:余烬 global=play_card:余烬 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn3_20260416_012202.json scene=8db13c82b755528eed02cf66a5fdea4b30d674f6
  teacher_top#1 end_turn:结束回合 target=#None score=75.4 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=化石追踪者#0 score=57.94 rel_conf=0.45 gap=17.46
  teacher_top#3 play_card:余烬 target=化石追踪者#0 score=57.84 rel_conf=0.45 gap=17.56
- [231.0] defeat_review turn=3 teacher=play_card:余烬 actual=end_turn:结束回合 router=play_card:余烬 global=play_card:余烬 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn3_20260416_012204.json scene=35434f79cc3cd5a1bc4e304ae17c623b12382b76
  teacher_top#1 play_card:余烬 target=化石追踪者#0 score=70.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:重振精神 target=#None score=70.5 rel_conf=0.4 gap=0.14
  teacher_top#3 play_card:血墙 target=#None score=70.4 rel_conf=0.4 gap=0.24
- [228.0] defeat_review turn=2 teacher=end_turn:结束回合 actual=play_card:放血 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #5 | current router policy...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn2_20260416_012155.json scene=222d196aadc001877d0304b11a0422927822e6ad
  teacher_top#1 end_turn:结束回合 target=#None score=75.4 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:剑柄打击 target=化石追踪者#0 score=57.94 rel_conf=0.45 gap=17.46
  teacher_top#3 play_card:痛击 target=化石追踪者#0 score=57.84 rel_conf=0.45 gap=17.56
- [217.0] defeat_review turn=2 teacher=play_card:痛击 actual=play_card:痛击 router=play_card:岿然不动 global=play_card:岿然不动 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy d...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn2_20260416_012158.json scene=9d516049929b2c8af6eaa25b1bcc938b59e8c185
  teacher_top#1 play_card:痛击 target=化石追踪者#0 score=83.74 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:岿然不动 target=#None score=83.5 rel_conf=0.4 gap=0.24
  teacher_top#3 end_turn:结束回合 target=#None score=79.4 rel_conf=0.9 gap=4.34
- [184.0] defeat_review turn=2 teacher=play_card:剑柄打击 actual=play_card:剑柄打击 router=play_card:剑柄打击 global=play_card:剑柄打击 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | targeted action needs t...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn2_20260416_012157.json scene=f936398fb839409553eccf50cdf906aeb1d7a161
  teacher_top#1 play_card:剑柄打击 target=化石追踪者#0 score=70.94 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:痛击 target=化石追踪者#0 score=70.94 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:岿然不动 target=#None score=70.7 rel_conf=0.4 gap=0.24
- [162.0] defeat_review turn=2 teacher=end_turn:结束回合 actual=end_turn:结束回合 router=end_turn:结束回合 global=end_turn:结束回合 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn2_20260416_012159.json scene=0a9e7f801c0bae0dc9712b70151630f1fbe0dba4
  teacher_top#1 end_turn:结束回合 target=#None score=91.4 rel_conf=0.9 gap=0.0
- [162.0] defeat_review turn=1 teacher=end_turn:结束回合 actual=end_turn:结束回合 router=end_turn:结束回合 global=end_turn:结束回合 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn1_20260416_012153.json scene=e82c3f26656e87e5de25c3e940c44a0c31e13d3c
  teacher_top#1 end_turn:结束回合 target=#None score=61.2 rel_conf=0.9 gap=0.0
- [113.0] teacher_actual_disagreement turn=6 teacher=play_card:打击 actual=play_card:痛击 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.214286
  reasons: normalized HP loss 0.214 reached the high-loss threshold 0.20 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn6_20260416_012027.json scene=6296fd60ff3a52808da30d530044e714c40c44a0
  teacher_top#1 play_card:打击 target=海洋混混#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=海洋混混#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=海洋混混#0 score=102.04 rel_conf=0.45 gap=0.0
- [111.0] teacher_actual_disagreement turn=4 teacher=play_card:打击 actual=play_card:防御 router=play_card:痛击 global=play_card:痛击 result=partial hp_loss=0.214286
  reasons: normalized HP loss 0.214 reached the high-loss threshold 0.20 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn4_20260416_012016.json scene=e203e58da257c2feece2fc7bfcfe0101e5db7c6a
  teacher_top#1 play_card:打击 target=海洋混混#0 score=65.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=海洋混混#0 score=65.64 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:痛击 target=海洋混混#0 score=65.54 rel_conf=0.45 gap=0.1
- [109.0] teacher_actual_disagreement turn=1 teacher=play_card:打击 actual=end_turn:结束回合 router=end_turn:结束回合 global=end_turn:结束回合 result=partial hp_loss=0.2
  reasons: normalized HP loss 0.200 reached the high-loss threshold 0.20 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is still low/moderate | teacher top-1 and next distin...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn1_20260416_012121.json scene=4d24a7fce01cfaad029927c15bcf2a6adbe2fbb7
  teacher_top#1 play_card:打击 target=蟾蜍蝌蚪#0 score=94.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=蟾蜍蝌蚪#1 score=94.03 rel_conf=0.45 gap=0.01
  teacher_top#3 end_turn:结束回合 target=#None score=89.8 rel_conf=0.9 gap=4.24
- [104.0] teacher_actual_disagreement turn=3 teacher=play_card:打击 actual=play_card:放血 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.214286
  reasons: normalized HP loss 0.214 reached the high-loss threshold 0.20 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is still low/moderate | teacher top-1 and next distin...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn3_20260416_012009.json scene=b2cf7dcfd9172b9c4084ce19e00b78cc03cfcb18
  teacher_top#1 play_card:打击 target=海洋混混#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=海洋混混#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:放血 target=#None score=101.9 rel_conf=0.4 gap=0.14
- [104.0] teacher_actual_disagreement turn=2 teacher=play_card:打击 actual=play_card:放血 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.214286
  reasons: normalized HP loss 0.214 reached the high-loss threshold 0.20 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is still low/moderate | teacher top-1 and next distin...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn2_20260416_012002.json scene=d30936d5de77d363a51f459eac240ffbab31377a
  teacher_top#1 play_card:打击 target=海洋混混#0 score=81.24 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=海洋混混#0 score=81.24 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:放血 target=#None score=81.1 rel_conf=0.4 gap=0.14
- [103.0] teacher_actual_disagreement turn=2 teacher=play_card:打击 actual=play_card:痛击 router=play_card:痛击 global=play_card:痛击 result=partial hp_loss=0.2
  reasons: normalized HP loss 0.200 reached the high-loss threshold 0.20 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn2_20260416_012128.json scene=dc990d6c3091fc809f11578993a60f6f91c824df
  teacher_top#1 play_card:打击 target=蟾蜍蝌蚪#0 score=83.94 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=蟾蜍蝌蚪#1 score=83.93 rel_conf=0.45 gap=0.01
  teacher_top#3 play_card:痛击 target=蟾蜍蝌蚪#0 score=83.84 rel_conf=0.45 gap=0.1
- [102.0] teacher_actual_disagreement turn=2 teacher=play_card:打击 actual=play_card:放血 router=play_card:痛击 global=play_card:痛击 result=partial hp_loss=0.2
  reasons: normalized HP loss 0.200 reached the high-loss threshold 0.20 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #5 | teacher confidence is still low/moderate | teacher top-1 and next distin...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn2_20260416_012125.json scene=619da5a7cc88a8679758882c520c941f00da4259
  teacher_top#1 play_card:打击 target=蟾蜍蝌蚪#0 score=70.84 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=蟾蜍蝌蚪#1 score=70.83 rel_conf=0.45 gap=0.01
  teacher_top#3 play_card:痛击 target=蟾蜍蝌蚪#0 score=70.74 rel_conf=0.45 gap=0.1
- [99.0] teacher_actual_disagreement turn=3 teacher=end_turn:结束回合 actual=play_card:余烬 router=play_card:余烬 global=play_card:余烬 result=partial hp_loss=0.2
  reasons: normalized HP loss 0.200 reached the high-loss threshold 0.20 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | current router poli...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn3_20260416_012136.json scene=1d73cc14ebf795c6cba24478288a3866537730aa
  teacher_top#1 end_turn:结束回合 target=#None score=75.4 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=蟾蜍蝌蚪#0 score=57.84 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:打击 target=蟾蜍蝌蚪#1 score=57.83 rel_conf=0.45 gap=17.57
- [93.0] teacher_actual_disagreement turn=5 teacher=play_card:打击 actual=play_card:防御 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.214286
  reasons: normalized HP loss 0.214 reached the high-loss threshold 0.20 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is still low/moderate | teacher top-1 and next distin...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn5_20260416_012021.json scene=60f1dffecdf265a61ed6b6d7cc67ae9e21c2fd23
  teacher_top#1 play_card:打击 target=海洋混混#0 score=73.34 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:放血 target=#None score=73.2 rel_conf=0.4 gap=0.14
  teacher_top#3 play_card:防御 target=#None score=73.1 rel_conf=0.4 gap=0.24
- [93.0] teacher_actual_disagreement turn=4 teacher=play_card:打击 actual=play_card:痛击 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.0
  reasons: inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #2 | teacher confidence is still low/moderate | teacher top-1 and next distinct option a...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn4_20260416_012105.json scene=36fe71476fd5fc17125ff54ff537fabcbae0c3b3
  teacher_top#1 play_card:打击 target=噬尸蛞蝓#0 score=101.94 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:痛击 target=噬尸蛞蝓#0 score=101.84 rel_conf=0.45 gap=0.1
  teacher_top#3 play_card:防御 target=#None score=101.7 rel_conf=0.4 gap=0.24
- [93.0] teacher_actual_disagreement turn=3 teacher=end_turn:结束回合 actual=play_card:剑柄打击 router=play_card:余烬 global=play_card:余烬 result=partial hp_loss=0.2
  reasons: normalized HP loss 0.200 reached the high-loss threshold 0.20 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #2 | current router policy disagrees with teacher top-1 | global policy disag...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn3_20260416_012133.json scene=a2efe8a6f74c2be39c198294937340e75f9a594d
  teacher_top#1 end_turn:结束回合 target=#None score=67.6 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:剑柄打击 target=蟾蜍蝌蚪#0 score=50.04 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:打击 target=蟾蜍蝌蚪#0 score=50.04 rel_conf=0.45 gap=17.56