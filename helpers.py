"""Entry summaries, form parsing, and display helpers."""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from constants import (
    ENTRY_TYPE_LABELS,
    SKILL_MODULE_LABELS,
    DIARY_CARD_EMOTIONS,
    BEHAVIORAL_ACTIVATION_EMOTIONS,
    DAILY_PLANNER_HOURS,
    EMOTION_WHEEL,
)


def type_label(entry_type: str) -> str:
    return ENTRY_TYPE_LABELS.get(entry_type, entry_type.replace("_", " ").title())


def entry_local_date(dt: datetime, tz: ZoneInfo) -> datetime.date:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo("UTC"))
    return dt.astimezone(tz).date()


def find_todays_daily_goal(entries, tz: ZoneInfo, today=None):
    """Return the most recent daily_goal entry for the local calendar day, if any."""
    today = today or datetime.now(tz).date()
    for entry in entries:
        if entry.type != "daily_goal":
            continue
        if entry_local_date(entry.created_at, tz) == today:
            return entry
    return None


def find_todays_entry(entries, entry_type: str, tz: ZoneInfo, today=None):
    """Return the most recent entry of a type for the local calendar day, if any."""
    today = today or datetime.now(tz).date()
    for entry in entries:
        if entry.type != entry_type:
            continue
        if entry_local_date(entry.created_at, tz) == today:
            return entry
    return None


def format_planner_hour(hour: int) -> str:
    if hour == 0:
        return "12:00 AM"
    if hour < 12:
        return f"{hour}:00 AM"
    if hour == 12:
        return "12:00 PM"
    return f"{hour - 12}:00 PM"


def parse_agenda_slots(form) -> list[dict]:
    slots = []
    for hour in DAILY_PLANNER_HOURS:
        plan = (form.get(f"agenda_{hour}") or "").strip()
        if plan:
            slots.append({"hour": hour, "plan": plan})
    return slots


def agenda_slots_for_form(payload: dict | None = None) -> list[dict]:
    by_hour = {
        s.get("hour"): (s.get("plan") or "")
        for s in ((payload or {}).get("agenda") or [])
        if isinstance(s, dict) and s.get("hour") is not None
    }
    return [
        {"hour": hour, "label": format_planner_hour(hour), "plan": by_hour.get(hour, "")}
        for hour in DAILY_PLANNER_HOURS
    ]


_COMMITTED_PLACES = frozenset({"owe", "possible", "replace"})


def committed_action_items(raw) -> list[dict]:
    """Committed actions, including an optional Long Track responsibility link."""
    if raw is None:
        return []
    if isinstance(raw, str):
        return [{"text": line.strip()} for line in raw.splitlines() if line.strip()]
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if isinstance(item, str):
            text = item.strip()
            rid = None
            place = ""
            responsibility_text = ""
        elif isinstance(item, dict):
            text = (item.get("text") or "").strip()
            place = (item.get("place") or "").strip()
            if place not in _COMMITTED_PLACES:
                place = ""
            responsibility_text = (item.get("responsibility_text") or "").strip()
            try:
                rid = int(item.get("responsibility_id")) if item.get("responsibility_id") else None
            except (TypeError, ValueError):
                rid = None
        else:
            continue
        if not text:
            continue
        row = {"text": text}
        if rid and place:
            row["responsibility_id"] = rid
            row["place"] = place
            if responsibility_text:
                row["responsibility_text"] = responsibility_text
        out.append(row)
    return out


def normalize_committed_actions(raw) -> list[str]:
    """List of action strings; splits legacy freeform text on newlines."""
    return [item["text"] for item in committed_action_items(raw)]


def parse_committed_actions_json(raw: str | None) -> list[dict]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    return committed_action_items(data)


def entry_log_label(entry) -> str:
    label = type_label(entry.type)
    p = entry.payload or {}
    if entry.type == "mantra_event":
        action = (p.get("action") or "").strip()
        return {
            "add": "Mantra added",
            "invoke": "Mantra · today’s focus",
            "edit": "Mantra edited",
            "delete": "Mantra deleted",
        }.get(action, "Mantra")
    if entry.type == "behavioral_activation" and behavioral_activation_needs_outcome(p):
        return f"{label} · In progress"
    if entry.type == "exposure_plan" and exposure_needs_outcome(p):
        return f"{label} · In progress"
    if entry.type == "opposite_action" and opposite_action_needs_outcome(p):
        return f"{label} · In progress"
    return label


