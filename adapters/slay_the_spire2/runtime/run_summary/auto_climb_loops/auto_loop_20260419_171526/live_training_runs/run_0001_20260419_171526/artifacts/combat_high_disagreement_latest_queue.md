# Combat High-Disagreement Review Queue

- item_count: 198
- transition_rows_seen: 35
- queue_candidates: 28
- routine_filtered_out: 7
- capture_matches: 198

## Written Categories

- teacher_actual_disagreement: 77
- teacher_uncertain_review: 20
- combat_high_disagreement_review: 5
- defeat_review: 81
- severe_hp_loss_review: 15

## Router Routes

- global_default: 35

## Preserved Existing Labels

- preserved_manual_label_items: 170

## Top Items

- [98.0] teacher_actual_disagreement turn=3 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:痛击 global=play_card:痛击 result=victory hp_loss=0.1125
  reasons: normalized HP loss is already noticeable at 0.113 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #5 | teacher confidence is still low/moderate | teacher top-1 and next distinct option ar...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn3_20260419_171711.json scene=4dc3f321e90c99cb42555ae0e99d6a1efeeaacc7
  teacher_top#1 play_card:打击 target=缩小甲虫#0 score=78.54 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=缩小甲虫#0 score=78.54 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=缩小甲虫#0 score=78.54 rel_conf=0.45 gap=0.0
- [92.0] teacher_actual_disagreement turn=5 teacher=play_card:打击 actual=play_card:痛击 router=play_card:重锤 global=play_card:重锤 result=victory hp_loss=0.1125
  reasons: normalized HP loss is already noticeable at 0.113 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is still low/moderate | teacher top-1 and next distinct option ar...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn5_20260419_171720.json scene=ca93d9f6e91cf6d1d7d888afe65ca5cb67b52b8f
  teacher_top#1 play_card:打击 target=缩小甲虫#0 score=65.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=缩小甲虫#0 score=65.64 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:痛击 target=缩小甲虫#0 score=65.54 rel_conf=0.45 gap=0.1
- [91.0] teacher_actual_disagreement turn=5 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.0625
  reasons: actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn5_20260419_171605.json scene=84d6fceb20b50fd9d4c13b106a51f15a40a3af11
  teacher_top#1 play_card:打击 target=小啃兽#0 score=88.84 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:防御 target=#None score=88.6 rel_conf=0.4 gap=0.24
  teacher_top#3 play_card:防御 target=#None score=88.6 rel_conf=0.4 gap=0.24
- [90.0] teacher_actual_disagreement turn=5 teacher=play_card:痛击 actual=play_card:黏液 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.025
  reasons: inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is still low/moderate | teacher top-1 and next distinct option a...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn5_20260419_171644.json scene=9037a0d79dcfb921475cd6f597b9cd3723267355
  teacher_top#1 play_card:痛击 target=树叶史莱姆（中）#0 score=101.84 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:防御 target=#None score=101.7 rel_conf=0.4 gap=0.14
  teacher_top#3 play_card:黏液 target=#None score=101.7 rel_conf=0.4 gap=0.14
- [90.0] teacher_actual_disagreement turn=3 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.0625
  reasons: actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #5 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn3_20260419_171555.json scene=337e9559114b9e26ab1d793589503ab2f59eb102
  teacher_top#1 play_card:打击 target=小啃兽#0 score=101.94 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=小啃兽#0 score=101.94 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=小啃兽#0 score=101.94 rel_conf=0.45 gap=0.0
- [89.0] teacher_actual_disagreement turn=6 teacher=play_card:愤怒 actual=play_card:防御 router=play_card:打击 global=play_card:打击 result=victory hp_loss=0.025
  reasons: inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is still low/moderate | teacher top-1 and next distinct option a...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn6_20260419_171648.json scene=28545c0eeccade12f009a4f3fcd1b903a507c459
  teacher_top#1 play_card:愤怒 target=树叶史莱姆（中）#0 score=78.74 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:愤怒 target=树叶史莱姆（中）#0 score=78.74 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=树叶史莱姆（中）#0 score=78.64 rel_conf=0.45 gap=0.1
