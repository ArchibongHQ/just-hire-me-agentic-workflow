"""Negotiation one-pager per offer, sources shown.

Floor, target and stretch come from the benchmark; corpus median is
context. Every number names its source. The user negotiates; this
page only prepares.
"""


def negotiation_one_pager(offer, benchmark=None, corpus=None):
    offer = offer or {}
    benchmark = benchmark or {}
    corpus = corpus or {}
    currency = offer.get("currency") or benchmark.get("currency") or ""
    lines = [
        f"Negotiation one-pager: {offer.get('company') or 'offer'}",
        f"Offer base: {offer.get('base')} {currency}".rstrip(),
        f"Floor (walk-away below this): {benchmark.get('floor')} "
        f"{currency} (source: {benchmark.get('source') or 'benchmark'})",
        f"Target: {benchmark.get('target')} {currency} "
        f"(source: {benchmark.get('source') or 'benchmark'})",
        f"Stretch: {benchmark.get('stretch')} {currency} "
        f"(source: {benchmark.get('source') or 'benchmark'})",
    ]
    if corpus.get("median"):
        lines.append(
            f"Corpus median: {corpus['median']} {currency} "
            f"(n={corpus.get('n')}, source: "
            f"{corpus.get('source') or 'own corpus'})")
    lines += [
        "Tradeables, in order: start date, signing bonus, equity, "
        "remote days, review timing, title.",
        "Script: thank them, name the gap to target with the source, "
        "ask once, then stop talking.",
        "Never accept on the call. Get the revised offer in writing.",
    ]
    return "\n".join(lines)
