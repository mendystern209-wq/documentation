"""Merchant-printed size-label matching.

Only exact labels and exact components printed inside one merchant label match:
4/5 matches a child entered as 4 or 5, while 6M/9M never invents 7M or 8M.
This is not size conversion, interpolation, or fit prediction.
"""
import re

_VALID_COMPONENT = re.compile(
    r"^(?:\d+(?:\.\d+)?(?:m|mo|months|y|yr|yrs|year|years|t|x)?|xxs|xs|s|m|l|xl|xxl|xxxl|xp|xsp|p)$"
)


def compact_key(value) -> str:
    raw = str(value or "").strip().lower()
    # Some merchants redundantly store the option name inside the option value (“Size 3”).
    # The numeral/word after that marker is still the exact printed size component; stripping only the marker is not conversion.
    raw = re.sub(r"^sizes?\s*[:.]?\s+", "", raw)
    key = re.sub(r"\s+", "", raw)
    return re.sub(r"^sizes?(?=\d)", "", key)


def semantic_key(value) -> str:
    """Canonicalize unit spelling without changing the size itself.

    2Y/2yr/2 years are the merchant spelling out the same numeric clothing year size;
    6M/6MO/6 months are the same month size. This never equates T sizes, shoe sizes,
    or alpha sizes, and never interpolates between printed labels.
    """
    key = compact_key(value)
    key = re.sub(r"^(\d+(?:\.\d+)?)(?:years|year|yrs|yr|y)$", r"\1", key)
    return re.sub(r"^(\d+(?:\.\d+)?)(?:months|mo)$", r"\1m", key)


def printed_components(label) -> set:
    key = compact_key(label)
    if not key:
        return set()
    parts = [p for p in re.split(r"[/\-–—]", key) if p]
    if len(parts) > 1 and all(_VALID_COMPONENT.match(p) for p in parts):
        return {semantic_key(p) for p in parts}
    return set()


def matches(requested_size, merchant_label) -> bool:
    requested = semantic_key(requested_size)
    merchant = semantic_key(merchant_label)
    return bool(
        requested
        and merchant
        and (requested == merchant or requested in printed_components(merchant))
    )