- [89.0] teacher_actual_disagreement turn=4 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.025
  reasons: actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #6 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn4_20260419_171641.json scene=7221cdeb97fe1608ad63f2bd06fd3a7aa6e0a297
  teacher_top#1 play_card:打击 target=树叶史莱姆（中）#0 score=91.44 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=树叶史莱姆（中）#0 score=91.44 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=树叶史莱姆（小）#1 score=91.43 rel_conf=0.45 gap=0.01
- [89.0] teacher_actual_disagreement turn=2 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.025
  reasons: actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #7 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn2_20260419_171627.json scene=3d20f19c7bae95a3990d09cdeaecd76845c36e4d
  teacher_top#1 play_card:打击 target=树叶史莱姆（中）#0 score=91.54 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=树叶史莱姆（中）#0 score=91.54 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=树叶史莱姆（中）#0 score=91.54 rel_conf=0.45 gap=0.0
- [88.0] teacher_actual_disagreement turn=3 teacher=play_card:打击 actual=play_card:防御 router=play_card:痛击 global=play_card:痛击 result=victory hp_loss=0.1125
  reasons: normalized HP loss is already noticeable at 0.113 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #5 | teacher confidence is still low/moderate | teacher top-1 and next distinct option ar...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn3_20260419_171709.json scene=a40fda9c0ab9ebdb2056e53a3e32e43f6d9a8419
  teacher_top#1 play_card:打击 target=缩小甲虫#0 score=65.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=缩小甲虫#0 score=65.64 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=缩小甲虫#0 score=65.64 rel_conf=0.45 gap=0.0
- [86.0] teacher_actual_disagreement turn=4 teacher=play_card:愤怒 actual=play_card:防御 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.1125
  reasons: normalized HP loss is already noticeable at 0.113 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is still low...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn4_20260419_171715.json scene=9e2372e37fe4446ec2a3208fbd8c3c90ea0c4419
  teacher_top#1 play_card:愤怒 target=缩小甲虫#0 score=81.34 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=缩小甲虫#0 score=81.24 rel_conf=0.45 gap=0.1
  teacher_top#3 play_card:打击 target=缩小甲虫#0 score=81.24 rel_conf=0.45 gap=0.1
- [86.0] teacher_actual_disagreement turn=2 teacher=play_card:愤怒 actual=play_card:防御 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.1125
  reasons: normalized HP loss is already noticeable at 0.113 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is still low...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn2_20260419_171703.json scene=d8fe0cb3876015f381842c99b4fc0805dbdc8378
  teacher_top#1 play_card:愤怒 target=缩小甲虫#0 score=81.34 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=缩小甲虫#0 score=81.24 rel_conf=0.45 gap=0.1
  teacher_top#3 play_card:打击 target=缩小甲虫#0 score=81.24 rel_conf=0.45 gap=0.1
- [84.0] teacher_actual_disagreement turn=6 teacher=play_card:打击 actual=play_card:痛击 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.0625
  reasons: actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn6_20260419_171608.json scene=2d1026852f83874690158536867a79db38ad2189
  teacher_top#1 play_card:打击 target=小啃兽#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=小啃兽#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:痛击 target=小啃兽#0 score=101.94 rel_conf=0.45 gap=0.1
- [79.0] teacher_actual_disagreement turn=5 teacher=play_card:打击 actual=play_card:防御 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.0625
  reasons: inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is still low/moderate | teacher top-1 and next distinct option a...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn5_20260419_171603.json scene=697dcea35023607c35e74a765c3a23e47799af05
  teacher_top#1 play_card:打击 target=小啃兽#0 score=76.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=小啃兽#0 score=76.04 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=75.8 rel_conf=0.4 gap=0.24
