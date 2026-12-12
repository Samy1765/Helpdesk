"""
Precision AI - Classification Engine
LEVEL 0/1 of the routing pipeline: deterministic keyword + intent-pattern classification.
Only when rule confidence is low is a (small) LLM consulted, and its JSON output is
validated against the set of active categories before it is used.

Categories are loaded from the database (ticket_categories.keywords), so new categories
can be added without code changes; the built-in intent patterns are an enhancement on top.
"""

import re
from dataclasses import dataclass, field
from typing import Optional

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.llm import router as llm
from app.llm.untrusted import UNTRUSTED_RULES, untrusted
from app.models.catalog import ClassificationIntent
from app.models.ticket import TicketCategory

logger = get_logger(__name__)

LLM_CLASSIFY_BELOW = 0.60


@dataclass
class CategorySpec:
    id: int
    name: str
    keywords: list[str]


@dataclass
class Classification:
    category: Optional[str]
    category_id: Optional[int]
    sub_category: Optional[str]
    intent: Optional[str]
    entities: dict
    confidence: float
    method: str
    matched_keywords: list[str] = field(default_factory=list)
    title: Optional[str] = None
    llm_used: bool = False

    def as_dict(self) -> dict:
        return {
            "category": self.category, "sub_category": self.sub_category, "intent": self.intent,
            "entities": self.entities, "confidence": round(self.confidence, 3), "method": self.method,
            "matched_keywords": self.matched_keywords,
        }


class LLMClassification(BaseModel):
    """Strict schema for LLM classification output. Anything else is rejected."""
    category: str
    sub_category: Optional[str] = Field(default=None, max_length=100)
    intent: Optional[str] = Field(default=None, max_length=80)
    entities: dict[str, str] = Field(default_factory=dict)
    confidence: float = Field(ge=0.0, le=1.0)
    title: Optional[str] = Field(default=None, max_length=120)

    @field_validator("intent")
    @classmethod
    def snake_intent(cls, v):
        if v is None:
            return v
        v = re.sub(r"[^a-z0-9_]+", "_", v.strip().lower()).strip("_")
        return v or None

    @field_validator("entities", mode="before")
    @classmethod
    def stringify(cls, v):
        if not isinstance(v, dict):
            return {}
        return {str(k)[:40]: str(val)[:200] for k, val in list(v.items())[:12] if val not in (None, "")}


async def load_categories(db: AsyncSession) -> list[CategorySpec]:
    rows = (await db.execute(select(TicketCategory).where(TicketCategory.is_active.is_(True)))).unique().scalars()
    return [CategorySpec(c.id, c.name, list(c.keywords or []) or [c.name.lower()]) for c in rows]


async def load_intents(db: AsyncSession) -> list[ClassificationIntent]:
    return list((await db.execute(
        select(ClassificationIntent).where(ClassificationIntent.is_active.is_(True))
        .order_by(ClassificationIntent.priority_order, ClassificationIntent.id)
    )).unique().scalars().all())


async def load_intent_labels(db: AsyncSession) -> dict[str, str]:
    rows = (await db.execute(select(ClassificationIntent.name, ClassificationIntent.label))).all()
    return {name: label for name, label in rows}


def _kw_hit(keyword: str, text: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(keyword.lower())}(?![a-z0-9])", text) is not None


def classify_by_rules(text: str, categories: list[CategorySpec]) -> tuple[Optional[CategorySpec], float, list[str]]:
    text_l = text.lower()
    scored: list[tuple[float, CategorySpec, list[str]]] = []
    for cat in categories:
        hits = [kw for kw in cat.keywords if _kw_hit(kw, text_l)]
        if not hits:
            continue
        score = sum(2.0 if " " in kw else 1.0 for kw in hits)
        if _kw_hit(cat.name, text_l):
            score += 1.5  # the category name itself is a strong signal ("VPN", "printer")
        scored.append((score, cat, hits))
    if not scored:
        return None, 0.0, []
    scored.sort(key=lambda s: s[0], reverse=True)
    top_score, top_cat, hits = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    confidence = 0.5 + 0.12 * top_score - 0.1 * second
    return top_cat, max(0.3, min(0.97, confidence)), hits


