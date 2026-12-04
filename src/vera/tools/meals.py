from __future__ import annotations

from vera.memory.retrieve import remember_fact
from vera.tools.parse import ParsedItem, parse_meal_utterance
from vera.tools.registry import Registry, Tool


def _price(food, grams: float | None, pieces: float | None, estimate: dict | None) -> dict:
    estimated = False
    kcal = 0.0
    protein = 0.0
    if food is not None and pieces and food["kcal_per_piece"]:
        kcal = float(food["kcal_per_piece"]) * pieces
        protein = float(food["protein_per_piece"] or 0) * pieces
    elif food is not None and grams and food["kcal_per_100g"] is not None:
        kcal = float(food["kcal_per_100g"]) * grams / 100.0
        protein = float(food["protein_per_100g"] or 0) * grams / 100.0
    elif estimate:
        estimated = True
        kcal = float(estimate.get("kcal") or 0)
        protein = float(estimate.get("protein") or 0)
    else:
        estimated = True
    name = food["name"] if food is not None else (estimate or {}).get("name", "food")
    return {
        "name": name,
        "grams": grams,
        "pieces": pieces,
        "kcal": kcal,
        "protein": protein,
        "estimated": estimated or food is None,
    }


def describe_item(item: dict) -> str:
    if item.get("pieces"):
        count = int(item["pieces"]) if float(item["pieces"]).is_integer() else item["pieces"]
        noun = item["name"] if count == 1 else f"{item['name']}s" if item["name"] == "egg" else item["name"]
        if item["name"] == "egg":
            noun = "egg" if count == 1 else "eggs"
        return f"{count} {noun}"
    if item.get("grams"):
        grams = int(item["grams"]) if float(item["grams"]).is_integer() else item["grams"]
        return f"{grams} grams of {item['name']}"
    return item["name"]


def log_items(ctx, meal: str | None, parsed: list[ParsedItem], estimates: dict | None = None) -> dict:
    estimates = estimates or {}
    items = []
    unknown = []
    for parsed_item in parsed:
        food = ctx.db.find_food(parsed_item.name)
        estimate = estimates.get(parsed_item.name)
        if food is None and estimate is None:
            unknown.append(parsed_item.name)
        items.append(
            _price(
                food,
                parsed_item.grams,
                parsed_item.pieces,
                {"name": parsed_item.name, **estimate} if estimate else {"name": parsed_item.name} if food is None else None,
            )
        )
    stored = ctx.db.log_meal(meal, items)
    spoken_items = ", ".join(describe_item(item) for item in stored["items"])
    label = meal or "that meal"
    kcal = stored["kcal"]
    protein = stored["protein"]
    protein_text = str(int(protein)) if float(protein).is_integer() else str(protein)
    text = (
        f"Logged {label}: {spoken_items}, about {kcal} calories "
        f"and {protein_text} grams of protein."
    )
    if unknown:
        joined = ", ".join(unknown)
        text += f" I don't have {joined} in the food table, so I stored an estimate you can correct."
    elif any(item["estimated"] for item in stored["items"]):
        text += " Part of that is an estimate."
    return {**stored, "text": text}


def register(registry: Registry) -> None:
    ctx = registry.ctx

    def log_meal(args: dict) -> dict:
        meal = args.get("meal")
        raw_items = args.get("items") or []
        parsed = []
        estimates = {}
        for raw in raw_items:
            parsed.append(
                ParsedItem(
                    name=str(raw.get("name", "")).strip(),
                    grams=raw.get("grams"),
                    pieces=raw.get("pieces"),
                )
            )
            if raw.get("estimated_kcal") is not None or raw.get("estimated_protein") is not None:
                estimates[str(raw.get("name", "")).strip()] = {
                    "kcal": raw.get("estimated_kcal") or 0,
                    "protein": raw.get("estimated_protein") or 0,
                }
        if not parsed and args.get("text"):
            utterance = parse_meal_utterance(str(args["text"]))
            if utterance:
                meal = meal or utterance[0]
                parsed = utterance[1]
        if not parsed:
            return {"text": "Tell me the food and how much of it you had."}
        return log_items(ctx, meal, parsed, estimates)

    def correct_food(args: dict) -> dict:
        name = str(args.get("name", "")).strip()
        if not name:
            return {"text": "Which food should I correct?"}
        saved = ctx.db.correct_food(
            name,
            args.get("kcal_per_100g"),
            args.get("protein_per_100g"),
        )
        remember_fact(
            ctx.db,
            ctx.embedder,
            f"{saved} is {args.get('kcal_per_100g')} kcal per 100g.",
            pinned=1,
        )
        return {"text": f"I'll use your numbers for {saved} from now on."}

    registry.add(
        Tool(
            name="log_meal",
            description="Log foods with grams or pieces. Use estimated_kcal when the food is unknown.",
            parameters={
                "type": "object",
                "properties": {
                    "meal": {"type": "string"},
                    "items": {"type": "array"},
                    "text": {"type": "string"},
                },
            },
            fn=log_meal,
        )
    )
    registry.add(
        Tool(
            name="correct_food",
            description="Correct or add calories per 100 grams for a food.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "kcal_per_100g": {"type": "number"},
                    "protein_per_100g": {"type": "number"},
                },
                "required": ["name"],
            },
            fn=correct_food,
        )
    )
