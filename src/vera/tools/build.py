from vera.plugins.loader import load_enabled
from vera.tools import author, calendar, checks, meals, notes, records, web
from vera.tools.registry import Registry, ToolContext


def build_registry(ctx: ToolContext) -> Registry:
    registry = Registry(ctx)
    meals.register(registry)
    records.register(registry)
    checks.register(registry)
    calendar.register(registry)
    web.register(registry)
    notes.register(registry)
    author.register(registry)
    registry.load_problems = load_enabled(registry)
    return registry
