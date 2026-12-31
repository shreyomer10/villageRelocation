"""Offline reporting benchmark. Scripted model turns, local MongoDB simulation."""

import json
from types import SimpleNamespace

import mongomock

from routes.ai_agent.executor import run_conversation


def query(collection, village, *stages):
    return {"queries": [dict(intent=f"Report on {collection} in {village}", collection=collection,
                             op="aggregate", pipeline=[{"$match": {"villageId": village}}, *stages])]}


def check(db, turns, expected, **payload):
    """Check each observation before allowing a scripted final response."""
    turns = iter(turns)

    def generate(contents, **kwargs):
        observation = contents[-1].parts[0].text
        if observation.startswith("QUERY RESULTS"):
            rows = json.loads(observation.split("data: ", 1)[1])
            if rows != expected.pop(0):
                raise AssertionError(observation)
        return SimpleNamespace(text=json.dumps(next(turns, {"final": payload})))

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
    answer, trace = run_conversation(client, "offline", [], payload["title"], db)
    if expected or answer != payload or not all(item["outcome"]["ok"] for item in trace):
        raise AssertionError((answer, trace))
    return len(trace)


def evaluate():
    db = mongomock.MongoClient().reporting
    for i in range(1, 26):
        village = f"V{i}"
        db.villages.insert_one(dict(villageId=village, delete=False))
        db.testing.insert_many([dict(villageId=village, familyId=f"{i}-{j}", relocationOption=str(j % 3)) for j in range(i)])
        db.plots.insert_many([dict(villageId=village, typeId="A" if j % 2 else "B",
                                   deleted=j == i) for j in range(i + 1)])

    reads = 0
    for i in range(1, 26):
        village = f"V{i}"
        count = query("families", village, {"$count": "n"})
        result = [{"n": i}]
        reads += check(db, [count], [result], type="text",
                       title=f"Family count in {village}", summary=f"{i} families")
        lookup = query("villages", village, {"$match": {"delete": False}},
                       {"$project": {"villageId": 1}})
        reads += check(db, [lookup, count], [[{"villageId": village}], result], type="table",
                       title=f"Active village and families in {village}", summary=f"{i} families",
                       columns=[dict(key="n", label="Families")], rows=result)
        group = query("plots", village, {"$match": {"deleted": False}},
                      {"$group": {"_id": "$typeId", "value": {"$sum": 1}}},
                      {"$project": {"_id": 0, "name": "$_id", "value": 1}}, {"$sort": {"name": 1}})
        rows = [dict(name=key, value=n) for key, n in (("A", i // 2), ("B", (i + 1) // 2)) if n]
        reads += check(db, [group], [rows], type="pie_chart", data=rows,
                       title=f"Plot distribution in {village}", summary=f"{i} active plots")
        options = query("families", village,
                        {"$group": {"_id": "$relocationOption", "value": {"$sum": 1}}},
                        {"$project": {"_id": 0, "name": "$_id", "value": 1}}, {"$sort": {"name": 1}})
        rows = [dict(name=str(j), value=len(range(j, i, 3))) for j in range(min(3, i))]
        reads += check(db, [options], [rows], type="bar_chart", data=rows,
                       title=f"Compare relocation options in {village}", summary=f"{i} families",
                       xKey="name", bars=[dict(key="value", label="Plots")])

    print(f"25 villages x 4 response formats passed, {reads} reads, zero network calls")


if __name__ == "__main__":
    evaluate()
