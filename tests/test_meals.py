from vera.turn import handle_utterance


def test_breakfast_calories(db, embedder, registry):
    spoken = handle_utterance(
        db,
        embedder,
        registry,
        "I'm having 4 eggs and 200g of oats for breakfast, log the calories",
    )
    assert "1066" in spoken
    assert "egg" in spoken
    assert "oats" in spoken
    meals = db.query("SELECT COUNT(*) AS n FROM meals")
    assert meals[0]["n"] == 1


def test_unknown_food_is_marked_estimated(db, embedder, registry):
    spoken = handle_utterance(db, embedder, registry, "I ate 50g of dragonfruit for a snack, log it")
    assert "estimate" in spoken.lower()
    row = db.query("SELECT estimated FROM meal_items")[0]
    assert row["estimated"] == 1


def test_weight_and_yesterday_meals(db, embedder, registry):
    handle_utterance(db, embedder, registry, "My weight is 82.4 kilos")
    latest = db.latest_weight()
    assert latest["kg"] == 82.4
    report = handle_utterance(db, embedder, registry, "What did I eat yesterday?")
    assert "don't have any meals" in report