def _truncate(text: str | None, length: int = 80) -> str:
    if not text:
        return ""
    text = str(text).strip()
    if len(text) <= length:
        return text
    return text[: length - 1].rstrip() + "…"


def entry_summary(entry) -> str:
    p = entry.payload or {}
    t = entry.type

    if t == "checkin":
        thoughts = _truncate(p.get("description"), 50)
        emotions = p.get("emotions") or []
        urges = p.get("urges") or []
        parts = []
        if emotions:
            names = ", ".join(e.get("name", "?") for e in emotions[:3])
            if len(emotions) > 3:
                names += f" +{len(emotions) - 3}"
            parts.append(names)
        if thoughts:
            parts.append(thoughts)
        if urges:
            parts.append(f"{len(urges)} urge{'s' if len(urges) != 1 else ''}")
        if parts:
            return " · ".join(parts)
        return "Check-in"

    if t == "daily_goal":
        goal = _truncate(p.get("goal"), 60)
        skills = p.get("skills") or []
        if goal and skills:
            return f"{goal} · {len(skills)} skill{'s' if len(skills) != 1 else ''}"
        return goal or "Daily goal"

    if t == "daily_planner":
        focus = _truncate(p.get("focus") or p.get("intentions"), 50)
        noted = p.get("noted_emotions") or []
        diary_emotions = p.get("diary_emotions") or []
        urges = p.get("diary_urges") or []
        parts = []
        if focus:
            parts.append(focus)
        if noted:
            parts.append(f"{len(noted)} noted")
        if diary_emotions or urges:
            parts.append("diary")
        return " · ".join(parts) if parts else "Today"

    if t == "diary_card":
        emotions = p.get("emotions") or []
        urges = p.get("urges") or []
        parts = []
        if emotions:
            parts.append(f"{len(emotions)} emotion{'s' if len(emotions) != 1 else ''}")
        if urges:
            parts.append(f"{len(urges)} urge{'s' if len(urges) != 1 else ''}")
        return " · ".join(parts) if parts else "Diary card"

    if t == "skill_used":
        module = p.get("module", "")
        skill = p.get("skill", "")
        mod_label = SKILL_MODULE_LABELS.get(module, module)
        return f"{mod_label}: {skill}" if skill else mod_label

    if t == "thought_record":
        return _truncate(p.get("automatic_thought") or p.get("situation")) or "Thought record"

    if t == "mantras":
        items = p.get("items") or []
        n = len(items)
        return f"{n} mantra{'s' if n != 1 else ''}"

    if t == "mantra_event":
        text = _truncate(p.get("text"), 60)
        action = (p.get("action") or "").strip()
        verb = {"add": "Added", "invoke": "Today’s focus", "edit": "Edited", "delete": "Deleted"}.get(action, "Mantra")
        if text:
            return f"{verb}: {text}"
        return verb

    if t == "opposite_action":
        return _truncate(p.get("opposite_action") or p.get("action_urge")) or "Opposite action"

    if t == "abc":
        return _truncate(p.get("activating_event") or p.get("belief")) or "ABC worksheet"

    if t == "behavioral_activation":
        activity = p.get("activity", "")
        if behavioral_activation_is_complete(p):
            return f"{_truncate(activity, 50)} — done"
        if behavioral_activation_has_plan(p):
            return f"In progress: {_truncate(activity, 50)}"
        return f"Planned: {_truncate(activity, 60)}"

    if t == "chain_analysis":
        return _truncate(p.get("problem_behavior") or p.get("prompting_event")) or "Chain analysis"

    if t == "cope_ahead":
        return _truncate(p.get("situation")) or "Cope ahead"

    if t == "exposure_plan":
        sit = _truncate(p.get("situation"), 60)
        if exposure_is_complete(p):
            before = p.get("suds_before")
            after = p.get("suds_after")
            if before is not None and after is not None:
                return f"SUDS {before} → {after}: {sit}"
            return f"{sit} — done"
        if exposure_has_plan(p):
            return f"In progress: {sit}"
        suds = p.get("predicted_peak_suds", p.get("predicted_suds"))
        return f"SUDS {suds}: {sit}" if suds is not None else sit or "Exposure"

    if t == "exposure_checkin":
        before = p.get("suds_before")
        after = p.get("suds_after")
        if before is not None and after is not None:
            return f"SUDS {before} → {after}"
        return _truncate(p.get("notes")) or "Exposure check-in"

    if t == "journal":
        if p.get("title"):
            return _truncate(p.get("title"))
        text = _truncate(p.get("text"))
        if text:
            return text
        clips = len(p.get("audio_clip_ids") or [])
        if clips:
            return "Voice journal" if clips == 1 else f"Voice journal ({clips} recordings)"
        return "Journal"

    return type_label(t)


