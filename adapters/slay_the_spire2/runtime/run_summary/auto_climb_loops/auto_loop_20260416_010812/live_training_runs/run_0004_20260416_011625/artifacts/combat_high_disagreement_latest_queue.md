# Combat High-Disagreement Review Queue

- item_count: 34
- transition_rows_seen: 37
- queue_candidates: 34
- routine_filtered_out: 3
- capture_matches: 34

## Written Categories

- defeat_review: 12
- teacher_actual_disagreement: 15
- teacher_uncertain_review: 7

## Router Routes

- global_default: 37

## Top Items

- [251.0] defeat_review turn=5 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #6 | teacher confidence is...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn5_20260416_011828.json scene=39ff50ba26d64d9211156e69b820e022f6200ab5
  teacher_top#1 play_card:打击 target=扭动虫#0 score=101.94 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=扭动虫#1 score=101.93 rel_conf=0.45 gap=0.01
  teacher_top#3 play_card:打击 target=扭动虫#2 score=101.92 rel_conf=0.45 gap=0.02
- [239.0] defeat_review turn=1 teacher=play_card:防御 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn1_20260416_011807.json scene=6b54d46bd80693edcbac7795e210a0ead61044d4
  teacher_top#1 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
  teacher_top#2 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
- [231.0] defeat_review turn=3 teacher=play_card:防御 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn3_20260416_011818.json scene=c9a89112440770fd652eede168b3e5505a8e6bd1
  teacher_top#1 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
  teacher_top#2 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
- [227.0] defeat_review turn=6 teacher=play_card:打击 actual=play_card:防御 router=play_card:打击 global=play_card:打击 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action is outside teacher top-3 | teacher confidence is still low/modera...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn6_20260416_011834.json scene=758a54e6414110f4d07c33f0fc39f998c635969c
  teacher_top#1 play_card:打击 target=扭动虫#0 score=65.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=扭动虫#0 score=65.64 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=扭动虫#1 score=65.63 rel_conf=0.45 gap=0.01
- [225.0] defeat_review turn=7 teacher=play_card:打击 actual=play_card:打击 router=play_card:打击 global=play_card:打击 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | inferred transition action confidence is still low | teacher confidence is still low/moderate | teacher top-1 and next dist...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn7_20260416_011841.json scene=5618191bcdfdd33d2343e8bbdee8834db0bdd982
  teacher_top#1 play_card:打击 target=扭动虫#0 score=78.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=扭动虫#0 score=78.64 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=扭动虫#1 score=78.63 rel_conf=0.45 gap=0.01
- [222.0] defeat_review turn=4 teacher=end_turn:结束回合 actual=play_card:打击 router=play_card:打击 global=play_card:打击 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #2 | current router policy...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn4_20260416_011820.json scene=9fb536caab6f78e622666b5fa45645f5890743ec
  teacher_top#1 end_turn:结束回合 target=#None score=67.6 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=异蛙寄生虫#0 score=50.04 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:打击 target=异蛙寄生虫#0 score=50.04 rel_conf=0.45 gap=17.56
- [222.0] defeat_review turn=2 teacher=end_turn:结束回合 actual=play_card:打击 router=play_card:打击 global=play_card:打击 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #2 | current router policy...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn2_20260416_011810.json scene=c0e0cce8c2a07bcba6a528ea074b4603f75a87d1
  teacher_top#1 end_turn:结束回合 target=#None score=67.6 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=异蛙寄生虫#0 score=50.04 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:打击 target=异蛙寄生虫#0 score=50.04 rel_conf=0.45 gap=17.56
- [217.0] defeat_review turn=5 teacher=play_card:打击 actual=play_card:打击 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy d...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn5_20260416_011825.json scene=34fe3296dbb2aa50acaee43812238e27dee5834e
  teacher_top#1 play_card:打击 target=异蛙寄生虫#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=异蛙寄生虫#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=101.8 rel_conf=0.4 gap=0.24
- [217.0] defeat_review turn=3 teacher=play_card:双重打击 actual=play_card:双重打击 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy d...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn3_20260416_011815.json scene=da33a3f316efb8010d7a408078c8bcd5031ad099
  teacher_top#1 play_card:双重打击 target=异蛙寄生虫#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=异蛙寄生虫#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:痛击 target=异蛙寄生虫#0 score=101.94 rel_conf=0.45 gap=0.1
- [211.0] defeat_review turn=4 teacher=end_turn:结束回合 actual=end_turn:结束回合 router=play_card:打击 global=play_card:打击 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | current router policy disagrees with teacher top-1 | global policy disagrees with teacher top-1 | actual action diverged fr...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn4_20260416_011822.json scene=4e39e41816a2f1d977634eed2489e7dade642491
  teacher_top#1 end_turn:结束回合 target=#None score=79.6 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=异蛙寄生虫#0 score=49.84 rel_conf=0.45 gap=29.76
  teacher_top#3 play_card:坚毅 target=#None score=49.6 rel_conf=0.4 gap=30.0
