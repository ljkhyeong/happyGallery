#!/bin/bash
set -euo pipefail
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
INSTALL_K3S_SKIP_DOWNLOAD=true INSTALL_K3S_EXEC=server sh ./install.sh
kube() { /usr/local/bin/k3s kubectl "$@"; }
# API 시작 직후에는 노드와 기본 Traefik Deployment가 아직 없을 수 있다.
for ((i=0; i<90; i++)); do
  if kube get deployment/traefik -n kube-system --request-timeout=5s >/dev/null 2>&1; then break; fi
  sleep 3
done
kube -n kube-system get deployment/traefik
kube wait --for=condition=Ready node --all --timeout=5m
sh deploy/k3s/scripts/bootstrap-cluster.sh cert-manager.yaml
kube create namespace argocd --dry-run=client -o yaml | kube apply -f -
kube apply --server-side -n argocd -f argocd.yaml
for component in deployment/argocd-repo-server deployment/argocd-server statefulset/argocd-application-controller; do
  kube -n argocd rollout status "$component" --timeout=5m
done
