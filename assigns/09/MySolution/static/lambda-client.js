// LAMBDA3 client: JSON-RPC to the Assign07 service. Returns an outcome
// {status: "value", value} | {status: "error", category: "syntax"|"type"}
// | {status: "other", detail}. "other" (timeouts, transport, internal) never
// matches an expectation.
export class LambdaClient {
  constructor(url = "http://127.0.0.1:8000/rpc", fetchImpl = (...a) => fetch(...a)) {
    this.url = url; this.fetch = fetchImpl; this.nextId = 1;
  }
  async interpret(source) {
    let res, body;
    try {
      res = await this.fetch(this.url, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ jsonrpc: "2.0", method: "lambda.interpret", params: { source }, id: this.nextId++ }),
      });
      body = await res.json();
    } catch (e) { return { status: "other", detail: "LAMBDA3 service unreachable" }; }
    if (body.result) return { status: "value", value: body.result.value, type: body.result.type };
    const code = body.error && body.error.code;
    if (code === -32010) return { status: "error", category: "syntax", detail: body.error.data?.message };
    if (code === -32011) return { status: "error", category: "type", detail: body.error.data?.message };
    return { status: "other", detail: body.error ? `${body.error.message} (${code})` : "bad response" };
  }
}

export function matches(expected, outcome) {
  if (expected.kind === "value") return outcome.status === "value" && outcome.value === expected.value;
  return outcome.status === "error" && outcome.category === expected.category;
}

export function describeOutcome(o) {
  if (o.status === "value") return `value ${o.value}`;
  if (o.status === "error") return `${o.category} error`;
  return `failed: ${o.detail}`;
}
