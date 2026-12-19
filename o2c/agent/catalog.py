"""Small, inspectable product search over the imported catalog.

Aliases map words, not SKUs. A numeric specification or conflicting variant can
eliminate a candidate even if it has the highest lexical score.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

SKU = re.compile(r"\bHPS[-\u2010-\u2014 ]?\d+\b", re.I)
_ALIASES = {
    "toilet paper": "toilet tissue",
    "regular rolls": "standard roll",
    "trash liners": "trash bag",
    "trash bags": "trash bag",
    "garbage bags": "trash bag",
    "bolsas de basura": "trash bag",
    "basura": "trash",
    "galones": "gal",
    "galon": "gal",
    "gallons": "gal",
    "gallon": "gal",
    "gals": "gal",
    "negros": "black",
    "negras": "black",
    "negro": "black",
    "negra": "black",
    "guantes": "gloves",
    "nitrilo": "nitrile",
    "talla l": "large",
    "talla m": "medium",
    "talla s": "small",
    "film transparente": "cling film",
    "plastic wrap": "cling film",
    "rollos": "roll",
    "rolls": "roll",
    "repuesto": "refill",
    "hand sanitiser": "hand sanitizer",
    "sanitiser": "sanitizer",
    "concentrated": "concentrate",
    "conc": "concentrate",
    "mfold": "multifold",
    "aluminium": "aluminum",
    "ounce": "oz",
    "ounces": "oz",
    "milliliters": "ml",
    "litre": "l",
    "liters": "l",
    "containers": "container",
    "strips": "strip",
    "clamshells": "clamshell",
    "liners": "liner",
    "refills": "refill",
    "straws": "straw",
    "napkins": "napkin",
    "cups": "cup",
    "gloves": "glove",
    "kits": "kit",
    "lids": "lid",
    "bags": "bag",
    "filters": "filter",
    "towels": "towel",
}
_ALIAS_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(w) for w in sorted(_ALIASES, key=len, reverse=True)) + r")\b"
)
STOPWORDS = frozenset(
    "a an of the de talla for with at and in please can send me my us our this these want need "
    "its it smallish x cases case boxes box cs ea each two size ounces".split()
)
VARIANTS = frozenset(
    "black white blue clear brown medium large small nitrile latex vinyl standard jumbo multifold "
    "hardwound foam gel hot cold soup dinner sterile powder kraft glass neutral quat "
    "wooden plastic metal".split()
)
DIMENSION = re.compile(
    r"(?:\d+(?:\.\d+)?x\d+(?:\.\d+)?)|(?:#\s*\d+)|(?:\d+(?:\.\d+)?\s*(?:gal|oz|ml|ply|ft|in|l)\b)"
)


def normal(text):
    text = unicodedata.normalize("NFKD", str(text or "").casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"(?<=\d)-(?=ply)", " ", text)
    text = re.sub(r"(?<=\d)(?=[a-z])", " ", text)
    text = re.sub(r"(?<=\d)\s*x\s*(?=\d)", "x", text)
    text = _ALIAS_PATTERN.sub(lambda m: _ALIASES[m[0]], text)
    return " ".join(text.split())


def words(text):
    return set(re.findall(r"[a-z]+|\d+(?:\.\d+)?", normal(text))) - STOPWORDS


def concepts(text):
    w = words(text)
    families = set()
    triggers = {
        "glove": {"glove", "vinyl", "nitrile", "latex"},
        "tissue": {"toilet", "tissue"},
        "towel": {"towel", "multifold", "hardwound"},
        "liner": {"liner", "trash"},
        "foil": {"foil"},
        "film": {"film"},
        "filter": {"filter"},
        "soap": {"soap"},
        "sanitizer": {"sanitizer"},
        "cleaner": {"cleaner"},
        "disinfectant": {"disinfectant"},
        "straw": {"straw"},
        "napkin": {"napkin"},
        "cutlery": {"cutlery"},
        "clamshell": {"clamshell"},
    }
    for name, indicators in triggers.items():
        if indicators & w:
            families.add(name)
    if "bag" in w:
        if "gal" in w or "trash" in w:
            families.add("liner")
        elif "kraft" in w or "#" in text:
            families.add("paperbag")
        else:
            families.update(("paperbag", "liner"))
    if "lid" in w and ("cup" not in w or not re.search(r"cup(?:s)?\s+(?:with|and)\b", normal(text))):
        families.add("lid")
    elif "cup" in w and "coffee" not in w:
        families.add("cup")
    return families


def dimensions(text):
    return {re.sub(r"\s+", "", x) for x in DIMENSION.findall(normal(text))}


def identity_words(text):
    return {w for w in words(text) if not w.isnumeric() and w not in {"cs", "ea", "hps"}}


@dataclass
class Match:
    product: object | None
    candidates: list
    issue: str = ""

    def evidence(self):
        return [{"sku": p.pk, "name": p.name, "status": p.status} for p in self.candidates[:5]]


class Catalog:
    def __init__(self, products):
        self.products = list(products)
        self.by_sku = {p.pk.upper(): p for p in self.products}

    @staticmethod
    def attributes_agree(query, product, family):
        description = product.name
        declared = words(query) & VARIANTS
        recorded = words(description) & VARIANTS
        # Relative size is verified only for cataloged size variants such as gloves.
        if "glove" not in family:
            declared -= {"small", "large"}
        if not declared <= recorded:
            return False
        required_dimensions = dimensions(query)
        record_dimensions = dimensions(description)
        # Product names with packaging ranges include both endpoints.
        ranges = re.findall(r"(\d+)\s*[-–]\s*(\d+)\s*(oz|gal|ml|in)", normal(description))
        for lo, hi, unit in ranges:
            record_dimensions.update((lo + unit, hi + unit))
        return required_dimensions <= record_dimensions

    def _ranked(self, query):
        family = concepts(query)
        tokens = identity_words(query)
        scored = []
        for p in self.products:
            if family and not family.intersection(concepts(p.name)):
                continue
            if not self.attributes_agree(query, p, family):
                continue
            score = len(tokens & identity_words(p.name))
            if score or family:
                scored.append((score, p))
        return [p for _, p in sorted(scored, key=lambda pair: (-pair[0], pair[1].pk))]

    def resolve(self, description, explicit_sku=None, source="", order_skus=()):
        candidates = self._ranked(description)
        if explicit_sku:
            chosen = self.by_sku.get(explicit_sku.upper())
            if not chosen:
                return Match(
                    None, candidates, f"Unknown explicit SKU {explicit_sku}; confirm the catalog item."
                )
            family = concepts(description)
            conflicts = (
                family and not family.intersection(concepts(chosen.name))
            ) or not self.attributes_agree(description, chosen, family)
            if conflicts:
                return Match(
                    None,
                    [chosen, *[p for p in candidates if p.pk != chosen.pk]],
                    f"Description conflicts with explicit SKU {explicit_sku}.",
                )
            return self._status(chosen)
        if order_skus and len(candidates) > 1:
            existing = [p for p in candidates if p.pk in order_skus]
            if len(existing) == 1:
                candidates = existing
        if len(candidates) == 1 and concepts(description):
            p = candidates[0]
            if source:
                # Guard against a model specifying a variant that the customer did not mention.
                unsupported = (words(description) & VARIANTS) - words(source)
                if unsupported or not dimensions(description) <= dimensions(source):
                    return Match(None, candidates, "The suggested variant or size lacks source evidence.")
                if not concepts(source).intersection(concepts(description)):
                    return Match(
                        None,
                        candidates,
                        "The quoted product evidence does not identify the suggested catalog family.",
                    )
                if {"big", "little"} & words(source) or (
                    {"small", "large"} & words(source) and "glove" not in concepts(description)
                ):
                    return Match(None, candidates, "Relative size needs confirmation.")
            return self._status(p)
        reason = (
            "Multiple matching catalog items; confirm the variant."
            if candidates
            else "No verified catalog match."
        )
        return Match(None, candidates, reason)

    @staticmethod
    def _status(p):
        if p.status != "ACTIVE":
            successor = (
                f" Suggested successor {p.replaced_by} requires customer confirmation."
                if p.replaced_by
                else ""
            )
            return Match(p, [p], f"{p.pk} is discontinued.{successor}")
        return Match(p, [p])
