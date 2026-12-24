# Grafana Beyla eBPF HTTP/gRPC Prometheus Metrics Schema (Verified via `curl /metrics`)

## 1. Test Environment & Evidence Source

- **Tool & Image:** `docker.io/grafana/beyla:3.46.0` (Helm chart `grafana/beyla` `v1.16.22`, OpenTelemetry SDK `1.47.0`, OBI revision `6b084ad`)
- **Workloads Instrumented (Zero Application Code Changes):**
  - `frontend:v3.0.3` (Go binary `/src/server` — HTTP `:8080` server + gRPC client)
  - `product-catalog-service:v3.0.3` (Go binary `/src/server` — gRPC `:3550` server)
  - `currency-service:v3.0.3` (Node.js `@grpc/grpc-js` — gRPC `:7000` server)
- **Scrape Endpoint:** `GET http://<beyla-pod-ip>:9400/metrics` (`prometheus_export.port: 9400`, `path: /metrics`)

> **Verification Note:** All metric names, `# TYPE` declarations, histogram bucket boundaries (`le`), status-code label values, and Kubernetes metadata labels (`k8s_namespace_name`, `k8s_deployment_name`, `k8s_pod_name`) below have been verified both locally and **live on Amazon EKS (`ai-rca-dev-cluster`, 6 `t3.medium` AL2023 nodes)** across all 10 HTTP/gRPC Online Boutique deployments in `microservices-dev`.

---

## 2. Exported Prometheus Metric Families

| Metric Family | Type | Unit | Description (`# HELP`) |
| --- | --- | --- | --- |
| `http_server_request_duration_seconds` | `histogram` (`_bucket`, `_sum`, `_count`) | **seconds** | `duration of HTTP service calls from the server side, in seconds` |
| `rpc_server_call_duration_seconds` | `histogram` (`_bucket`, `_sum`, `_count`) | **seconds** | `duration of RPC service calls from the server side, in seconds` |
| `rpc_client_call_duration_seconds` | `histogram` (`_bucket`, `_sum`, `_count`) | **seconds** | `duration of RPC service calls from the client side, in seconds` |
| `http_server_request_body_size_bytes` | `histogram` | `bytes` | `size, in bytes, of the HTTP request body as received at the server side` |
| `http_server_response_body_size_bytes` | `histogram` | `bytes` | `size, in bytes, of the HTTP response body as received at the server side` |
| `target_info` | `gauge` | `1` | `attributes associated to a given monitored entity` |
| `beyla_build_info` | `gauge` | `1` | Build/version metadata of the Beyla/OBI eBPF agent |

> **Important Naming Caveat (Beyla v3.x / OTel SemConv v1.28+):**
> The gRPC server latency histogram is **`rpc_server_call_duration_seconds`** (and client histogram is `rpc_client_call_duration_seconds`), **not** `rpc_server_duration_seconds` or `rpc_server_duration_milliseconds`.

---

## 3. Exact Histogram Bucket Boundaries (`le`, in Seconds)

Both `http_server_request_duration_seconds_bucket` and `rpc_server_call_duration_seconds_bucket` expose 16 buckets in **seconds**:

```text
0, 0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1, 2.5, 5, 7.5, 10, +Inf
```

Because buckets are already in **seconds**, `histogram_quantile(0.90, ...)` and `histogram_quantile(0.50, ...)` directly match the `rca-api/schemas.py` contract (`<service>_latency` and `<service>_latency-50` in seconds, which `ml/src/rcaeval_loader.py` scales by `1000.0` to milliseconds).

---

## 4. Exact Labels & Status-Code Values

### 4.1. HTTP Server Metrics (`http_server_request_duration_seconds_*`)

Verbatim sample lines from `curl /metrics`:

```prometheus
http_server_request_duration_seconds_count{client_address="172.20.0.1",error_type="",http_request_method="GET",http_response_status_code="200",http_route="/_healthz",instance="6511ae740354:2319",job="server",network_protocol_version="1.1",server_address="",server_port="8080",service_name="server",service_namespace="",url_path="/_healthz",url_scheme="http"} 6
http_server_request_duration_seconds_count{client_address="172.20.0.1",error_type="500",http_request_method="GET",http_response_status_code="500",http_route="/product/{id}",instance="6511ae740354:2319",job="server",network_protocol_version="1.1",server_address="",server_port="8080",service_name="server",service_namespace="",url_path="/product/DOES_NOT_EXIST",url_scheme="http"} 6
```

- **Status code label:** `http_response_status_code` (numeric HTTP status string: `"200"`, `"500"`, etc.; server errors match `http_response_status_code=~"5.."`).
- **Method & route labels:** `http_request_method` (`"GET"`, `"POST"`), `http_route`, `url_path`, `server_port`.

### 4.2. gRPC Server Metrics (`rpc_server_call_duration_seconds_*`)

Verbatim sample lines from `curl /metrics`:

