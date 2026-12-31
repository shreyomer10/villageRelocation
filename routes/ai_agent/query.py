"""Translate validated chat requests to bounded reporting reads."""

from pymongo.errors import PyMongoError

from .protocol import MAX_RESULT_DOCS
from .schema import COLLECTION_NAMES, FIELDS

MAX_STAGES = 12
MAX_TIME_MS = 5000
STAGES = {"$match", "$project", "$group", "$sort", "$unwind", "$skip", "$limit", "$count"}
OPERATORS = {
    "$and", "$or", "$nor", "$not", "$eq", "$ne", "$lt", "$lte", "$gt", "$gte",
    "$in", "$nin", "$exists", "$expr", "$elemMatch", "$size", "$ifNull", "$cond",
    "$sum", "$avg", "$min", "$max", "$first", "$last", "$addToSet", "$toDouble",
    "$toInt", "$toString", "$add", "$subtract", "$multiply", "$divide", "$round",
    "$concat", "$toLower", "$arrayElemAt", "$isArray", "$literal", "$switch",
}


def _valid_expression(value, depth: int = 0) -> bool:
    if depth > MAX_STAGES:
        return False
    if isinstance(value, list):
        return all(_valid_expression(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return all((not key.startswith("$") or key in OPERATORS)
                   and _valid_expression(item, depth + 1) for key, item in value.items())
    return True


def _stages(query: dict) -> list:
    """Keep find-style sort, limit and projection inside the same reporting view."""
    if query["op"] == "aggregate":
        return query["pipeline"]
    stages = [{"$match": query["filter"]}]
    if query.get("sort"):
        stages.append({"$sort": query["sort"]})
    if query.get("limit"):
        stages.append({"$limit": query["limit"]})
    if query.get("projection"):
        stages.append({"$project": query["projection"]})
    return stages


def execute_query(db, query: dict) -> dict:
    """Expose the listed fields only, before processing any model-supplied stage."""
    name = query["collection"]
    stages = _stages(query)
    if len(stages) > MAX_STAGES:
        return {"ok": False, "error": "Pipeline too long"}
    for stage in stages:
        if not isinstance(stage, dict) or len(stage) != 1:
            return {"ok": False, "error": "Expected one operation per stage"}
        operation, value = next(iter(stage.items()))
        if operation not in STAGES or not _valid_expression(value):
            return {"ok": False, "error": "Unsupported reporting operation"}
    fields = dict.fromkeys(FIELDS[name].split(), 1)
    pipeline = [{"$project": {"_id": 0, **fields}}, *stages, {"$limit": MAX_RESULT_DOCS + 1}]
    try:
        collection = db[COLLECTION_NAMES.get(name, name)]
        rows = list(collection.aggregate(pipeline, maxTimeMS=MAX_TIME_MS, allowDiskUse=False))
    except (PyMongoError, TypeError, ValueError, OverflowError):
        return {"ok": False, "error": "Query failed. Check field types or simplify the request."}
    return {"ok": True, "data": rows[:MAX_RESULT_DOCS], "truncated": len(rows) > MAX_RESULT_DOCS}
