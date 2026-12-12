"""Deterministic category selection; AI recommendations never gate RCA."""


def value(span, name, default=None):
    return span.get(name, default) if isinstance(span, dict) else getattr(span, name, default)


def rule_category(spans, honor_explicit=True):
    if honor_explicit:
        for span in spans:
            for category in (value(span, "category"), (value(span, "attributes") or {}).get("category")):
                if isinstance(category, str) and category.strip() and category not in {"general", "custom"}:
                    return str(category), 1.0
    text = " ".join(f"{value(s, 'service_name', '')} {value(s, 'operation_name', '')}" for s in spans).lower()
    rules = {
        "banking": ["bank", "transfer", "account", "withdraw", "funds", "ledger"],
        "food": ["food", "order", "delivery", "restaurant", "pizza", "menu"],
        "retail": ["retail", "shop", "checkout", "inventory", "coupon", "cart", "warehouse", "catalog"],
    }
    for category, words in rules.items():
        if any(word in text for word in words):
            return category, 1.0
    return "general", 0.0