def parse_skills_json(raw: str | None) -> list[dict]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    skills = []
    for item in data:
        if not isinstance(item, dict):
            continue
        module = (item.get("module") or "").strip()
        skill = (item.get("skill") or "").strip()
        if module and skill:
            skills.append({"module": module, "skill": skill})
    return skills


SCORE_MAX = 5


def score_max(payload: dict | None = None) -> int:
    """Top of the rating scale for an entry: 5 for new entries, 10 for legacy ones."""
    p = payload or {}
    try:
        scale = int(p.get("scale") or 0)
    except (TypeError, ValueError):
        scale = 0
    if scale:
        return scale
    return 10 if p else SCORE_MAX


def parse_scale(form) -> int:
    return 10 if str(form.get("scale") or "").strip() == "10" else SCORE_MAX


def parse_emotions_json(
    raw: str | None,
    intensity_key: str = "intensity",
    include_intensity: bool = True,
    optional_intensity: bool = False,
) -> list[dict]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = (item.get("name") or "").strip()
        if not name:
            continue
        entry: dict[str, Any] = {"name": name}
        if include_intensity:
            try:
                intensity = int(item.get(intensity_key, item.get("intensity", 1)))
            except (TypeError, ValueError):
                intensity = 1
            entry[intensity_key] = intensity
        elif optional_intensity and item.get(intensity_key) not in (None, ""):
            try:
                entry[intensity_key] = max(1, min(SCORE_MAX, int(item.get(intensity_key))))
            except (TypeError, ValueError):
                pass
        out.append(entry)
    return out


def diary_card_emotion_values(
    emotions: list | None = None,
    tracked: list[str] | None = None,
) -> list[tuple[str, int | None]]:
    """Tracked emotion rows for forms: (name, intensity). Intensity is None until rated."""
    tracked_names = [
        (n or "").strip()
        for n in (tracked if tracked is not None else DIARY_CARD_EMOTIONS)
        if (n or "").strip()
    ]
    by_name: dict[str, Any] = {}
    for e in emotions or []:
        if not isinstance(e, dict):
            continue
        name = (e.get("name") or "").strip()
        if not name:
            continue
        by_name[name.lower()] = e.get("intensity")
    out: list[tuple[str, int | None]] = []
    for name in tracked_names:
        raw = by_name.get(name.lower())
        if raw in (None, ""):
            out.append((name, None))
            continue
        try:
            out.append((name, max(1, min(5, int(raw)))))
        except (TypeError, ValueError):
            out.append((name, None))
    return out


def diary_card_extra_emotions(
    emotions: list | None = None,
    tracked: list[str] | None = None,
) -> list[dict]:
    fixed = {
        (n or "").strip().lower()
        for n in (tracked if tracked is not None else DIARY_CARD_EMOTIONS)
        if (n or "").strip()
    }
    out = []
    for item in emotions or []:
        if not isinstance(item, dict):
            continue
        name = (item.get("name") or "").strip()
        if not name or name.lower() in fixed:
            continue
        entry: dict[str, Any] = {"name": name}
        intensity = item.get("intensity")
        if intensity not in (None, ""):
            try:
                entry["intensity"] = max(1, min(5, int(intensity)))
            except (TypeError, ValueError):
                pass
        out.append(entry)
    return out


