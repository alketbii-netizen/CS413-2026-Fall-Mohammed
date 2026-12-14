"""Python mirror of the studio's run workflow (used by the integration test).

Mirrors static/lambda-client.js: classify a LAMBDA3 JSON-RPC response and
compare it with a stored expectation. Snapshot cases before running; one
failure never stops the rest.
"""
from __future__ import annotations

import json


def classify(resp: dict | None) -> dict:
    if not resp:
        return {"status": "other", "detail": "no response"}
    if "result" in resp:
        return {"status": "value", "value": resp["result"]["value"]}
    code = resp.get("error", {}).get("code")
    if code == -32010:
        return {"status": "error", "category": "syntax"}
    if code == -32011:
        return {"status": "error", "category": "type"}
    return {"status": "other", "detail": code}


def matches(expected: dict, outcome: dict) -> bool:
    if expected["kind"] == "value":
        return outcome["status"] == "value" and outcome["value"] == expected["value"]
    return outcome["status"] == "error" and outcome["category"] == expected["category"]


def run_collection(collection: dict, interpret) -> list[dict]:
    """interpret(source) -> JSON-RPC response dict (or raises)."""
    snapshot = [{"id": k["id"], "name": k["name"], "source": k["source"],
                 "expected": dict(k["expected"])} for k in collection["cases"]]
    results = []
    for k in snapshot:
        try:
            outcome = classify(interpret(k["source"]))
        except Exception as e:  # transport failure: never a match, keep going
            outcome = {"status": "other", "detail": type(e).__name__}
        results.append({"case_id": k["id"], "source": k["source"], "name": k["name"],
                        "outcome": outcome, "passed": matches(k["expected"], outcome)})
    return results


def rpc_interpreter(client):
    counter = iter(range(1, 10**9))

    def interpret(source):
        r = client.post("/rpc", data=json.dumps({"jsonrpc": "2.0", "method": "lambda.interpret",
                                                  "params": {"source": source}, "id": next(counter)}),
                        content_type="application/json")
        return r.get_json()
    return interpret
