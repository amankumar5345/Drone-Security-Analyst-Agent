"""Deterministic text perception.

Turns a frame description such as "Blue Ford F150 pickup entering through main gate"
into structured `Detection`s. It is the offline fallback for the LLM adapter and the
baseline used in tests. It tolerates typos ("prson near gat") through fuzzy matching.
"""
from __future__ import annotations

import difflib
import re

from agent.schemas import Detection

PERSON = {"person", "man", "woman", "people", "intruder", "someone", "figure", "courier",
          "guard", "gardener", "stranger", "individual", "boy", "girl", "kid", "child"}
VEHICLE_SUB = {
    "truck": "truck", "pickup": "truck", "lorry": "truck",
    "car": "car", "sedan": "car", "suv": "car", "hatchback": "car", "jeep": "car",
    "van": "van", "minivan": "van",
    "motorbike": "motorbike", "motorcycle": "motorbike", "scooter": "motorbike", "bike": "motorbike",
    "bicycle": "bicycle", "cycle": "bicycle",
}
ANIMAL = {"dog", "cat", "cow", "monkey", "animal", "stray"}
PACKAGE = {"package", "parcel", "box", "bag", "suitcase"}
COLORS = {"red", "blue", "white", "black", "grey", "gray", "silver", "green", "yellow",
          "orange", "brown", "maroon", "dark", "beige"}
MAKES = {"ford": "Ford", "toyota": "Toyota", "honda": "Honda", "maruti": "Maruti", "suzuki": "Suzuki",
         "hyundai": "Hyundai", "mahindra": "Mahindra", "tata": "Tata", "kia": "Kia", "bmw": "BMW",
         "tesla": "Tesla", "amazon": "Amazon", "dhl": "DHL"}
MODELS = {"f150": "F150", "f-150": "F150", "innova": "Innova", "city": "City", "swift": "Swift",
          "creta": "Creta", "thar": "Thar", "nexon": "Nexon", "seltos": "Seltos", "activa": "Activa",
          "scorpio": "Scorpio"}
MODEL_SUB = {"F150": "truck", "Innova": "car", "City": "car", "Swift": "car", "Creta": "car",
             "Thar": "car", "Nexon": "car", "Seltos": "car", "Activa": "motorbike", "Scorpio": "car"}
ACTIONS = {
    "standing": "standing", "loitering": "standing", "waiting": "standing", "lingering": "standing",
    "peering": "standing", "crouching": "standing", "hiding": "standing",
    "walking": "walking", "approaching": "walking", "pacing": "walking", "wandering": "walking",
    "entering": "entering", "enters": "entering", "entered": "entering", "arriving": "entering",
    "arrives": "entering", "pulls": "entering", "driving": "entering",
    "exiting": "exiting", "exits": "exiting", "leaving": "exiting", "leaves": "exiting", "departs": "exiting",
    "parked": "parked", "parks": "parked", "parking": "parked",
    "climbing": "climbing", "scaling": "climbing", "jumping": "climbing", "climbs": "climbing",
    "running": "running", "fleeing": "running",
    "carrying": "carrying", "delivering": "carrying",
}
ATTRS = {"hoodie", "mask", "masked", "backpack", "helmet", "uniform", "flashlight", "torch", "cap",
         "jacket", "gloves", "ladder", "crowbar"}
ZONES = [
    (r"visitor parking|parking", "parking"),
    (r"main gate|front gate|gate|entrance", "main_gate"),
    (r"driveway|drive way", "driveway"),
    (r"garage", "garage"),
    (r"front door|porch|doorstep|door", "front_door"),
    (r"back ?yard|garden|lawn", "backyard"),
    (r"tool shed|shed|storage", "shed"),
    (r"perimeter|fence|boundary wall|compound wall|wall", "perimeter_fence"),
]
NUMBERS = {"two": 2, "three": 3, "four": 4, "2": 2, "3": 3, "4": 4}
EMPTY = re.compile(r"\b(no activity|empty|nothing|clear|quiet|no one|nobody)\b", re.I)

VOCAB = sorted(PERSON | set(VEHICLE_SUB) | ANIMAL | PACKAGE | COLORS | set(MAKES) | set(MODELS)
               | set(ACTIONS) | ATTRS | {"gate", "garage", "driveway", "fence", "shed", "backyard",
                                          "parking", "door", "fire", "smoke", "flames", "near", "moving"})