def diary_emotion_field_name(emotion: str) -> str:
    return "diary_emotion_" + emotion.lower().replace(" ", "_")


def emotion_wheel_excluding(exclude_names: list[str] | None = None) -> dict:
    """Return emotion wheel with the given names removed (case-insensitive)."""
    excluded = {n.lower() for n in (exclude_names or [])}
    filtered = {}
    for family, names in EMOTION_WHEEL.items():
        kept = [n for n in names if n.lower() not in excluded]
        if kept:
            filtered[family] = kept
    return filtered


def daily_planner_focus(payload: dict | None = None) -> str:
    p = payload or {}
    return (p.get("focus") or p.get("intentions") or "").strip()


def keep_legacy_diary_journal(payload: dict, previous: dict | None) -> dict:
    """Today no longer edits a journal; keep text saved before the field was removed."""
    legacy = ((previous or {}).get("diary_journal") or "").strip()
    if legacy:
        payload["diary_journal"] = legacy
    return payload


def daily_planner_has_diary(payload: dict | None = None) -> bool:
    p = payload or {}
    return bool(
        p.get("diary_emotions")
        or p.get("diary_urges")
        or p.get("noted_emotions")
        or (p.get("daily_affirmation") or "").strip()
        or (p.get("diary_journal") or "").strip()
        or (p.get("emotion_context") or "").strip()
    )


def parse_mantras_json(raw) -> list[dict]:
    """Parse mantras library items from form JSON. Server-persisted; no localStorage."""
    if not raw:
        return []
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    out = []
    seen_ids = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        text = (item.get("text") or "").strip()
        if not text:
            continue
        raw_id = (item.get("id") or "").strip()
        item_id = raw_id if raw_id and raw_id not in seen_ids else str(uuid.uuid4())
        seen_ids.add(item_id)
        out.append({"id": item_id, "text": text})
    return out


def mantra_library_items(payload: dict | None = None) -> list[dict]:
    """Normalize library items (drops legacy highlighted flags)."""
    out = []
    seen = set()
    for item in (payload or {}).get("items") or []:
        if not isinstance(item, dict):
            continue
        text = (item.get("text") or "").strip()
        if not text:
            continue
        raw_id = (item.get("id") or "").strip() or str(uuid.uuid4())
        if raw_id in seen:
            continue
        seen.add(raw_id)
        out.append({"id": raw_id, "text": text})
    return out


def todays_invoked_mantras(entries, tz: ZoneInfo, today=None) -> list[dict]:
    """Mantras invoked on the local calendar day (unique by mantra_id, newest first)."""
    today = today or datetime.now(tz).date()
    seen = set()
    out = []
    for entry in entries:
        if entry.type != "mantra_event":
            continue
        p = entry.payload or {}
        if (p.get("action") or "").strip() != "invoke":
            continue
        if entry_local_date(entry.created_at, tz) != today:
            continue
        text = (p.get("text") or "").strip()
        if not text:
            continue
        mid = (p.get("mantra_id") or "").strip() or text.lower()
        if mid in seen:
            continue
        seen.add(mid)
        out.append({"id": mid, "text": text})
    return out


def _tracked_diary_emotions() -> list[str]:
    """Current user's tracked diary emotions, falling back to app defaults."""
    try:
        from auth import get_or_create_preferences
        from flask_login import current_user

        if getattr(current_user, "is_authenticated", False):
            prefs = get_or_create_preferences()
            items = [
                (n or "").strip()
                for n in (prefs.diary_emotions or [])
                if (n or "").strip()
            ]
            if items:
                return items
    except Exception:
        pass
    return list(DIARY_CARD_EMOTIONS)


def parse_embedded_diary_card(form) -> tuple[list[dict], list[dict]]:
    """Parse optional diary-card fields; return empty if the section was unused."""
    tracked = _tracked_diary_emotions()
    emotions = parse_diary_card_emotions(form, tracked=tracked)
    urges = parse_urges_json(form.get("urges_json"))
    fixed = {name.lower() for name in tracked}
    extras = [
        e for e in emotions
        if isinstance(e, dict) and (e.get("name") or "").strip().lower() not in fixed
    ]
    tracked_rated = [
        e for e in emotions
        if isinstance(e, dict) and (e.get("name") or "").strip().lower() in fixed
    ]
    if not urges and not extras and not tracked_rated:
        return [], []
    return emotions, urges


