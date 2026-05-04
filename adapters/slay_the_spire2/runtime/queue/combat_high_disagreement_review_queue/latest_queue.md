# Combat High-Disagreement Review Queue

- item_count: 201
- transition_rows_seen: 735
- queue_candidates: 641
- routine_filtered_out: 94
- capture_matches: 201

## Written Categories

- defeat_review: 81
- severe_hp_loss_review: 17
- teacher_actual_disagreement: 89
- teacher_uncertain_review: 10
- combat_high_disagreement_review: 4

## Router Routes

- global_default: 723
- lagavulin_setup_window: 12

## Merged Existing Labels

- merged_manual_label_items: 173

## Preserved Existing Labels

- preserved_manual_label_items: 41

## Top Items

- [254.0] defeat_review turn=7 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.6375
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.637 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0003_20260416_011410\live_combat_floorx_turn7_20260416_011533.json scene=84cd7bb5a9734144854e0bef76937e9d644c835a
  teacher_top#1 play_card:打击 target=噬尸蛞蝓#0 score=81.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:防御 target=#None score=80.8 rel_conf=0.4 gap=0.24
  teacher_top#3 end_turn:结束回合 target=#None score=76.8 rel_conf=0.9 gap=4.24
- [253.0] defeat_review turn=8 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.6375
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.637 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0003_20260416_011410\live_combat_floorx_turn8_20260416_011538.json scene=dfe663145f82ac3e691eef083e17925e7aaafd3f
  teacher_top#1 play_card:打击 target=噬尸蛞蝓#0 score=101.84 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.24
  teacher_top#3 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.24
- [253.0] defeat_review turn=10 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.6375
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.637 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #4 | teacher confidence is...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0003_20260416_011410\live_combat_floorx_turn10_20260416_011547.json scene=7da0841529224d92c3bbe743fd622bdd3b2596ef
  teacher_top#1 play_card:打击 target=噬尸蛞蝓#0 score=81.04 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=噬尸蛞蝓#0 score=81.04 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=80.8 rel_conf=0.4 gap=0.24
- [252.0] defeat_review turn=7 teacher=play_card:打击 actual=play_card:防御 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.6375
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.637 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0003_20260416_011410\live_combat_floorx_turn7_20260416_011532.json scene=ac2055074d8db08e59cc71e86d2a73c820cf722f
  teacher_top#1 play_card:打击 target=噬尸蛞蝓#0 score=65.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:痛击 target=噬尸蛞蝓#0 score=65.54 rel_conf=0.45 gap=0.1
  teacher_top#3 play_card:防御 target=#None score=65.4 rel_conf=0.4 gap=0.24
- [251.0] defeat_review turn=5 teacher=play_card:打击 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #6 | teacher confidence is...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn5_20260416_011828.json scene=39ff50ba26d64d9211156e69b820e022f6200ab5
  teacher_top#1 play_card:打击 target=扭动虫#0 score=101.94 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=扭动虫#1 score=101.93 rel_conf=0.45 gap=0.01
  teacher_top#3 play_card:打击 target=扭动虫#2 score=101.92 rel_conf=0.45 gap=0.02
- [246.0] defeat_review turn=4 teacher=play_card:打击 actual=play_card:防御 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.6375
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.637 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action is outside t...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0003_20260416_011410\live_combat_floorx_turn4_20260416_011518.json scene=97f52ef51d642abd8fd6f633ec45b8eebff655d1
  teacher_top#1 play_card:打击 target=噬尸蛞蝓#0 score=86.44 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=噬尸蛞蝓#0 score=86.44 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:打击 target=噬尸蛞蝓#1 score=86.43 rel_conf=0.45 gap=0.01
- [243.0] defeat_review turn=3 teacher=end_turn:结束回合 actual=play_card:坚毅 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.45
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.450 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action is outside t...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_coach\live_combat_floorx_turn3_20260416_014312.json scene=24db6c395ccae241510cf225a1e854ad747e6479
  teacher_top#1 end_turn:结束回合 target=#None score=49.4 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=缩小甲虫#0 score=31.84 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:打击 target=缩小甲虫#0 score=31.84 rel_conf=0.45 gap=17.56