def detect_intent(text: str, category: Optional[str], intents: list[ClassificationIntent]) -> Optional[str]:
    """First matching intent pattern from the database, restricted to the chosen category when known."""
    text_l = text.lower()
    for row in intents:
        cat_name = row.category.name if row.category else None
        if category and cat_name != category:
            continue
        if any(re.search(p, text_l) for p in (row.patterns or [])):
            return row.name
    return None


def intent_category(intent: Optional[str], intents: list[ClassificationIntent]) -> Optional[str]:
    for row in intents:
        if row.name == intent:
            return row.category.name if row.category else None
    return None


def extract_entities(text: str) -> dict:
    """Deterministic entity extraction (no personal data is extracted)."""
    t = text.lower()
    ent: dict[str, str] = {}
    for os_name, pat in (("Windows 11", r"windows 11|win ?11"), ("Windows 10", r"windows 10|win ?10"),
                         ("Windows", r"windows"), ("macOS", r"mac ?os|macbook|\bmac\b"),
                         ("Linux", r"linux|ubuntu|fedora|debian"), ("iOS", r"iphone|ipad|\bios\b"),
                         ("Android", r"android")):
        if re.search(pat, t):
            ent["os"] = os_name
            break
    for dev, pat in (("Laptop", r"laptop|notebook|macbook"), ("Desktop", r"desktop|workstation|\bpc\b"),
                     ("Mobile phone", r"phone|mobile"), ("Printer", r"printer"), ("Monitor", r"monitor")):
        if re.search(pat, t):
            ent["device"] = dev
            break
    apps = ["outlook", "teams", "excel", "word", "powerpoint", "chrome", "edge", "firefox", "zoom", "slack",
            "figma", "adobe acrobat", "photoshop", "visual studio", "vs code", "sap", "salesforce",
            "cisco anyconnect", "anyconnect", "globalprotect", "okta", "jira", "sharepoint", "onedrive"]
    for app in apps:
        if re.search(rf"\b{re.escape(app)}\b", t):
            ent["application"] = app.title() if app not in ("sap", "vs code") else app.upper()
            break
    m = re.search(r"\b(?:error|code)[\s:#]*([a-z]{0,6}[_-]?\d{2,6}[a-z0-9_-]*|0x[0-9a-f]{4,8}|[a-z]+_[a-z_]+\d*)\b", t)
    if m:
        ent["error_code"] = m.group(1).upper()
    m = re.search(r"\b((?:\d{1,3}\.){3}\d{1,3})\b", t)
    if m:
        ent["ip_address"] = m.group(1)
    m = re.search(r"\b(\d{1,4})\s+(?:users|people|employees|colleagues|staff)\b", t)
    if m:
        ent["affected_users"] = m.group(1)
    m = re.search(r"\b(?:floor|level)\s*(\d{1,2})\b|\b(\d{1,2})(?:st|nd|rd|th) floor\b", t)
    if m:
        ent["floor"] = m.group(1) or m.group(2)
    if re.search(r"\b(mfa|2fa|two.factor|authenticator)\b", t):
        ent["mfa_involved"] = "yes"
    if re.search(r"(home|remote|hotel|airport|travel)", t):
        ent["location_type"] = "remote"
    elif re.search(r"\b(office|on.?site|floor)\b", t):
        ent["location_type"] = "office"
    return ent


def make_title(text: str, intent: Optional[str], category: Optional[str], entities: dict,
               labels: Optional[dict[str, str]] = None) -> str:
    if intent and labels and intent in labels:
        title = labels[intent]
        detail = entities.get("application") or entities.get("os") or entities.get("device")
        if detail and detail.lower() not in title.lower():
            title = f"{title} ({detail})"
        return title
    first = re.split(r"(?<=[.!?])\s|\n", text.strip())[0][:90].strip()
    first = first[0].upper() + first[1:] if first else "IT support request"
    return f"{category} issue: {first}" if category and category.lower() not in first.lower() else first