PROTECT = {"main", "front", "near", "from", "into", "with", "what", "that", "this", "then", "there",
           "their", "side", "back", "rear", "left", "right", "over", "under", "past", "along", "inside",
           "outside", "around", "open", "closed", "light", "lights", "night", "dawn", "rain", "wind",
           "drone", "frame", "time", "location", "slowly", "quickly", "again", "same", "another", "rising",
           "the", "and", "for", "his", "her", "its", "are", "was", "has", "one", "man", "men", "car",
           "road", "lane", "street", "house", "home", "yard", "camera", "view", "seen", "spotted", "dog",
           "delivery", "through", "towards", "toward", "across", "behind", "beside", "trying", "tries",
           "looking", "check", "checks", "hand", "hands", "phone", "while", "still", "long", "since",
           "minutes", "stops", "stopped", "turns", "returns", "returned", "drives", "away", "out", "off"}


FUZZY = True   # switched off by the evaluation's perception ablation


def _fix_typos(text: str) -> tuple[str, bool]:
    """Snap misspelt words to the vocabulary ("prson" -> "person")."""
    if not FUZZY:
        return text, False
    fixed, changed = [], False
    for tok in re.findall(r"[A-Za-z0-9\-]+|[^A-Za-z0-9\-]+", text):
        low = tok.lower()
        if tok.isalpha() and len(low) >= 3 and low not in VOCAB and low not in PROTECT:
            m = difflib.get_close_matches(low, VOCAB, n=1, cutoff=0.84)
            if m:
                fixed.append(m[0])
                changed = True
                continue
        fixed.append(tok)
    return "".join(fixed), changed


def _zone(text: str, default: str | None) -> str | None:
    for pat, z in ZONES:
        if re.search(rf"\b(?:{pat})\b", text, re.I):
            return z
    return default


def parse_clause(clause: str, default_zone: str | None) -> list[Detection]:
    text, typo = _fix_typos(clause)
    low = text.lower()
    words = re.findall(r"[a-z0-9\-]+", low)
    if not words or (EMPTY.search(low) and not any(w in PERSON or w in VEHICLE_SUB for w in words)):
        return []
    zone = _zone(low, default_zone)
    action = next((ACTIONS[w] for w in words if w in ACTIONS), None)
    attrs = sorted({("mask" if w == "masked" else "flashlight" if w == "torch" else w) for w in words if w in ATTRS})
    if "dark" in words and "hoodie" in words:
        attrs = sorted((set(attrs) - {"hoodie"}) | {"dark hoodie"})
    color = next((("grey" if w == "gray" else w) for w in words if w in COLORS and w != "dark"), None)
    make = next((MAKES[w] for w in words if w in MAKES), None)
    model = next((MODELS[w] for w in words if w in MODELS), None)
    conf = 0.55 if typo else 0.85
    count = next((NUMBERS[w] for w in words if w in NUMBERS), 1)

    dets: list[Detection] = []
    if "fire" in words or "flames" in words:
        dets.append(Detection(obj_class="fire", zone=zone, confidence=conf))
    if "smoke" in words:
        dets.append(Detection(obj_class="smoke", zone=zone, confidence=conf))

    sub = next((VEHICLE_SUB[w] for w in words if w in VEHICLE_SUB), None)
    if model and not sub:
        sub = MODEL_SUB.get(model)
    if sub or model:
        vehicle_action = action if action in {"entering", "exiting", "parked"} else action
        dets.append(Detection(obj_class="vehicle", subtype=sub, color=color, make=make, model=model,
                              zone=zone, action=vehicle_action, confidence=conf))
    person_word = next((w for w in words if w in PERSON), None)
    if person_word:
        n = count if person_word in {"people"} or count > 1 else 1
        role = [person_word] if person_word in {"courier", "guard", "gardener"} else []
        for _ in range(n):
            dets.append(Detection(obj_class="person", attributes=sorted(set(attrs) | set(role)),
                                  zone=zone, action=action, confidence=conf))
    if any(w in PACKAGE for w in words) and not person_word or ("left" in words and any(w in PACKAGE for w in words)):
        dets.append(Detection(obj_class="package", zone=zone, confidence=conf))
    if any(w in ANIMAL for w in words):
        dets.append(Detection(obj_class="animal", subtype=next(w for w in words if w in ANIMAL), zone=zone,
                              action=action, confidence=conf))
    if not dets and re.search(r"\b(moving|movement|something|motion|shadow)\b", low):
        dets.append(Detection(obj_class="other", zone=zone, action="walking", confidence=0.35))
    for d in dets:
        d.source = "regex"
    return dets


def perceive(description: str | None, default_zone: str | None = None) -> list[Detection]:
    if not description:
        return []
    # strip a leading "Frame 12:" label
    description = re.sub(r"^\s*frame\s*\d+\s*[:\-]\s*", "", description, flags=re.I)
    out: list[Detection] = []
    for clause in re.split(r";|\.\s+|\bwhile\b", description):
        if clause.strip():
            out.extend(parse_clause(clause.strip(), default_zone))
    return out