- [241.0] defeat_review turn=4 teacher=end_turn:结束回合 actual=play_card:铁斩波 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.7
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.700 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0002_20260416_011110\live_combat_floorx_turn4_20260416_011314.json scene=3fec517696ec848843768738b24d1fdc7c5f22e5
  teacher_top#1 end_turn:结束回合 target=#None score=65.0 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:铁斩波 target=多尼斯异鸟#0 score=47.44 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:打击 target=多尼斯异鸟#0 score=47.44 rel_conf=0.45 gap=17.56
- [240.0] defeat_review turn=2 teacher=play_card:倾泻 actual=end_turn:结束回合 router=play_card:倾泻 global=play_card:倾泻 result=defeat hp_loss=0.45
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.450 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_coach\live_combat_floorx_turn2_20260416_014304.json scene=0ad8e76bb1e77115767e69a35751cd3191bfeb8e
  teacher_top#1 play_card:倾泻 target=#None score=101.7 rel_conf=0.4 gap=0.0
  teacher_top#2 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.1
  teacher_top#3 end_turn:结束回合 target=#None score=97.6 rel_conf=0.9 gap=4.1
- [239.0] defeat_review turn=3 teacher=play_card:打击 actual=play_card:防御 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.6375
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.637 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0003_20260416_011410\live_combat_floorx_turn3_20260416_011514.json scene=712c1d37547d1c4f4b4cb6af4595a515e56ddc42
  teacher_top#1 play_card:打击 target=噬尸蛞蝓#0 score=78.64 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=噬尸蛞蝓#1 score=78.63 rel_conf=0.45 gap=0.01
  teacher_top#3 play_card:痛击 target=噬尸蛞蝓#0 score=78.54 rel_conf=0.45 gap=0.1
- [239.0] defeat_review turn=1 teacher=play_card:防御 actual=end_turn:结束回合 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.7875
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.787 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0004_20260416_011625\live_combat_floorx_turn1_20260416_011807.json scene=6b54d46bd80693edcbac7795e210a0ead61044d4
  teacher_top#1 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
  teacher_top#2 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=101.6 rel_conf=0.4 gap=0.0
- [238.0] defeat_review turn=4 teacher=end_turn:结束回合 actual=play_card:岿然不动 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn4_20260416_012209.json scene=c5e5852ba41415edca532ad4150b7a4dbc52cf41
  teacher_top#1 end_turn:结束回合 target=#None score=67.6 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:痛击 target=化石追踪者#0 score=49.84 rel_conf=0.45 gap=17.76
  teacher_top#3 play_card:岿然不动 target=#None score=49.6 rel_conf=0.4 gap=18.0
- [237.0] defeat_review turn=9 teacher=end_turn:结束回合 actual=play_card:防御 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.6375
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.637 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0003_20260416_011410\live_combat_floorx_turn9_20260416_011541.json scene=ebdd625e22a3630ed25976b7f987068a741d9875
  teacher_top#1 end_turn:结束回合 target=#None score=78.0 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=噬尸蛞蝓#0 score=60.44 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:痛击 target=噬尸蛞蝓#0 score=60.34 rel_conf=0.45 gap=17.66
- [237.0] defeat_review turn=4 teacher=end_turn:结束回合 actual=play_card:防御 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn4_20260416_012207.json scene=de389bdfee32a0ed247895e4c4cd9092cc1988e1
  teacher_top#1 end_turn:结束回合 target=#None score=59.8 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=化石追踪者#0 score=42.34 rel_conf=0.45 gap=17.46
  teacher_top#3 play_card:痛击 target=化石追踪者#0 score=42.24 rel_conf=0.45 gap=17.56