async def classify(
    text: str,
    db: AsyncSession,
    *,
    ticket_id: Optional[int] = None,
    allow_llm: bool = True,
) -> Classification:
    categories = await load_categories(db)
    intents = await load_intents(db)
    labels = {row.name: row.label for row in intents}
    by_name = {c.name: c for c in categories}
    cat, conf, hits = classify_by_rules(text, categories)
    # Level-0 safety rule: a security signal (phishing, malware, compromise) always routes to
    # Security, even when generic words like "email" or "password" score higher.
    security_intent = detect_intent(text, "Security", intents)
    if security_intent and "Security" in by_name and (cat is None or cat.name != "Security"):
        cat, conf = by_name["Security"], 0.9
    intent = detect_intent(text, cat.name if cat else None, intents)
    # An intent pattern hit on a category with no keyword match is still useful evidence
    if cat is None:
        intent = detect_intent(text, None, intents)
        ic = intent_category(intent, intents)
        if ic in by_name:
            cat, conf = by_name[ic], 0.5
    elif intent:
        conf = min(0.97, conf + 0.08)

    entities = extract_entities(text)
    result = Classification(
        category=cat.name if cat else None, category_id=cat.id if cat else None,
        sub_category=labels.get(intent) if intent else None, intent=intent,
        entities=entities, confidence=conf, method="rules", matched_keywords=hits,
    )

    if allow_llm and conf < LLM_CLASSIFY_BELOW:
        llm_result = await _classify_with_llm(text, categories, db, ticket_id)
        if llm_result is not None:
            result = _merge(result, llm_result, by_name)

    if result.category is None:
        # Nothing matched and no LLM: route to the general software queue with low confidence
        fallback = by_name.get("Software") or (categories[0] if categories else None)
        if fallback:
            result.category, result.category_id, result.confidence = fallback.name, fallback.id, 0.3
            result.method = "default"

    result.title = result.title or make_title(text, result.intent, result.category, result.entities, labels)
    logger.info("ticket_classified", category=result.category, intent=result.intent,
                confidence=round(result.confidence, 3), method=result.method, ticket_id=ticket_id)
    return result


async def _classify_with_llm(text, categories, db, ticket_id) -> Optional[LLMClassification]:
    names = ", ".join(c.name for c in categories)
    system = (
        "You classify IT helpdesk issues. Respond with ONLY a JSON object with keys: "
        '"category" (exactly one of: ' + names + '), "sub_category", "intent" (snake_case), '
        '"entities" (object of short strings: os, device, application, error_code), '
        '"confidence" (0-1), "title" (max 10 words). Do not invent details not in the text. ' + UNTRUSTED_RULES
    )
    res = await llm.complete(db=db, purpose="classification", tier=llm.SMALL, prompt=untrusted("issue", text, 2500),
                             system_prompt=system, schema=LLMClassification, max_tokens=300,
                             ticket_id=ticket_id)
    if res is None or res.parsed is None:
        return None
    parsed: LLMClassification = res.parsed  # type: ignore[assignment]
    if parsed.category not in {c.name for c in categories}:
        logger.warning("llm_classification_rejected", category=parsed.category)
        return None
    return parsed


def _merge(rules: Classification, llm_out: LLMClassification, by_name: dict[str, CategorySpec]) -> Classification:
    cat = by_name[llm_out.category]
    agree = rules.category == cat.name
    confidence = min(0.95, max(llm_out.confidence, rules.confidence) + (0.1 if agree else 0.0))
    if not agree and rules.category is not None:
        confidence = min(confidence, 0.7)  # disagreement between rules and model lowers trust
    entities = {**llm_out.entities, **rules.entities}  # deterministic extraction wins on conflict
    intent = rules.intent if agree and rules.intent else (llm_out.intent or rules.intent)
    return Classification(
        category=cat.name, category_id=cat.id,
        sub_category=llm_out.sub_category or rules.sub_category, intent=intent, entities=entities,
        confidence=confidence, method="rules+llm" if rules.category else "llm",
        matched_keywords=rules.matched_keywords, title=llm_out.title, llm_used=True,
    )
