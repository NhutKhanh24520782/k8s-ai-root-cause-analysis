# kubernetes/

Kustomize manifests for deploying Online Boutique microservices, `redis-cart`, and `rca-api` across
three isolated environments (`microservices-dev`, `microservices-staging`, `microservices-prod`).

## Directory Structure

```text
kubernetes/
├── base/                         # Shared Deployments & Services (11 Online Boutique apps + redis-cart + rca-api)
│   ├── ad-service/
│   ├── cart-service/
│   ├── checkout-service/
│   ├── currency-service/
│   ├── email-service/
│   ├── frontend/
│   ├── load-generator/
│   ├── payment-service/
│   ├── product-catalog-service/
│   ├── rca-api/
│   ├── recommendation-service/
│   ├── redis-cart/
│   ├── shipping-service/
│   └── kustomization.yaml
├── overlays/                     # Per-environment namespace, ECR image tags & replica patches
│   ├── dev/kustomization.yaml    # namespace: microservices-dev
│   ├── staging/kustomization.yaml# namespace: microservices-staging
│   └── prod/kustomization.yaml   # namespace: microservices-prod
└── namespaces/                   # Optional standalone namespace manifests & docs
```

## Secrets Prerequisite

Never commit plaintext secrets to Git. Before deploying `rca-api` in an environment, create the
`slack-webhook-secret` Secret in the target namespace:

```bash
kubectl create namespace microservices-dev --dry-run=client -o yaml | kubectl apply -f -

kubectl create secret generic slack-webhook-secret \
  --namespace microservices-dev \
  --from-file=webhook_url="<PATH_TO_PRIVATE_SLACK_WEBHOOK_FILE>" \
  --dry-run=client -o yaml | kubectl apply -f -
```

## Deploy

### Option A — GitOps via ArgoCD (recommended)

```bash
kubectl apply -f argocd/apps/app-of-apps.yaml
kubectl get applications -n argocd
```

### Option B — Direct Kustomize apply

```bash
kubectl apply -k kubernetes/overlays/dev
kubectl get pods,svc -n microservices-dev
kubectl rollout status deployment/rca-api -n microservices-dev --timeout=120s
```