- [236.0] defeat_review turn=6 teacher=end_turn:结束回合 actual=play_card:防御 router=play_card:打击 global=play_card:打击 result=defeat hp_loss=0.7
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.700 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0002_20260416_011110\live_combat_floorx_turn6_20260416_011322.json scene=ede3e09c733d38fd9d584679547e893277a1672c
  teacher_top#1 end_turn:结束回合 target=#None score=49.4 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=多尼斯异鸟#0 score=31.84 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:头槌 target=多尼斯异鸟#0 score=31.84 rel_conf=0.45 gap=17.56
- [236.0] defeat_review turn=5 teacher=end_turn:结束回合 actual=play_card:防御 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.7
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.700 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0002_20260416_011110\live_combat_floorx_turn5_20260416_011318.json scene=71a637f16e0c0fe19a783525f0b348d75ead7efc
  teacher_top#1 end_turn:结束回合 target=#None score=62.4 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=多尼斯异鸟#0 score=44.84 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:头槌 target=多尼斯异鸟#0 score=44.84 rel_conf=0.45 gap=17.56
- [236.0] defeat_review turn=3 teacher=end_turn:结束回合 actual=play_card:防御 router=play_card:打击 global=play_card:打击 result=defeat hp_loss=0.7
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.700 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0002_20260416_011110\live_combat_floorx_turn3_20260416_011309.json scene=9a1751734e37efad167c02904c987f62003bbff7
  teacher_top#1 end_turn:结束回合 target=#None score=67.6 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=多尼斯异鸟#0 score=50.04 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:打击 target=多尼斯异鸟#0 score=50.04 rel_conf=0.45 gap=17.56
- [236.0] defeat_review turn=3 teacher=end_turn:结束回合 actual=play_card:防御 router=play_card:余烬 global=play_card:余烬 result=defeat hp_loss=0.528571
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.529 reached the severe threshold 0.45 | inferred transition action confidence is still low | actual action diverged from teacher top-1 | actual action only appears...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0005_20260416_011946\live_combat_floorx_turn3_20260416_012202.json scene=8db13c82b755528eed02cf66a5fdea4b30d674f6
  teacher_top#1 end_turn:结束回合 target=#None score=75.4 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=化石追踪者#0 score=57.94 rel_conf=0.45 gap=17.46
  teacher_top#3 play_card:余烬 target=化石追踪者#0 score=57.84 rel_conf=0.45 gap=17.56
- [235.0] defeat_review turn=3 teacher=end_turn:结束回合 actual=play_card:战鼓 router=play_card:痛击 global=play_card:痛击 result=defeat hp_loss=0.45
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.450 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action is outside teacher top-3 | current router policy disagrees with t...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_coach\live_combat_floorx_turn3_20260416_014307.json scene=a6975769c09caf9240c8288bdcb62d191db8a06f
  teacher_top#1 end_turn:结束回合 target=#None score=49.4 rel_conf=0.9 gap=0.0
  teacher_top#2 play_card:打击 target=缩小甲虫#0 score=31.84 rel_conf=0.45 gap=17.56
  teacher_top#3 play_card:打击 target=缩小甲虫#0 score=31.84 rel_conf=0.45 gap=17.56
- [233.0] defeat_review turn=6 teacher=play_card:打击 actual=play_card:防御 router=play_card:防御 global=play_card:防御 result=defeat hp_loss=0.6375
  reasons: complete encounter defeat should be reviewed first | normalized HP loss 0.637 reached the severe threshold 0.45 | actual action diverged from teacher top-1 | actual action only appears as teacher ranked choice #3 | teacher confidence is...
  capture: C:\Users\Fog\Desktop\ow\adapters\slay_the_spire2\fixtures\captured\live_training_runs\run_0003_20260416_011410\live_combat_floorx_turn6_20260416_011527.json scene=f6aa47867622e31aba74e4917ceb9a0071b9ab1a
  teacher_top#1 play_card:打击 target=噬尸蛞蝓#0 score=68.14 rel_conf=0.45 gap=0.0
  teacher_top#2 play_card:打击 target=噬尸蛞蝓#0 score=68.14 rel_conf=0.45 gap=0.0
  teacher_top#3 play_card:防御 target=#None score=67.9 rel_conf=0.4 gap=0.24