from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").replace("\r", "\n").split()).strip()


def _clip_text(text: Any, limit: int = 120) -> str:
    clean = _clean_text(text)
    if limit <= 0 or len(clean) <= limit:
        return clean
    return clean[: max(limit - 3, 0)].rstrip() + "..."


def _serialize(value: Any) -> Any:
    if hasattr(value, "to_payload") and callable(getattr(value, "to_payload")):
        return value.to_payload()
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, tuple):
        return [_serialize(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize(item) for key, item in value.items()}
    return value


@dataclass(slots=True)
class SharedAction:
    name: str
    label: str = ""
    enabled: bool = True

    def to_payload(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SharedChoiceOption:
    id: str
    label: str
    description: str = ""
    enabled: bool = True

    def to_payload(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SharedChoiceGroup:
    title: str
    kind: str = "choice"
    options: list[SharedChoiceOption] = field(default_factory=list)

    def to_payload(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "kind": self.kind,
            "options": [_serialize(item) for item in self.options],
        }


@dataclass(slots=True)
class SharedEntity:
    label: str
    kind: str = "entity"
    summary: str = ""

    def to_payload(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SharedResource:
    label: str
    value: str

    def to_payload(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SharedSceneSnapshot:
    scene_kind: str
    title: str = ""
    summary: str = ""
    focus: str = ""
    available_actions: list[SharedAction] = field(default_factory=list)
    choice_groups: list[SharedChoiceGroup] = field(default_factory=list)
    entities: list[SharedEntity] = field(default_factory=list)
    resources: list[SharedResource] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        return {
            "scene_kind": self.scene_kind,
            "title": self.title,
            "summary": self.summary,
            "focus": self.focus,
            "available_actions": [_serialize(item) for item in self.available_actions],
            "choice_groups": [_serialize(item) for item in self.choice_groups],
            "entities": [_serialize(item) for item in self.entities],
            "resources": [_serialize(item) for item in self.resources],
            "metadata": _serialize(self.metadata),
        }


@dataclass(slots=True)
class SharedLocalDecision:
    source: str = ""
    decision_kind: str = ""
    label: str = ""
    confidence: float | None = None
    reason_summary: str = ""
    action_call: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "decision_kind": self.decision_kind,
            "label": self.label,
            "confidence": self.confidence,
            "reason_summary": self.reason_summary,
            "action_call": self.action_call,
            "metadata": _serialize(self.metadata),
        }


def build_scene_snapshot_payload(
    *,
    scene_kind: str,
    title: str = "",
    summary: str = "",
    focus: str = "",
    available_actions: list[dict[str, Any] | SharedAction] | None = None,
    choice_groups: list[dict[str, Any] | SharedChoiceGroup] | None = None,
    entities: list[dict[str, Any] | SharedEntity] | None = None,
    resources: list[dict[str, Any] | SharedResource] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return SharedSceneSnapshot(
        scene_kind=_clean_text(scene_kind),
        title=_clean_text(title),
        summary=_clean_text(summary),
        focus=_clean_text(focus),
        available_actions=[coerce_shared_action(item) for item in list(available_actions or [])],
        choice_groups=[coerce_shared_choice_group(item) for item in list(choice_groups or [])],
        entities=[coerce_shared_entity(item) for item in list(entities or [])],
        resources=[coerce_shared_resource(item) for item in list(resources or [])],
        metadata=dict(metadata or {}),
    ).to_payload()


def build_local_decision_payload(
    *,
    source: str = "",
    decision_kind: str = "",
    label: str = "",
    confidence: float | None = None,
    reason_summary: str = "",
    action_call: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_confidence = None
    if isinstance(confidence, (int, float)):
        normalized_confidence = round(float(confidence), 2)
    return SharedLocalDecision(
        source=_clean_text(source),
        decision_kind=_clean_text(decision_kind),
        label=_clean_text(label),
        confidence=normalized_confidence,
        reason_summary=_clean_text(reason_summary),
        action_call=_clean_text(action_call),
        metadata=dict(metadata or {}),
    ).to_payload()


def coerce_shared_action(value: dict[str, Any] | SharedAction | str) -> SharedAction:
    if isinstance(value, SharedAction):
        return value
    if isinstance(value, str):
        text = _clean_text(value)
        return SharedAction(name=text, label=text)
    payload = dict(value) if isinstance(value, dict) else {}
    name = _clean_text(payload.get("name") or payload.get("action_name") or payload.get("action"))
    label = _clean_text(payload.get("label") or name)
    return SharedAction(name=name or label, label=label or name, enabled=bool(payload.get("enabled", True)))


def coerce_shared_choice_option(value: dict[str, Any] | SharedChoiceOption) -> SharedChoiceOption:
    if isinstance(value, SharedChoiceOption):
        return value
    payload = dict(value) if isinstance(value, dict) else {}
    option_id = _clean_text(payload.get("id") or payload.get("option_id") or payload.get("label"))
    return SharedChoiceOption(
        id=option_id,
        label=_clean_text(payload.get("label") or option_id),
        description=_clean_text(payload.get("description")),
        enabled=bool(payload.get("enabled", True)),
    )


def coerce_shared_choice_group(value: dict[str, Any] | SharedChoiceGroup) -> SharedChoiceGroup:
    if isinstance(value, SharedChoiceGroup):
        return value
    payload = dict(value) if isinstance(value, dict) else {}
    options = payload.get("options") if isinstance(payload.get("options"), list) else []
    return SharedChoiceGroup(
        title=_clean_text(payload.get("title") or payload.get("prompt") or payload.get("label")),
        kind=_clean_text(payload.get("kind") or "choice") or "choice",
        options=[coerce_shared_choice_option(item) for item in options],
    )


def coerce_shared_entity(value: dict[str, Any] | SharedEntity) -> SharedEntity:
    if isinstance(value, SharedEntity):
        return value
    payload = dict(value) if isinstance(value, dict) else {}
    return SharedEntity(
        label=_clean_text(payload.get("label") or payload.get("name")),
        kind=_clean_text(payload.get("kind") or payload.get("entity_kind") or "entity") or "entity",
        summary=_clean_text(payload.get("summary") or payload.get("description")),
    )


def coerce_shared_resource(value: dict[str, Any] | SharedResource) -> SharedResource:
    if isinstance(value, SharedResource):
        return value
    payload = dict(value) if isinstance(value, dict) else {}
    return SharedResource(
        label=_clean_text(payload.get("label") or payload.get("name")),
        value=_clean_text(payload.get("value")),
    )


def coerce_scene_snapshot(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    available_actions = payload.get("available_actions") if isinstance(payload.get("available_actions"), list) else []
    choice_groups = payload.get("choice_groups") if isinstance(payload.get("choice_groups"), list) else []
    entities = payload.get("entities") if isinstance(payload.get("entities"), list) else []
    resources = payload.get("resources") if isinstance(payload.get("resources"), list) else []
    return build_scene_snapshot_payload(
        scene_kind=str(payload.get("scene_kind") or payload.get("kind") or payload.get("screen") or "").strip(),
        title=str(payload.get("title") or payload.get("scene_title") or "").strip(),
        summary=str(payload.get("summary") or payload.get("scene_summary") or "").strip(),
        focus=str(payload.get("focus") or payload.get("focus_prompt") or "").strip(),
        available_actions=available_actions,
        choice_groups=choice_groups,
        entities=entities,
        resources=resources,
        metadata=payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {},
    )


def _build_action_call(reply_lock: dict[str, Any], payload: dict[str, Any]) -> str:
    action_call = _clean_text(payload.get("action_call"))
    if action_call:
        return action_call
    action_name = _clean_text(reply_lock.get("action_name"))
    if not action_name:
        return ""
    parts = [f'command="{action_name}"']
    for key in ("card_index", "target_index", "option_index"):
        value = reply_lock.get(key, payload.get(key))
        if isinstance(value, int):
            parts.append(f"{key}={value}")
    return f"execute_action({', '.join(parts)})"


def coerce_local_decision(payload: Any, *, source_kind: str = "") -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    reply_lock = payload.get("reply_lock") if isinstance(payload.get("reply_lock"), dict) else payload
    label = _clean_text(reply_lock.get("recommended_label") or payload.get("label"))
    if not label:
        return {}
    confidence = reply_lock.get("confidence", payload.get("confidence"))
    normalized_confidence = None
    if isinstance(confidence, (int, float)):
        normalized_confidence = round(float(confidence), 2)
    return build_local_decision_payload(
        source=str(payload.get("source") or reply_lock.get("source") or source_kind).strip(),
        decision_kind=str(reply_lock.get("decision_kind") or payload.get("decision_kind") or source_kind).strip(),
        label=label,
        confidence=normalized_confidence,
        reason_summary=str(reply_lock.get("reason_summary") or payload.get("reason_summary") or "").strip(),
        action_call=_build_action_call(reply_lock, payload),
        metadata=payload.get("debug_summary") if isinstance(payload.get("debug_summary"), dict) else {},
    )


def build_scene_snapshot_summary(payload: Any) -> str:
    snapshot = coerce_scene_snapshot(payload)
    if not snapshot:
        return ""
    parts = []
    title = _clean_text(snapshot.get("title") or snapshot.get("scene_kind"))
    summary = _clip_text(snapshot.get("summary"), 90)
    focus = _clip_text(snapshot.get("focus"), 70)
    actions = snapshot.get("available_actions") if isinstance(snapshot.get("available_actions"), list) else []
    choice_groups = snapshot.get("choice_groups") if isinstance(snapshot.get("choice_groups"), list) else []
    entities = snapshot.get("entities") if isinstance(snapshot.get("entities"), list) else []
    if title:
        parts.append(title)
    if focus:
        parts.append(f"focus={focus}")
    if summary:
        parts.append(f"summary={summary}")
    parts.append(f"actions={len(actions)}")
    parts.append(f"choices={sum(len(group.get('options', []) or []) for group in choice_groups if isinstance(group, dict))}")
    parts.append(f"entities={len(entities)}")
    return " | ".join(part for part in parts if part)


def build_scene_snapshot_prompt(payload: Any) -> str:
    snapshot = coerce_scene_snapshot(payload)
    if not snapshot:
        return ""
    lines = ["Shared scene snapshot:"]
    kind = _clean_text(snapshot.get("scene_kind"))
    title = _clean_text(snapshot.get("title"))
    summary = _clip_text(snapshot.get("summary"), 220)
    focus = _clip_text(snapshot.get("focus"), 160)
    if kind:
        lines.append(f"- kind: {kind}")
    if title:
        lines.append(f"- title: {title}")
    if focus:
        lines.append(f"- focus: {focus}")
    if summary:
        lines.append(f"- summary: {summary}")

    actions = snapshot.get("available_actions") if isinstance(snapshot.get("available_actions"), list) else []
    if actions:
        action_labels = [
            _clean_text(item.get("label") or item.get("name"))
            for item in actions[:6]
            if isinstance(item, dict)
        ]
        action_labels = [item for item in action_labels if item]
        if action_labels:
            lines.append(f"- actions: {', '.join(action_labels)}")

    choice_groups = snapshot.get("choice_groups") if isinstance(snapshot.get("choice_groups"), list) else []
    for group in choice_groups[:2]:
        if not isinstance(group, dict):
            continue
        title_text = _clean_text(group.get("title") or group.get("kind") or "choices")
        options = group.get("options") if isinstance(group.get("options"), list) else []
        option_labels = [
            _clean_text(item.get("label"))
            for item in options[:5]
            if isinstance(item, dict) and _clean_text(item.get("label"))
        ]
        if title_text and option_labels:
            lines.append(f"- {title_text}: {', '.join(option_labels)}")

    entities = snapshot.get("entities") if isinstance(snapshot.get("entities"), list) else []
    if entities:
        entity_labels = [
            _clean_text(item.get("label"))
            for item in entities[:5]
            if isinstance(item, dict) and _clean_text(item.get("label"))
        ]
        if entity_labels:
            lines.append(f"- visible entities: {', '.join(entity_labels)}")

    resources = snapshot.get("resources") if isinstance(snapshot.get("resources"), list) else []
    if resources:
        resource_bits = []
        for item in resources[:6]:
            if not isinstance(item, dict):
                continue
            label = _clean_text(item.get("label"))
            value = _clean_text(item.get("value"))
            if label and value:
                resource_bits.append(f"{label}={value}")
        if resource_bits:
            lines.append(f"- resources: {', '.join(resource_bits)}")

    return "\n".join(lines)


def build_local_decision_summary(payload: Any, *, source_kind: str = "") -> str:
    decision = coerce_local_decision(payload, source_kind=source_kind)
    if not decision:
        return ""
    parts = []
    decision_kind = _clean_text(decision.get("decision_kind"))
    label = _clean_text(decision.get("label"))
    confidence = decision.get("confidence")
    reason = _clip_text(decision.get("reason_summary"), 100)
    action_call = _clean_text(decision.get("action_call"))
    if decision_kind:
        parts.append(decision_kind)
    if label:
        parts.append(label)
    if isinstance(confidence, (int, float)):
        parts.append(f"confidence={float(confidence):.2f}")
    if reason:
        parts.append(f"reason={reason}")
    if action_call:
        parts.append(f"action={action_call}")
    return " | ".join(parts)


def build_local_decision_prompt(payload: Any, *, source_kind: str = "") -> str:
    decision = coerce_local_decision(payload, source_kind=source_kind)
    if not decision:
        return ""
    lines = ["Shared local guidance:"]
    source = _clean_text(decision.get("source"))
    decision_kind = _clean_text(decision.get("decision_kind"))
    label = _clean_text(decision.get("label"))
    confidence = decision.get("confidence")
    reason = _clip_text(decision.get("reason_summary"), 200)
    action_call = _clean_text(decision.get("action_call"))
    if source:
        lines.append(f"- source: {source}")
    if decision_kind:
        lines.append(f"- kind: {decision_kind}")
    if label:
        lines.append(f"- recommendation: {label}")
    if isinstance(confidence, (int, float)):
        lines.append(f"- confidence: {float(confidence):.2f}")
    if reason:
        lines.append(f"- reason: {reason}")
    if action_call:
        lines.append(f"- action call: {action_call}")
    return "\n".join(lines)


__all__ = [
    "SharedAction",
    "SharedChoiceGroup",
    "SharedChoiceOption",
    "SharedEntity",
    "SharedLocalDecision",
    "SharedResource",
    "SharedSceneSnapshot",
    "build_local_decision_payload",
    "build_local_decision_prompt",
    "build_local_decision_summary",
    "build_scene_snapshot_payload",
    "build_scene_snapshot_prompt",
    "build_scene_snapshot_summary",
    "coerce_local_decision",
    "coerce_scene_snapshot",
]
