# mini-mcp-gateway

A small MCP gateway. AI apps connect to one endpoint and get the tools of several MCP servers behind it.

```
AI app ──apikey──> APISIX ══mTLS══> MCP gateway ──stdio──> calc server
                   (auth,              (routing, RBAC,      time server
                    rate limit)         secret blocking)    fetch server (official)
                                                             git server (official)
```

- **APISIX** checks the API key, rate-limits each user, and removes the key before passing the request on.
- **APISIX and the MCP gateway check each other's certificates (mTLS)**, so the user name APISIX passes on in `X-Consumer-Username` can be trusted.
- **MCP gateway** merges the tools of all backend MCP servers, decides which tools each user can see and call, and forwards calls.

## What it does

- Merges tools from all backends and prefixes them with the backend name: `calc__add`, `time__get_time`, `fetch__fetch`, `git__git_log`
- Routes each call back to the right backend with the original tool name
- Live tool list: when a backend announces a tool change (`subscriptions/listen`), the gateway re-reads that backend's tools, swaps in the new routes, and tells its own listening clients. Every backend is also re-read every 120s, which covers backends that can't announce changes (fetch, git); if a re-read fails the last known tools are kept
- Skips a backend that fails to start; the others keep working
- Role-based access: each user only sees and calls the tools their role allows (`config.yaml`)
- Per-call timeout (20s): a backend that hangs returns a tool error the model can read, instead of leaving the caller waiting
- Secret blocking: tool arguments and results are scanned for things shaped like credentials (this gateway's own `mcpgw_` API keys, GitHub, AWS and Slack tokens, private keys). A call with a secret in its arguments is never forwarded; a result with one is withheld. Either way the model gets a tool error saying what kind of secret was found and where, never the secret itself
- One JSON log line per request: who, which tool, how long, and the result (`ok`, `tool_error`, `denied`, `secret_blocked`, `timeout`, `cancelled`, `error`). Only argument names are logged, never values
- Runs on Kubernetes (kind) behind APISIX
- Only APISIX can reach the gateway inside the cluster (NetworkPolicy)
- mTLS between APISIX and the gateway: a [ghostunnel](https://github.com/ghostunnel/ghostunnel) sidecar only lets in clients with the `apisix` certificate, and APISIX only talks to a gateway whose certificate is signed by our CA. The gateway itself listens on `127.0.0.1`, so nothing can skip the sidecar
- Rejects requests from browsers on kind (any request with an `Origin` header gets `403`), which blocks DNS rebinding attacks. Locally, pages on `localhost` such as the MCP Inspector are still allowed
- Health checks: the gateway has a `/health` endpoint, and Kubernetes restarts it if it hangs. It doesn't check the backends, so one dead backend doesn't take the others down with it

## Run locally

```bash
uv sync
uv run main.py
```

Connect any MCP client (for example `npx @modelcontextprotocol/inspector`) to `http://127.0.0.1:8000/mcp` using Streamable HTTP.
Add the header `X-Consumer-Username: mcp_bob` to see all tools. Without it you see none.

## Run on kind with APISIX

```bash
kind create cluster --name mcp
docker build -t mini-mcp-gateway:dev .
kind load docker-image mini-mcp-gateway:dev --name mcp

# Certificates for mTLS (written to certs/, which git ignores). ca.key stays on your machine.
./scripts/gen-certs.sh
kubectl create namespace mcp
kubectl create namespace ingress-apisix
kubectl create secret tls gateway-tls -n mcp --cert=certs/gateway.crt --key=certs/gateway.key
kubectl create secret generic mtls-ca -n mcp --from-file=ca.crt=certs/ca.crt
kubectl create secret tls apisix-client -n mcp --cert=certs/apisix.crt --key=certs/apisix.key
kubectl create secret generic upstream-ca -n ingress-apisix --from-file=ca.crt=certs/ca.crt

kubectl create configmap mcp-gateway-config -n mcp --from-file=config.yaml
kubectl apply -f k8s/gateway.yaml
kubectl apply -f k8s/networkpolicy.yaml

helm repo add apisix https://apache.github.io/apisix-helm-chart && helm repo update
helm install apisix apisix/apisix --version 3.1.0 \
  --namespace ingress-apisix \
  -f k8s/apisix-values.yaml \
  --set apisix.deployment.role_traditional.config_provider=yaml \
  --set etcd.enabled=false \
  --set ingress-controller.enabled=true \
  --set ingress-controller.config.provider.type=apisix-standalone \
  --set ingress-controller.apisix.adminService.namespace=ingress-apisix

# API keys start with mcpgw_ so the gateway can spot them in tool arguments without knowing their values.
for u in alice bob; do
  kubectl create secret generic $u-key -n mcp --from-literal=key="mcpgw_$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 32)"
done
kubectl apply -f k8s/apisix-route.yaml

kubectl port-forward -n ingress-apisix svc/apisix-gateway 9080:80
```

Connect to `http://127.0.0.1:9080/mcp` with the header `apikey: <alice's key>`:

| User | Role | Can use |
|---|---|---|
| alice | calculator | `calc__*` |
| bob | admin | everything, including `fetch__fetch` and `git__git_commit` |

No key or a wrong key gets `401`. More than 10 requests a minute gets `429`.

To change `config.yaml` on kind without rebuilding the image:

```bash
kubectl create configmap mcp-gateway-config -n mcp --from-file=config.yaml --dry-run=client -o yaml | kubectl apply -f -
kubectl rollout restart deploy/mcp-gateway -n mcp
```

## Load test

k6 calls `calc__add` in a loop. VU is the number of virtual users, each sending its next request as soon as the last one returns.

![Requests per second by path and load](docs/k6-rps.svg)

| Path | 1 VU: req/s, avg, p95 | 10 VU: req/s, avg, p95 |
|---|---|---|
| Direct to gateway | 599, 1.60 ms, 2.01 ms | 1089, 9.12 ms, 11.81 ms |
| Through APISIX | 503, 1.91 ms, 2.75 ms | 966, 10.27 ms, 14.02 ms |
| Through APISIX + mTLS | 347, 2.76 ms, 5.09 ms | 925, 10.71 ms, 15.36 ms |

- At 1 VU nothing waits in a queue, so each layer's cost shows up directly: APISIX adds about 0.3 ms per request and the mTLS sidecar about 0.85 ms.
- At 10 VU throughput levels off around 1,000 req/s, most likely because the gateway is a single Python process. The extra hops run on other CPU cores, so they barely lower throughput.
- Measured on single-node kind (8 CPUs) with k6 in the same cluster, so k6, APISIX and the gateway share the CPUs. The direct path was measured before the mTLS sidecar was added; the gateway now only listens on `127.0.0.1`, so that path no longer exists.

## Files

| File | What it is |
|---|---|
| `main.py` | The MCP gateway: HTTP server, tool routing, RBAC middleware |
| `backend_manager.py` | Starts the backend MCP servers and keeps the connections open |
| `router.py` | Builds the merged tool list and the routing table |
| `config.yaml` | Backend MCP servers to start, roles, and who can use which tools. On kind it is mounted from a ConfigMap |
| `rbac.py` | Checks a user's role against a tool name |
| `secrets_scan.py` | Finds credential-shaped strings in tool arguments and results |
| `observability.py` | Request log middleware |
| `tool_sync.py` | Keeps the tool list and routes current: listens for backend tool changes, re-reads every 120s, and notifies listening clients |
| `servers/` | Two small backend MCP servers written for testing (calc, time; `time__add_tool` adds a tool at runtime to exercise live tool updates). The other two backends are the official [fetch](https://github.com/modelcontextprotocol/servers/tree/main/src/fetch) and [git](https://github.com/modelcontextprotocol/servers/tree/main/src/git) servers, installed as Python dependencies |
| `k8s/` | Kubernetes and APISIX config (`apisix-values.yaml` turns on APISIX's check of the gateway certificate) |
| `scripts/gen-certs.sh` | Creates the CA and the two certificates for mTLS |
| `scripts/make-demo-repo.sh` | Creates `demo-repo/`, the only repository the git server may touch (`--repository`). Run it once before starting the gateway locally; the Docker image runs it at build time |
| `loadtest/` | k6 load test script and the Kubernetes Jobs that run it |
| `docs/` | Load test chart |