- [75.0] teacher_actual_disagreement turn=4 teacher=end_turn:结束回合 actual=play_card:防御 router=play_card:痛击 global=play_card:痛击 result=victory hp_loss=0.0625
  reasons: inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | current router policy disagrees with teacher top-1 | global policy disagrees with t...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn4_20260419_171558.json scene=b1683322e8d28ca52d5e680010273dd533a54007
  teacher_top#1 end_turn:结束回合 target=#None score=78.0 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=小啃兽#0 score=60.44 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:痛击 target=小啃兽#0 score=60.34 rel_conf=0.45 gap=17.66
- [68.0] teacher_actual_disagreement turn=1 teacher=play_card:打击 actual=play_card:防御 router=play_card:打击 global=play_card:打击 result=partial hp_loss=0.0
  reasons: inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is still low/moderate | teacher top-1 and next distinct option a...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn1_20260419_171543.json scene=abcefb1b05028f8f7eed0465b5bae5caaf678baa
  teacher_top#1 play_card:打击 target=小啃兽#0 score=81.14 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=小啃兽#0 score=81.14 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=80.9 rel_conf=0.4 gap=0.24
- [63.0] teacher_uncertain_review turn=6 teacher=play_card:愤怒 actual=play_card:愤怒 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.025
  reasons: inferred transition action confidence is still low | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with teacher top-1 | global policy disagrees with te...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn6_20260419_171649.json scene=b149765fdd1c99045d4e0230ba7718418382532c
  teacher_top#1 play_card:愤怒 target=树叶史莱姆（中）#0 score=91.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=树叶史莱姆（中）#0 score=91.54 rel_conf=0.45 gap=0.1
  teacher_top#3 play_card:防御 target=#None score=91.3 rel_conf=0.4 gap=0.34
- [63.0] teacher_uncertain_review turn=4 teacher=play_card:打击 actual=play_card:打击 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.1125
  reasons: normalized HP loss is already noticeable at 0.113 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with teacher top-1 | global policy disagrees with tea...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn4_20260419_171717.json scene=7e74478207701d384825bfbb142ccbf4dfc4d5ca
  teacher_top#1 play_card:打击 target=缩小甲虫#0 score=94.14 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=缩小甲虫#0 score=94.14 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=93.9 rel_conf=0.4 gap=0.24
- [63.0] teacher_uncertain_review turn=3 teacher=play_card:打击 actual=play_card:打击 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.025
  reasons: inferred transition action confidence is still low | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with teacher top-1 | global policy disagrees with te...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn3_20260419_171632.json scene=ded62cf57efe026a4bcf5a60eafc199aa0c1ee5e
  teacher_top#1 play_card:打击 target=树叶史莱姆（中）#0 score=91.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=树叶史莱姆（中）#0 score=91.64 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=树叶史莱姆（小）#1 score=91.63 rel_conf=0.45 gap=0.01
- [63.0] teacher_uncertain_review turn=2 teacher=play_card:打击 actual=play_card:打击 router=play_card:防御 global=play_card:防御 result=victory hp_loss=0.1125
  reasons: normalized HP loss is already noticeable at 0.113 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with teacher top-1 | global policy disagrees with tea...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn2_20260419_171705.json scene=28a912ecd734e8e5d22c06447cd6ca336def2a12
  teacher_top#1 play_card:打击 target=缩小甲虫#0 score=94.14 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=缩小甲虫#0 score=94.14 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=93.9 rel_conf=0.4 gap=0.24
- [63.0] teacher_uncertain_review turn=1 teacher=play_card:愤怒 actual=play_card:愤怒 router=play_card:痛击 global=play_card:痛击 result=victory hp_loss=0.025
  reasons: inferred transition action confidence is still low | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with teacher top-1 | global policy disagrees with te...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0001_20260419_171526\live_combat_floorx_turn1_20260419_171622.json scene=e41ced8eababb5f54712d4e9a7197463ff1bee95
  teacher_top#1 play_card:愤怒 target=树枝史莱姆（小）#0 score=91.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:愤怒 target=树叶史莱姆（中）#1 score=91.63 rel_conf=0.45 gap=0.01
  teacher_top#3 play_card:愤怒 target=树叶史莱姆（小）#2 score=91.62 rel_conf=0.45 gap=0.02