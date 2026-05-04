# layer0_api.py - STS2 runtime backend switch layer
# 实现 MCP Agent 的引导式工具表面 (Guided Tool Surface)
# 绝对真理基于统一后端的 get_state() / get_available_actions() / submit_action_payload()

import logging
from typing import Optional, Dict, List, Any

import game_backend

logger = logging.getLogger(__name__)

# 全局后端客户端实例
_client: Optional[game_backend.AdapterBackendClient] = None
_client_cache_key: tuple[str, str, str] | None = None

def reset_client() -> None:
    """重置当前缓存的后端客户端。"""
    global _client, _client_cache_key
    _client = None
    _client_cache_key = None

def get_client() -> game_backend.AdapterBackendClient:
    """获取或创建当前激活的后端客户端。"""
    global _client, _client_cache_key
    config = game_backend.resolve_backend_config()
    cache_key = config.cache_key
    if _client is None or _client_cache_key != cache_key:
        _client = game_backend.create_backend_client()
        _client_cache_key = cache_key
    return _client

def get_backend_info() -> Dict[str, Any]:
    """返回当前后端选择信息，供诊断与迁移使用。"""
    return get_client().describe_backend()

def check_api_available() -> bool:
    try:
        health = get_client().get_health()
        status = str(health.get("status", "")).strip().lower()
        return status in {"ready", "ok", "healthy", "running", "available", "connected"}
    except Exception as e:
        logger.warning(f"API 不可用: {e}")
        return False

# ==================== 核心状态读取 ====================

def get_game_state() -> Dict[str, Any]:
    """获取当前游戏状态快照 (对应 GET /state)"""
    return get_client().get_state()

def get_player_state() -> Dict[str, Any]:
    """从游戏中提取主角属性，供 skills.py 战略评估使用"""
    state = get_game_state()
    # STS2 的状态树中直接找 player 节点，或从 run 里面提取
    return state.get("player", state.get("run", {}))

def get_available_actions_details() -> List[Dict[str, Any]]:
    """
    获取带参数详情的可用动作 (对应 GET /actions/available)
    返回示例: [{"name": "play_card", "requires_target": False, "requires_index": True}, ...]
    """
    try:
        # ✅ 修复1：直接使用 sts2_client 封装好的完美方法，替代错误的 _get
        return get_client().get_available_actions()
    except Exception as e:
        logger.error(f"获取操作详情失败: {e}")
        # 退化版
        names = get_game_state().get("available_actions", [])
        return [{"name": n, "requires_target": False, "requires_index": False} for n in names]

def get_available_actions() -> List[str]:
    """供大模型的精简列表：只提取动作名字的纯字符串列表"""
    details = get_available_actions_details()
    return [d.get("name") for d in details if isinstance(d, dict) and "name" in d]

# ==================== 万能动作执行器网关 ====================

def execute_action(action_name: str, args: Dict[str, Any] = None) -> Dict[str, Any]:
    """
    【万能执行器】替代分发函数
    """
    client = get_client()
    payload = {"action": action_name}
    if args:
        # 净化参数：移除LLM可能瞎编乱造的额外参数，只将字典注入payload
        payload.update(args)
    
    backend_label = client.backend_label
    logger.info(f"[{backend_label}] API 调用执行动作: {payload}")
    
    return client.submit_action_payload(payload)

# ==================== 全场景文字渲染器 (AI 的眼睛) ====================

