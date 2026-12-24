# kubernetes/namespaces/

> **Status:** ✅ `namespaces.yaml` implemented — Step A1.3

---

## Purpose

This directory contains the Kubernetes `Namespace` manifests that create the logical isolation boundaries for all workloads in the AI Root Cause Analysis project.

Namespaces allow:
- **Workload isolation** — pods in different namespaces cannot accidentally communicate unless explicitly allowed.
- **RBAC scoping** — `Role` and `RoleBinding` objects are namespace-scoped, enabling fine-grained access control per team/component.
- **Resource quota** — `LimitRange` and `ResourceQuota` can be applied per namespace to prevent any one group of pods from starving others (future phase).

---

## Namespaces Created

| Namespace | Workloads | Purpose |
|-----------|-----------|---------|
| `microservices-dev` | Dev workloads, including RCA API | Development application workloads |
| `microservices-staging` | Staging workloads, including RCA API | Staging application workloads |
| `microservices-prod` | Production workloads, including RCA API | Production application workloads |
| `monitoring` | Prometheus, Grafana, Alertmanager | Hosts the observability stack (deployed via `kube-prometheus-stack` Helm chart) |

---

## Namespace Management

The Kustomize overlays set workload namespaces to `microservices-dev`,
`microservices-staging`, and `microservices-prod`. Create each namespace before
applying its overlay. The monitoring namespace is created by the Helm deployment.

---

## Apply

```bash
# Create workload namespaces used by the overlays
kubectl create namespace microservices-dev --dry-run=client -o yaml | kubectl apply -f -
kubectl create namespace microservices-staging --dry-run=client -o yaml | kubectl apply -f -
kubectl create namespace microservices-prod --dry-run=client -o yaml | kubectl apply -f -

# Verify namespaces exist
kubectl get namespaces

# Inspect a specific namespace
kubectl describe namespace monitoring
kubectl describe namespace microservices-dev
kubectl describe namespace microservices-staging
kubectl describe namespace microservices-prod
```

Expected namespaces:

```
NAME                 STATUS   AGE
microservices-dev    Active   Xs
microservices-staging Active   Xs
microservices-prod   Active   Xs
monitoring           Active   Xs
```

---

## Labels & Annotations

Workload namespace is selected by the Kustomize overlay:

| Key | Value | Reason |
|-----|-------|--------|
| Overlay | Namespace |
|---------|-----------|
| `kubernetes/overlays/dev` | `microservices-dev` |
| `kubernetes/overlays/staging` | `microservices-staging` |
| `kubernetes/overlays/prod` | `microservices-prod` |

---

## RBAC (Future — Step A1.3 continuation)

Namespace-scoped `Role` and `RoleBinding` objects will be added in subsequent steps. Planned bindings:

| Namespace | Role | Bound To |
|-----------|------|----------|
| `microservices-dev` | `deploy-role` | Jenkins service account |
| `monitoring` | `view` (built-in) | Read-only observability access |
| `microservices-staging` | `deploy-role` | Jenkins service account |
| `microservices-prod` | `deploy-role` | Jenkins service account |

---

## Prerequisites

- EKS cluster must be running and `kubectl` must be configured with the correct context:

```bash
# Verify cluster connection and node health
kubectl get nodes

# Verify current context
kubectl config current-context
```

Both cluster nodes should show `Ready` status before applying manifests.
