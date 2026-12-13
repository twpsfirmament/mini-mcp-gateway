import http from "k6/http";
import { check } from "k6";

const URL = __ENV.TARGET_URL || "http://127.0.0.1:8000/mcp";

export const options = {
  vus: Number(__ENV.VUS || 1),
  duration: __ENV.DURATION || "10s",
};

const PROTOCOL_VERSION = "2026-07-28";

const body = JSON.stringify({
  jsonrpc: "2.0",
  id: 1,
  method: "tools/call",
  params: {
    name: "calc__add",
    arguments: { a: 2, b: 3 },
    _meta: {
      "io.modelcontextprotocol/protocolVersion": PROTOCOL_VERSION,
      "io.modelcontextprotocol/clientInfo": { name: "k6", version: "0" },
      "io.modelcontextprotocol/clientCapabilities": {},
    },
  },
});

const headers = {
  "Content-Type": "application/json",
  Accept: "application/json, text/event-stream",
  "Mcp-Protocol-Version": PROTOCOL_VERSION,
  "Mcp-Method": "tools/call",
  "Mcp-Name": "calc__add",
};
// Through APISIX we send a key; hitting the gateway directly we fake the header APISIX would add.
if (__ENV.API_KEY) {
  headers.apikey = __ENV.API_KEY;
} else {
  headers["X-Consumer-Username"] = __ENV.CONSUMER || "mcp_bob";
}

export default function () {
  const res = http.post(URL, body, { headers });
  // Tool errors (isError, e.g. a timeout) still come back as HTTP 200, so check the body too.
  check(res, {
    "status is 200": (r) => r.status === 200,
    "result is 5": (r) => {
      const result = r.json("result");
      return result !== null && result !== undefined && !result.isError && result.content[0].text === "5.0";
    },
  });
}