def format_game_state_for_llm() -> str:
    """
    格式化游戏状态为 LLM 可读的文本（Text-Renderer），涵盖所有界面。
    这是消除大模型“瞎子”状态的最核心函数。
    """
    try:
        state = get_game_state()
        screen = state.get("screen", "UNKNOWN")
        report = f"====【当前界面】: {screen} ====\n\n"

        # 1. 附加核心信息 (HP, 金币等)
        run = state.get("run")
        if run:
            report += f"[主角状态] HP:{run.get('current_hp')}/{run.get('max_hp')} | 金币:{run.get('gold')} | 遗物数:{len(run.get('relics', []))}\n\n"

        # 2. 分场景精细渲染
        if screen == "COMBAT":
            combat = state.get("combat", {})
            player = combat.get("player", {})
            report += f"[战斗信息] 回合:{state.get('turn')} | 剩余能量:{player.get('energy')} | 当前格挡:{player.get('block')}\n"
            
            # 手牌
            hand = combat.get("hand", [])
            report += f"\n[手牌] ({len(hand)}张):\n"
            for c in hand:
                status = "🟢可打出" if c.get("playable") else f"🔴不可打出({c.get('unplayable_reason')})"
                target_req = "(需指定目标target_index)" if c.get("requires_target") else ""
                report += f"  - index={c.get('index')}: {c.get('name')} | 耗能:{c.get('energy_cost')} | {status} {target_req}\n"
            
            # 敌人
            enemies = combat.get("enemies", [])
            report += f"\n[敌人阵地]:\n"
            for e in enemies:
                if e.get("is_alive"):
                    intent_str = f"意图: {e.get('intent')}"
                    intents = e.get("intents", [])
                    if intents:
                        intent_str = f"意图: {intents[0].get('intent_type')} ({intents[0].get('label')})"
                    report += f"  - index={e.get('index')}: {e.get('name')} | HP:{e.get('current_hp')}/{e.get('max_hp')} | 格挡:{e.get('block')} | {intent_str}\n"

        elif screen == "MAP":
            map_data = state.get("map", {})
            nodes = map_data.get("available_nodes", [])
            report += "[地图可用节点] (必须从中选择前往):\n"
            for n in nodes:
                report += f"  - option_index={n.get('index')}: [类型:{n.get('node_type')}] (坐标:{n.get('row')},{n.get('col')})\n"
                
        elif screen == "REWARD":
            reward = state.get("reward", {})
            if reward.get("pending_card_choice"):
                report += "[卡牌选择奖励] (选择一张加入牌组):\n"
                for c in reward.get("card_options", []):
                    report += f"  - option_index={c.get('index')}: {c.get('name')}\n"
                for alt in reward.get("alternatives", []):
                    report += f"  - 【替代选项】: '{alt.get('label')}' (调用 skip_reward_cards 跳过)\n"
            else:
                report += "[奖励结算列表]:\n"
                for r in reward.get("rewards", []):
                    status = "🟢可领" if r.get("claimable") else "🔴不可领"
                    report += f"  - option_index={r.get('index')}: [{r.get('reward_type')}] {r.get('description')} {status}\n"

        elif screen == "CARD_SELECTION":
            sel = state.get("selection", {})
            report += f"[卡牌选择界面] 提示: {sel.get('prompt', '请选牌')}\n"
            for c in sel.get("cards", []):
                report += f"  - option_index={c.get('index')}: {c.get('name')} (类型:{c.get('card_type')})\n"

        elif screen == "SHOP":
            shop = state.get("shop", {})
            if not shop.get("is_open"):
                report += "商店库存未打开。请调用 open_shop_inventory 打开商店，或是 proceed 离开。\n"
            else:
                report += "[商店售卖清单]:\n"
                for c in shop.get("cards", []):
                    report += f"  - [卡牌] option_index={c.get('index')}: {c.get('name')} | 价格:{c.get('price')}金 | {'🟢在售' if c.get('available') else '🔴已售出'}\n"
                for r in shop.get("relics", []):
                    report += f"  - [遗物] option_index={r.get('index')}: {r.get('name')} | 价格:{r.get('price')}金 | {'🟢在售' if r.get('available') else '🔴已售出'}\n"
                for p in shop.get("potions", []):
                    report += f"  - [药水] option_index={p.get('index')}: {p.get('name')} | 价格:{p.get('price')}金 | {'🟢在售' if p.get('available') else '🔴已售出'}\n"
                removal = shop.get("card_removal", {})
                if removal:
                    report += f"  - [删牌服务]: 价格:{removal.get('price')}金 | {'🟢可购买' if removal.get('available') else '🔴不可购买(调用 remove_card_at_shop)'}\n"

        elif screen == "REST":
            rest = state.get("rest", {})
            report += "[篝火休息选项]:\n"
            for o in rest.get("options", []):
                status = "🟢可用" if o.get("is_enabled") else "🔴不可用"
                report += f"  - option_index={o.get('index')}: [{o.get('option_id')}] {o.get('title')} - {o.get('description')} {status}\n"

        elif screen == "EVENT":
            evt = state.get("event", {})
            report += f"[事件]: {evt.get('title')}\n描述: {evt.get('description')}\n[选项]:\n"
            for o in evt.get("options", []):
                status = "🔒锁定" if o.get("is_locked") else "🟢可选"
                report += f"  - option_index={o.get('index')}: {o.get('title')} - {o.get('description')} {status}\n"

        elif screen == "CHEST":
            chest = state.get("chest", {})
            if not chest.get("is_opened"):
                report += "发现宝箱！(调用 open_chest 打开)\n"
            else:
                report += "[宝箱内遗物选择]:\n"
                for r in chest.get("relic_options", []):
                    report += f"  - option_index={r.get('index')}: {r.get('name')} (稀有度:{r.get('rarity')})\n"

        else:
            report += f"非常规房间，只返回可用动作允许的操作。\n"

        # 3. 打印当前可用合法的指令供大模型选择
        actions_detail = get_available_actions_details()
        if actions_detail:
            report += f"\n====【当前允许调用的操作】==== (你必须且只能从下面找 action_name 发送给系统):\n"
            for act in actions_detail:
                req_str = []
                if act.get('requires_index'):
                    req_str.append('card_index/option_index')
                if act.get('requires_target'):
                    req_str.append('target_index')
                args_hint = f"(参数需填: {','.join(req_str)})" if req_str else "(无需参数)"
                report += f"  🔸 '{act.get('name')}' {args_hint}\n"

        return report

    except Exception as e:
        logger.error(f"格式化状态异常: {e}")
        return f"获取游戏状态失败: {e}"