```prometheus
rpc_server_call_duration_seconds_count{error_type="",instance="6511ae740354:2175",job="server",rpc_method="hipstershop.ProductCatalogService/GetProduct",rpc_response_status_code="OK",rpc_system_name="grpc",server_address="server",server_port="3550",service_name="server",service_namespace=""} 6
rpc_server_call_duration_seconds_count{error_type="",instance="6511ae740354:2175",job="server",rpc_method="hipstershop.ProductCatalogService/GetProduct",rpc_response_status_code="NOT_FOUND",rpc_system_name="grpc",server_address="server",server_port="3550",service_name="server",service_namespace=""} 6
rpc_server_call_duration_seconds_count{error_type="UNIMPLEMENTED",instance="6511ae740354:2175",job="server",rpc_method="hipstershop.CartService/GetCart",rpc_response_status_code="UNIMPLEMENTED",rpc_system_name="grpc",server_address="server",server_port="3550",service_name="server",service_namespace=""} 6
rpc_server_call_duration_seconds_count{error_type="",instance="6511ae740354:2245",job="grpc-currency-service",rpc_method="hipstershop.CurrencyService/GetSupportedCurrencies",rpc_response_status_code="OK",rpc_system_name="grpc",server_address="grpc-currency-service",server_port="7000",service_name="grpc-currency-service",service_namespace=""} 1
```

- **Status code label:** `rpc_response_status_code` — uses **canonical gRPC status strings** (`"OK"`, `"NOT_FOUND"`, `"UNIMPLEMENTED"`, `"UNKNOWN"`, `"UNAVAILABLE"`, `"DEADLINE_EXCEEDED"`, `"INTERNAL"`, ...), **not** numeric `"0"`. Non-success gRPC calls match `rpc_response_status_code!="OK"`.
- **RPC metadata labels:** `rpc_system_name="grpc"`, `rpc_method` (e.g. `"hipstershop.ProductCatalogService/GetProduct"`), `server_port`.

### 4.3. Kubernetes Metadata Labels (`attributes.kubernetes.enable: true`)

When Beyla runs in Kubernetes with `attributes.kubernetes.enable: true` and RBAC enabled (`monitoring/helm-values/beyla-values.yaml`):

| Prometheus Label | Meaning | Important Note |
| --- | --- | --- |
| `k8s_namespace_name` | Workload Pod's Kubernetes namespace (e.g. `"microservices-dev"`) | Filter workloads by **`k8s_namespace_name="microservices-dev"`**, **not** `namespace="microservices-dev"` (Prometheus sets `namespace="monitoring"` from the Beyla `ServiceMonitor`). |
| `k8s_deployment_name` | Workload Pod's owning Kubernetes Deployment (e.g. `"frontend"`, `"payment-service"`, `"cart-service"`) | Always use `k8s_deployment_name` to group by Online Boutique Deployment name (`service_name` may default to binary/package names like `"server"` or `"grpc-currency-service"`). |
| `k8s_pod_name` | Workload Pod name | Multiple replicas on the same or different nodes share `k8s_deployment_name` and are summed via `sum by (k8s_deployment_name, ...)`. |

---

## 5. Online Boutique Coverage & Fallback Assessment

1. **Protocol & Language Coverage:**
   - **Go (`frontend`, `checkout-service`, `product-catalog-service`, `shipping-service`):** Instrumented via Go runtime/gRPC eBPF uprobes (`type=go`). Verified both HTTP (`frontend :8080`) and gRPC (`product-catalog-service :3550`).
   - **Node.js (`payment-service`, `currency-service`), Python (`email-service`, `recommendation-service`), C# (`cart-service`), Java (`ad-service`):** Plaintext in-cluster HTTP/2 (`h2c`) gRPC traffic is captured by Beyla's generic Linux kernel socket/HTTP2 eBPF tracer (`component=generic.Tracer`). Verified on `currency-service` (`@grpc/grpc-js :7000`).
   - **Redis (`redis-cart :6379`):** Uses RESP over TCP (not HTTP/gRPC), so Beyla does not emit `rpc_server_call_duration_seconds` for `redis-cart` itself. Redis slowdowns surface directly as elevated `rpc_server_call_duration_seconds` on `cart-service` (and `http_server_request_duration_seconds` on `frontend`) alongside `redis-cart_cpu` / `redis-cart_mem` from cAdvisor.
2. **Kernel & Fallback Plan (if eBPF fails on a cluster node):**
   - Amazon EKS Managed Node Groups in this repo run **Amazon Linux 2023 (`AL2023_x86_64_STANDARD`, Linux kernel 6.1 with BTF enabled)**, which satisfies Beyla's eBPF requirements (`>= 5.8` with BTF and `privileged: true`).
   - If a target Kubernetes environment blocks `privileged` DaemonSets or lacks BTF/eBPF support, the recommended zero-code fallback is **Linkerd** (lightweight Rust proxy injecting `response_latency_ms_bucket` and `request_total` per Deployment without application changes) rather than per-service OpenTelemetry SDK code edits across 5 languages.
