# Voting App: Flask + Redis on Kubernetes

A small poll app ("Best cloud provider?") used to practise the full DevOps path end to end: containerise it, test it in CI, publish versioned images, and run it on Kubernetes with persistent storage, secrets, HTTPS and zero-downtime releases.

The app code is intentionally simple. The point of this repo is everything around it.

Use the Dark mode button to switch themes; your choice is saved in your browser.

## Architecture

```
                 https://voting.local
                         │
                ┌────────▼────────┐
                │  Ingress (nginx) │  TLS termination, HTTP → HTTPS redirect,
                │  voting-tls cert │  routes by hostname
                └────────┬────────┘
                         │
                ┌────────▼────────┐
                │ voting-app Svc   │  ClusterIP (internal only)
                └───┬─────────┬───┘
                    │         │
             ┌──────▼──┐ ┌────▼─────┐
             │ web pod │ │ web pod  │  2 replicas, image from GHCR (pinned version)
             └──────┬──┘ └────┬─────┘  readiness probe: GET /health
                    └────┬────┘
                ┌────────▼────────┐
                │   redis Svc      │  ClusterIP (internal only)
                └────────┬────────┘
                ┌────────▼────────┐
                │   redis pod      │  password from a Secret, AOF persistence
                │   PVC: 1Gi /data │  votes survive pod restarts
                └─────────────────┘
```

## Tech stack

| Area | Tool |
|---|---|
| App | Python 3.12, Flask, Redis |
| Container | Docker (non-root user, layer-cached build) |
| Local testing | Docker Compose with healthchecks |
| CI/CD | GitHub Actions |
| Registry | GitHub Container Registry (GHCR) |
| Orchestration | Kubernetes (minikube) |
| Ingress / TLS | ingress-nginx, self-signed certificate |

## Repo layout

```
app.py                      Flask app: /, /vote, /results, /health
requirements.txt            pinned dependencies
Dockerfile                  python:3.12-alpine, runs as user "app"
docker-compose.yml          local stack: web + redis (healthcheck, volume)
.github/workflows/ci.yml    test → build → push to GHCR
k8s/
  redis.yaml                PVC + Deployment (Recreate) + ClusterIP Service
  voting-app.yaml           Deployment (2 replicas) + ClusterIP Service
  voting-app-config.yaml    ConfigMap (REDIS_HOST)
  ingress.yaml              Ingress for voting.local with TLS
```

## Configuration

| Variable | Where it comes from | Purpose |
|---|---|---|
| `REDIS_HOST` | ConfigMap `voting-app-config` | Redis Service name |
| `REDIS_PASSWORD` | Secret `redis-secret` (key `password`) | Redis auth (both pods read it) |
| `APP_RELEASE` | baked into the image at build time | version shown on the page |
| `POLL_QUESTION`, `POLL_OPTIONS` | optional env vars | override the poll |

No passwords or private keys are stored in this repo.

Redis connection and socket operations time out after two seconds, with no automatic retries. If Redis fails, voting and results return a 503 message. A timed-out vote may still have been recorded, so check the results before voting again.

## CI/CD pipeline

Every push and pull request to `main`:

1. Start the full stack with `docker compose up -d --wait`
2. Smoke test `/health` (with retries)
3. Cast a vote, then check `/results` shows it
4. Print logs on failure, always tear down
5. Build the image, and push to GHCR (push events only; pull requests are tested but never published)

### Versioning

Versions come from Git tags, so one decision drives both the image tag and the version shown in the app:

| You push | Image tags | App shows |
|---|---|---|
| a commit to `main` | `dev`, `latest` | `release dev` |
| tag `v2.0` | `2.0`, `latest` | `release 2.0` |

Release flow: push → wait for green CI → `git tag -a v2.0 -m "..."` → `git push origin v2.0`.

## Run locally (Docker Compose)

```bash
docker compose up -d --wait
curl localhost:8000/health
# open http://localhost:8000
docker compose down
```

## Deploy to Kubernetes (minikube)

```bash
minikube start
minikube addons enable ingress

# 1. Redis password (created by command, never committed)
kubectl create secret generic redis-secret --from-literal=password="$(openssl rand -base64 24)"

# 2. TLS certificate for voting.local (certs/ is gitignored)
mkdir -p certs
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout certs/voting.key -out certs/voting.crt -subj "/CN=voting.local"
kubectl create secret tls voting-tls --cert=certs/voting.crt --key=certs/voting.key

# 3. Deploy
kubectl apply -f k8s/
kubectl get pods -w

# 4. Reach it (WSL + minikube docker driver)
echo "127.0.0.1 voting.local" | sudo tee -a /etc/hosts
kubectl port-forward -n ingress-nginx svc/ingress-nginx-controller 8080:80 8443:443
curl -k https://voting.local:8443/results
```

### Release and rollback

```bash
# release: change the image tag in k8s/voting-app.yaml, then
kubectl apply -f k8s/voting-app.yaml
kubectl rollout status deploy/voting-app

# bad release? roll back
kubectl rollout history deploy/voting-app
kubectl rollout undo deploy/voting-app
```

The rolling update only removes an old pod once a new one passes its readiness probe. A broken release (e.g. a missing image) gets stuck in `ImagePullBackOff` while the old pods keep serving traffic, so the site stays up until you roll back.

## What was tested

- Votes survive deleting the Redis pod (PVC + `strategy: Recreate`)
- `redis-cli ping` without the password returns `NOAUTH`
- The Ingress serves `CN=voting.local` and redirects HTTP → HTTPS (308)
- The app Service is ClusterIP, so the Ingress is the only way in
- v1.0 → v2.0 rolling update with no downtime
- Deploying a non-existent `9.9` image: old pods stayed up, recovered with `rollout undo`

## Troubleshooting (things I actually hit)

| Symptom | Cause | Fix |
|---|---|---|
| Image tagged with a long SHA instead of a version | Workflow edits weren't saved before committing | Save, check with `git diff`, re-commit; turn on Auto Save |
| Redis pod stuck at `0/1 Running` | Readiness probe `redis-cli ping` has no password | `sh -c 'redis-cli -a "$REDIS_PASSWORD" ping'` (`$(VAR)` isn't expanded in probes) |
| `nodePort: provided port is already allocated` | An old project still used port 30081 and the same resource names | Delete the old app, or use a namespace per app |
| Ingress serves "Kubernetes Ingress Controller Fake Certificate" | `secretName` didn't match the TLS Secret's name | Fix the name; check with `kubectl describe ingress` |
| `curl` to voting.local returns nothing | The port-forward had been stopped | Run it in its own terminal and leave it |
| Old pods show `Error` when replaced | Python as PID 1 ignores SIGTERM, so it gets killed after 30s | Known issue; fix by running under gunicorn |
| minikube can't pull images (`x509`) | Corporate SSL inspection (Zscaler) | Add the root CA to `~/.minikube/certs/` and start with `--embed-certs` |

## Known limitations / next steps

- Flask development server: switch to gunicorn for proper SIGTERM handling and concurrency
- Self-signed certificate: use cert-manager + Let's Encrypt with real DNS
- Secrets created by hand: move to Sealed Secrets or External Secrets (AWS Secrets Manager)
- Deploys are manual `kubectl apply`: add a CD step or GitOps (Argo CD)
- Single Redis instance: no replication or backups
- Next: run the same design on AWS (Terraform, ECR, EKS or ECS/Fargate, ALB, OIDC from GitHub Actions)