- [211.0] defeat_review turn=2 teacher=end_turn:结束回合 actual=end_turn:结束回合 router=play_card:打击 global=play_card:打击 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | current router policy disagrees with teacher top-1 | global policy disagrees with teacher top-1 | actual action diverged fr...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn2_20260416_011812.json scene=46c87118a6e85584fe9521bcf1bddd9b797abe16
  teacher_top#1 end_turn:结束回合 target=#None score=79.6 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=异蛙寄生虫#0 score=49.84 rel_conf=0.45 gap=29.76
  teacher_top#3 play_card:打击 target=异蛙寄生虫#0 score=49.84 rel_conf=0.45 gap=29.76
- [162.0] defeat_review turn=6 teacher=end_turn:结束回合 actual=end_turn:结束回合 router=end_turn:结束回合 global=end_turn:结束回合 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn6_20260416_011837.json scene=791214d76e67b57c24b83278bf70b3597fdbabe6
  teacher_top#1 end_turn:结束回合 target=#None score=74.2 rel_conf=0.9 gap=0.0
- [105.0] teacher_actual_disagreement turn=3 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:痛击 global=play_card:痛击 result=partial hp_loss=0.1125
  reasons: normalized HP loss is already noticeable at 0.113 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #7 | teacher confidence is still low...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn3_20260416_011654.json scene=9e05a6e96990b1bf05ade7129bc79334c5b25f50
  teacher_top#1 play_card:打击 target=树叶史莱姆（小）#0 score=78.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=树叶史莱姆（小）#0 score=78.64 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=树叶史莱姆（小）#0 score=78.64 rel_conf=0.45 gap=0.0
- [99.0] teacher_actual_disagreement turn=4 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.1375
  reasons: normalized HP loss is already noticeable at 0.138 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is still low/moderate | teacher top-1 and next distinct option ar...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn4_20260416_011725.json scene=6943b555932eaaab519895c8c9961be08dd8e5f4
  teacher_top#1 play_card:打击 target=毛绒伏地虫#0 score=88.84 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=毛绒伏地虫#0 score=88.84 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=88.6 rel_conf=0.4 gap=0.24
- [99.0] teacher_actual_disagreement turn=1 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.1375
  reasons: normalized HP loss is already noticeable at 0.138 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is still low/moderate | teacher top-1 and next distinct option ar...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn1_20260416_011710.json scene=7d7496c4f7d02c21a55402a48e21cc941cb30b7c
  teacher_top#1 play_card:打击 target=毛绒伏地虫#0 score=99.24 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:防御 target=#None score=99.0 rel_conf=0.4 gap=0.24
  teacher_top#3 play_card:防御 target=#None score=99.0 rel_conf=0.4 gap=0.24
- [98.0] teacher_actual_disagreement turn=2 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.1375
  reasons: normalized HP loss is already noticeable at 0.138 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #5 | teacher confidence is still low/moderate | teacher top-1 and next distinct option ar...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn2_20260416_011717.json scene=741449071379ec1d868a90eb22b9ed06f4d337e6
  teacher_top#1 play_card:打击 target=毛绒伏地虫#0 score=101.84 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=毛绒伏地虫#0 score=101.84 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.24
- [89.0] teacher_actual_disagreement turn=3 teacher=play_card:打击 actual=play_card:防御 router=play_card:痛击 global=play_card:痛击 result=partial hp_loss=0.1375
  reasons: normalized HP loss is already noticeable at 0.138 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is still low/moderate | teacher top-1 and next distinct option ar...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn3_20260416_011719.json scene=c187dcd2af5cc4788956a4377c72f9692cf5ecbb
  teacher_top#1 play_card:打击 target=毛绒伏地虫#0 score=81.14 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=毛绒伏地虫#0 score=81.14 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:痛击 target=毛绒伏地虫#0 score=81.04 rel_conf=0.45 gap=0.1
- [89.0] teacher_actual_disagreement turn=2 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.0
  reasons: actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #6 | teacher confidence is still low/moderate | teacher top-1 and next distinct option are still close | current router policy disagrees with...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn2_20260416_011746.json scene=4502009a319cde2edc2f788248ddf0e00ae0ff48
  teacher_top#1 play_card:打击 target=小啃兽#0 score=94.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=小啃兽#0 score=94.04 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=93.8 rel_conf=0.4 gap=0.24
- [86.0] teacher_actual_disagreement turn=5 teacher=play_card:双重打击 actual=play_card:防御 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.1375
  reasons: normalized HP loss is already noticeable at 0.138 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is still low...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn5_20260416_011728.json scene=37a9d0f5ba19a39a0705876abe7dcf3a5fcdd01e
  teacher_top#1 play_card:双重打击 target=毛绒伏地虫#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=毛绒伏地虫#0 score=102.04 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=毛绒伏地虫#0 score=102.04 rel_conf=0.45 gap=0.0
- [86.0] teacher_actual_disagreement turn=1 teacher=play_card:防御 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=partial hp_loss=0.1125
  reasons: normalized HP loss is already noticeable at 0.113 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is still low...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn1_20260416_011644.json scene=b0d4cf6e33a9024aa37ab5516770b5806bc5c819
  teacher_top#1 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
  teacher_top#2 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
  teacher_top#3 end_turn:结束回合 target=#None score=97.6 rel_conf=0.9 gap=4.0