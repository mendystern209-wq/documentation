"""One display normalisation for merchant size labels, shared by every shopper/admin surface. Raw merchant labels are
kept (merchant_size_label / merchant_size_labels) for exact lookup and evidence; only casing and documented storefront
typos are corrected — never the size's meaning (24M/2 stays 24M/2)."""
from lulu_ingest import display_size  # noqa: F401  (single implementation)


def display_sizes(values) -> list:
    out = []
    for s in values or []:
        d = display_size(str(s))
        if d and d not in out:
            out.append(d)
    return out


def raw_map(values) -> dict:
    """display label → raw merchant label, only where they differ beyond casing."""
    return {display_size(str(s)): str(s) for s in values or [] if display_size(str(s)).casefold() != str(s).strip().casefold()}


def display_product(doc: dict) -> dict:
    """Copy of a product record with display-normalised sizes / stock_by_size keys; raw labels preserved."""
    if not doc:
        return doc
    out = dict(doc)
    sizes = doc.get("sizes") or []
    if sizes:
        out["sizes"] = display_sizes(sizes)
        rm = raw_map(sizes)
        if rm:
            out["merchant_size_labels"] = {**(doc.get("merchant_size_labels") or {}), **rm}
    if doc.get("size"):
        out["size"] = display_size(str(doc["size"]))
    if isinstance(doc.get("stock_by_size"), dict):
        sb = {}
        for k, v in doc["stock_by_size"].items():
            dk = display_size(str(k))
            sb[dk] = bool(sb.get(dk)) or bool(v)
        out["stock_by_size"] = sb
    if isinstance(doc.get("variants"), list):
        vs = []
        for v in doc["variants"]:
            if isinstance(v, dict) and v.get("size"):
                d = display_size(str(v["size"]))
                vs.append({**v, "size": d} | ({"merchant_size_label": v["size"]} if d.casefold() != str(v["size"]).strip().casefold() else {}))
            else:
                vs.append(v)
        out["variants"] = vs
    return out