def parse_diary_card_emotions(form, tracked: list[str] | None = None) -> list[dict]:
    tracked_names = [
        (n or "").strip()
        for n in (tracked if tracked is not None else _tracked_diary_emotions())
        if (n or "").strip()
    ]
    out = []
    for name in tracked_names:
        key = diary_emotion_field_name(name)
        if form.get(key) is None:
            continue
        intensity = parse_int(form.get(key))
        if intensity is None:
            out.append({"name": name})
            continue
        out.append({"name": name, "intensity": max(1, min(5, intensity))})
    fixed_lower = {name.lower() for name in tracked_names}
    for item in parse_emotions_json(
        form.get("extra_emotions_json"),
        include_intensity=False,
        optional_intensity=True,
    ):
        name = item.get("name", "").strip()
        if name and name.lower() not in fixed_lower:
            out.append(item)
    return out


def parse_journal_fields(form, existing: dict | None = None) -> dict:
    existing = existing or {}
    out = {
        "title": (existing.get("title") or "").strip(),
        "text": (form.get("text") or "").strip(),
    }
    if existing.get("audio_clip_ids"):
        out["audio_clip_ids"] = list(existing["audio_clip_ids"])
    return out


def parse_id_list(raw: str | None) -> list[int]:
    try:
        data = json.loads(raw or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        try:
            value = int(item)
        except (TypeError, ValueError):
            continue
        if value not in out:
            out.append(value)
    return out


def linked_journal_for(entry) -> Any | None:
    from models import Entry

    if entry.type != "diary_card":
        return None
    q = Entry.query.filter_by(type="journal", linked_entry_id=entry.id)
    if getattr(entry, "user_id", None) is not None:
        q = q.filter_by(user_id=entry.user_id)
    return q.first()


def sync_diary_card_journal(diary_entry, form) -> None:
    from db import db
    from models import Entry

    fields = parse_journal_fields(form)
    existing = linked_journal_for(diary_entry)
    existing_payload = (existing.payload or {}) if existing else {}

    if not fields["text"]:
        if existing and not existing.audio_clips:
            db.session.delete(existing)
        elif existing:
            existing.payload = parse_journal_fields(form, existing_payload)
            existing.updated_at = datetime.utcnow()
        return

    payload = parse_journal_fields(form, existing_payload)
    if existing:
        existing.payload = payload
        existing.updated_at = datetime.utcnow()
        return

    db.session.add(
        Entry(
            type="journal",
            user_id=diary_entry.user_id,
            payload=payload,
            linked_entry_id=diary_entry.id,
        )
    )


def parse_urges_json(raw: str | None) -> list[dict]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        behavior = (item.get("behavior") or "").strip()
        if not behavior:
            continue
        raw_intensity = item.get("intensity")
        if raw_intensity in (None, ""):
            out.append({"behavior": behavior})
            continue
        try:
            intensity = int(raw_intensity)
        except (TypeError, ValueError):
            out.append({"behavior": behavior})
            continue
        out.append({"behavior": behavior, "intensity": max(1, min(5, intensity))})
    return out


def parse_chain_links(form_data) -> list[dict]:
    valid_types = {"thought", "feeling", "body_sensation", "action"}
    links = []
    idx = 0
    while True:
        link_type = (form_data.get(f"chain_type_{idx}") or "").strip()
        text = (form_data.get(f"chain_text_{idx}") or "").strip()
        if not text:
            if idx == 0:
                idx += 1
                continue
            break
        if link_type not in valid_types:
            link_type = "thought"
        links.append({"type": link_type, "text": text})
        idx += 1
    return links


CHAIN_LINK_TYPE_LABELS = {
    "thought": "Thought",
    "feeling": "Feeling",
    "body_sensation": "Body sensation",
    "action": "Action",
}


def chain_link_type_label(link_type: str) -> str:
    return CHAIN_LINK_TYPE_LABELS.get(link_type, link_type.replace("_", " ").title())


def parse_datetime_local(value: str | None) -> datetime | None:
    if not value or not str(value).strip():
        return None
    value = str(value).strip()
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def parse_int(value: str | None, default: int | None = None) -> int | None:
    if value is None or str(value).strip() == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def payload_for_type(entry_type: str, form) -> tuple[dict[str, Any], int | None, str | None]:
    """Parse POST form into payload, optional linked_entry_id, optional secondary_tag."""
    linked_entry_id = None
    secondary_tag = None

    if entry_type == "checkin":
        payload = {
            "emotions": parse_diary_card_emotions(form),
            "urges": parse_urges_json(form.get("urges_json")),
            "description": (form.get("description") or "").strip(),
        }

    elif entry_type == "daily_goal":
        payload = {
            "goal": (form.get("goal") or "").strip(),
            "skills": parse_skills_json(form.get("skills_json")),
        }

    elif entry_type == "daily_planner":
        diary_emotions, diary_urges = parse_embedded_diary_card(form)
        payload = {
            "focus": (form.get("focus") or form.get("intentions") or "").strip(),
            "committed_actions": parse_committed_actions_json(
                form.get("committed_actions_json")
            ),
            "agenda": parse_agenda_slots(form),
            "noted_emotions": parse_emotions_json(
                form.get("noted_emotions_json"),
                include_intensity=False,
                optional_intensity=True,
            ),
            "diary_emotions": diary_emotions,
            "diary_urges": diary_urges,
            "daily_affirmation": (form.get("daily_affirmation") or "").strip(),
            "emotion_context": (form.get("emotion_context") or "").strip(),
        }

    elif entry_type == "diary_card":
        payload = {
            "emotions": parse_diary_card_emotions(form),
            "urges": parse_urges_json(form.get("urges_json")),
        }

    elif entry_type == "skill_used":
        module = (form.get("module") or "").strip()
        payload = {
            "module": module,
            "skill": (form.get("skill") or "").strip(),
            "note": (form.get("note") or "").strip(),
        }
        if module == "IE" and form.get("involved_person"):
            secondary_tag = "People"

    elif entry_type == "thought_record":
        payload = {
            "situation": (form.get("situation") or "").strip(),
            "automatic_thought": (form.get("automatic_thought") or "").strip(),
            "emotions": parse_emotions_json(form.get("emotions_before_json"), "intensity_before"),
            "validity": (form.get("validity") or "").strip(),
            "alternative_thought": (form.get("alternative_thought") or "").strip(),
            "emotions_after": parse_emotions_json(form.get("emotions_after_json"), "intensity_after"),
            "scale": parse_scale(form),
        }

    elif entry_type == "mantras":
        payload = {
            "items": parse_mantras_json(form.get("mantras_json")),
        }

    elif entry_type == "opposite_action":
        payload = parse_opposite_action_plan(form)

    elif entry_type == "abc":
        payload = {
            "activating_event": (form.get("activating_event") or "").strip(),
            "belief": (form.get("belief") or "").strip(),
            "consequence": (form.get("consequence") or "").strip(),
            "alternate_belief": (form.get("alternate_belief") or "").strip(),
            "alternate_consequence": (form.get("alternate_consequence") or "").strip(),
        }

    elif entry_type == "behavioral_activation":
        payload = parse_behavioral_activation_plan(form)

    elif entry_type == "chain_analysis":
        payload = {
            "vulnerability_factors": (form.get("vulnerability_factors") or "").strip(),
            "prompting_event": (form.get("prompting_event") or "").strip(),
            "chain_links": parse_chain_links(form),
            "problem_behavior": (form.get("problem_behavior") or "").strip(),
            "consequences_short_term": (form.get("consequences_short_term") or "").strip(),
            "consequences_long_term": (form.get("consequences_long_term") or "").strip(),
            "prevention_plan": (form.get("prevention_plan") or "").strip(),
        }

    elif entry_type == "cope_ahead":
        payload = {
            "situation": (form.get("situation") or "").strip(),
            "interfering": (form.get("interfering") or "").strip(),
            "coping_plan": (form.get("coping_plan") or "").strip(),
            "rehearsal": (form.get("rehearsal") or "").strip(),
            "new_problems": (form.get("new_problems") or "").strip(),
            "catastrophe": (form.get("catastrophe") or "").strip(),
            "relaxation": (form.get("relaxation") or "").strip(),
        }

    elif entry_type == "exposure_plan":
        payload = parse_exposure_plan(form)

    elif entry_type == "exposure_checkin":
        linked_entry_id = parse_int(form.get("linked_entry_id"))
        payload = {
            "suds_before": parse_int(form.get("suds_before")),
            "suds_peak": parse_int(form.get("suds_peak")),
            "suds_after": parse_int(form.get("suds_after")),
            "avoidance_or_safety_behaviors": (form.get("avoidance_or_safety_behaviors") or "").strip(),
            "notes": (form.get("notes") or "").strip(),
            "scale": parse_scale(form),
        }

    elif entry_type == "journal":
        payload = parse_journal_fields(form)

    else:
        payload = {}

    return payload, linked_entry_id, secondary_tag


def behavioral_activation_emotion_rows(payload: dict | None = None) -> list[dict]:
    stored = (payload or {}).get("emotions") or {}
    rows = []
    for spec in BEHAVIORAL_ACTIVATION_EMOTIONS:
        key = spec["key"]
        levels = stored.get(key) or {}
        rows.append({
            "key": key,
            "label": spec["label"],
            "current": levels.get("current"),
            "predicted": levels.get("predicted"),
            "new": levels.get("new"),
        })
    return rows


def behavioral_activation_has_plan(payload: dict | None = None) -> bool:
    for row in behavioral_activation_emotion_rows(payload):
        if row["current"] is None or row["predicted"] is None:
            return False
    return True


def behavioral_activation_is_complete(payload: dict | None = None) -> bool:
    p = payload or {}
    if p.get("actual_mood") is not None:
        return True
    emotions = p.get("emotions")
    if not emotions:
        return False
    for row in behavioral_activation_emotion_rows(p):
        if row["new"] is None:
            return False
    return True


def behavioral_activation_needs_outcome(payload: dict | None = None) -> bool:
    p = payload or {}
    if p.get("actual_mood") is not None:
        return False
    return behavioral_activation_has_plan(p) and not behavioral_activation_is_complete(p)


def parse_behavioral_activation_plan(form, existing: dict | None = None) -> dict:
    existing = existing or {}
    planned = parse_datetime_local(form.get("planned_datetime"))
    emotions = dict(existing.get("emotions") or {})
    for spec in BEHAVIORAL_ACTIVATION_EMOTIONS:
        key = spec["key"]
        prior = emotions.get(key) or {}
        emotions[key] = {
            "current": parse_int(form.get(f"{key}_current")),
            "predicted": parse_int(form.get(f"{key}_predicted")),
            "new": prior.get("new"),
        }
    return {
        "activity": (form.get("activity") or "").strip(),
        "planned_datetime": planned.isoformat() if planned else None,
        "emotions": emotions,
        "additional_thoughts": (existing.get("additional_thoughts") or "").strip(),
        "scale": parse_scale(form),
    }


def merge_behavioral_outcome(existing: dict, form) -> dict:
    payload = dict(existing)
    emotions = dict(payload.get("emotions") or {})
    for spec in BEHAVIORAL_ACTIVATION_EMOTIONS:
        key = spec["key"]
        levels = dict(emotions.get(key) or {})
        new_level = parse_int(form.get(f"{key}_new"))
        if new_level is not None:
            levels["new"] = new_level
        emotions[key] = levels
    payload["emotions"] = emotions
    thoughts = (form.get("additional_thoughts") or "").strip()
    if thoughts:
        payload["additional_thoughts"] = thoughts
    return payload


def opposite_action_has_plan(payload: dict | None = None) -> bool:
    p = payload or {}
    return bool(p.get("emotions")) and bool(p.get("opposite_action"))


def opposite_action_is_complete(payload: dict | None = None) -> bool:
    return bool((payload or {}).get("emotions_after"))


def opposite_action_needs_outcome(payload: dict | None = None) -> bool:
    return opposite_action_has_plan(payload) and not opposite_action_is_complete(payload)


def opposite_action_emotion_rows(payload: dict | None = None) -> list[dict]:
    p = payload or {}
    after = {
        e.get("name"): e.get("intensity_after")
        for e in (p.get("emotions_after") or [])
        if isinstance(e, dict) and e.get("name")
    }
    rows = []
    for e in p.get("emotions") or []:
        if not isinstance(e, dict) or not e.get("name"):
            continue
        rows.append({
            "name": e.get("name"),
            "before": e.get("intensity_before"),
            "after": after.get(e.get("name")),
        })
    return rows


def parse_opposite_action_plan(form, existing: dict | None = None) -> dict:
    existing = existing or {}
    return {
        "emotions": parse_emotions_json(form.get("emotions_before_json"), "intensity_before"),
        "action_urge": (form.get("action_urge") or "").strip(),
        "fits_facts": (form.get("fits_facts") or "").strip(),
        "opposite_action": (form.get("opposite_action") or "").strip(),
        "emotions_after": existing.get("emotions_after") or [],
        "scale": parse_scale(form),
    }


def merge_opposite_action_outcome(existing: dict, form) -> dict:
    payload = dict(existing)
    after = []
    for i, e in enumerate(payload.get("emotions") or []):
        if not isinstance(e, dict) or not e.get("name"):
            continue
        value = parse_int(form.get(f"after_intensity_{i}"))
        after.append({
            "name": e.get("name"),
            "intensity_after": value if value is not None else e.get("intensity_before"),
        })
    payload["emotions_after"] = after
    return payload


def exposure_predicted_peak(payload: dict | None) -> int | None:
    p = payload or {}
    peak = p.get("predicted_peak_suds")
    if peak is not None:
        return peak
    return p.get("predicted_suds")


def exposure_has_plan(payload: dict | None = None) -> bool:
    p = payload or {}
    if not p.get("situation"):
        return False
    return p.get("suds_before") is not None and exposure_predicted_peak(p) is not None


def exposure_is_complete(payload: dict | None = None) -> bool:
    p = payload or {}
    return p.get("suds_peak") is not None and p.get("suds_after") is not None


def exposure_needs_outcome(payload: dict | None = None) -> bool:
    return exposure_has_plan(payload) and not exposure_is_complete(payload)


def parse_exposure_plan(form, existing: dict | None = None) -> dict:
    existing = existing or {}
    planned = parse_datetime_local(form.get("planned_datetime"))
    return {
        "situation": (form.get("situation") or "").strip(),
        "planned_datetime": planned.isoformat() if planned else None,
        "suds_before": parse_int(form.get("suds_before")),
        "predicted_peak_suds": parse_int(form.get("predicted_peak_suds")),
        "suds_peak": existing.get("suds_peak"),
        "suds_after": existing.get("suds_after"),
        "avoidance_or_safety_behaviors": (existing.get("avoidance_or_safety_behaviors") or "").strip(),
        "notes": (existing.get("notes") or "").strip(),
        "scale": parse_scale(form),
    }


def merge_exposure_outcome(existing: dict, form) -> dict:
    payload = dict(existing)
    payload["suds_peak"] = parse_int(form.get("suds_peak"))
    payload["suds_after"] = parse_int(form.get("suds_after"))
    avoidance = (form.get("avoidance_or_safety_behaviors") or "").strip()
    if avoidance:
        payload["avoidance_or_safety_behaviors"] = avoidance
    notes = (form.get("notes") or "").strip()
    if notes:
        payload["notes"] = notes
    return payload


def entry_can_delete(entry) -> bool:
    """True when the entry may be removed from the UI (Today, legacy goal, or in-progress)."""
    if entry.type in ("daily_planner", "daily_goal"):
        return True
    p = entry.payload or {}
    if entry.type == "behavioral_activation":
        return behavioral_activation_needs_outcome(p)
    if entry.type == "exposure_plan":
        return exposure_needs_outcome(p)
    if entry.type == "opposite_action":
        return opposite_action_needs_outcome(p)
    return False


# Back-compat alias
entry_in_progress_can_delete = entry_can_delete


def format_datetime_local(iso_value: str | None) -> str:
    if not iso_value:
        return ""
    try:
        dt = datetime.fromisoformat(iso_value)
        return dt.strftime("%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        return ""
