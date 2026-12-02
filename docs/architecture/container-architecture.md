# C4 Level 2 — Container Architecture

## Runtime Topology

FinGuard AI is deployed as a **modular monolith** with explicit asynchronous workers rather than premature microservices. Both local development (`compose.yaml`) and the AWS EC2 sandbox run the exact same containerized architecture behind an Nginx reverse proxy.

```mermaid
flowchart LR
    Browser["React 19 + TypeScript SPA\n(Browser)"]
    APIClient["External Sandbox API Client\n& Paystack Test Webhooks"]

    subgraph Edge["Edge Reverse Proxy"]
        Nginx["Nginx Reverse Proxy\n(:8088 local / :443 AWS)"]
    end

    subgraph FrontendTier["Frontend Container"]
        SPA["finguard-ai-frontend\n(Vite Static Bundle on Nginx :8080)"]
    end

    subgraph BackendTier["Backend Modular Monolith Containers (Python 3.13)"]
        API["FastAPI + Uvicorn API\n(:8000 internal)"]
        Outbox["Transactional Outbox Publisher\n(Polls outbox_events -> RabbitMQ)"]
        Worker["Celery Worker\n(8 Dedicated Queues)"]
        Beat["Celery Beat\n(Scheduled Drift & Maintenance)"]
    end

    subgraph DataTier["Internal Data & Broker Tier (No Public Ports)"]
        MySQL[("MySQL 8.4 LTS\nfinguard_ai_db\n52 Domain Tables")]
        Redis[("Redis 7.4\nVelocity Counters, Cache & Sessions")]
        RabbitMQ[("RabbitMQ 3.13\nTopic Exchange + DLX")]
        Storage[("Object Storage\nLocal Volume / Private S3")]
    end

    subgraph SupportTier["Identity, ML Tracking & Observability"]
        Keycloak["Keycloak 26 / Amazon Cognito\n(OIDC + PKCE)"]
        MLflow["MLflow Tracking Server\n(SQLite Backend)"]
        Prom["Prometheus + Grafana\n(Metrics & Dashboards)"]
        Mailpit["Mailpit SMTP\n(Sandbox Email Capture)"]
    end

    Browser --> Nginx
    APIClient --> Nginx
    Nginx -->|"/"| SPA
    Nginx -->|"/api/*, /docs"| API

    API --> MySQL
    API --> Redis
    API --> Storage
    API --> Keycloak

    Outbox --> MySQL
    Outbox --> RabbitMQ
    Worker --> RabbitMQ
    Worker --> MySQL
    Worker --> Redis
    Worker --> Mailpit
    Beat --> RabbitMQ

    API --> MLflow
    Prom -->|"/metrics"| API
```

## Service Inventory & Port Discipline

| Container | Image / Build | Internal Port | Host Exposure (Canonical `compose.yaml`) | Responsibility |
|---|---|---|---|---|
| `nginx` | `nginx:1.27.4-alpine` | 80 | `127.0.0.1:8088` (local) / `:443` (AWS) | Single HTTP/HTTPS entry point, security headers, API/SPA routing |
| `finguard-frontend` | `finguard-ai-frontend` | 8080 | Internal only | Serves built React 19 static assets (non-root) |
| `finguard-backend` | `finguard-ai-backend` | 8000 | `127.0.0.1:8000` (local dev) | FastAPI REST API, synchronous hybrid fraud scoring, Prometheus `/metrics` |
| `finguard-migrations` | `finguard-ai-backend` | — | One-shot | Runs `alembic upgrade head` prior to API startup |
| `finguard-outbox` | `finguard-ai-backend` | — | None | Reliable transactional outbox relay (`outbox_events` → RabbitMQ) |
| `finguard-worker` | `finguard-ai-backend` | — | None | Celery consumer across 8 queues with idempotent `processed_events` guard |
| `finguard-beat` | `finguard-ai-backend` | — | None | Scheduled drift checks, session cleanup, outbox retries |
| `mysql` | `mysql:8.4.4` | 3306 | **Internal only** (optional loopback `3307` in dev override) | Authoritative transactional & audit system of record |
| `redis` | `redis:7.4.2-alpine` | 6379 | **Internal only** (optional loopback `6380` in dev override) | Sliding-window velocity counters, rule cache, rate limiting, sessions |
| `rabbitmq` | `rabbitmq:3.13.7-management-alpine` | 5672 / 15672 | **Internal only** (optional loopback `5673` in dev override) | Durable AMQP broker with dead-letter queues |
| `keycloak` | `quay.io/keycloak/keycloak:26.1.4` | 8080 | `127.0.0.1:8180` | Local OIDC+PKCE identity provider (`finguard` realm) |
| `mailpit` | `axllent/mailpit:v1.21.8` | 1025 / 8025 | `127.0.0.1:8026` | Local SMTP capture UI for alert notifications |
| `mlflow` | `finguard-ai-backend` | 5000 | `127.0.0.1:5000` | MLflow 3.18 experiment and model registry UI |
| `prometheus` | `prom/prometheus:v3.2.1` | 9090 | `127.0.0.1:9090` | Scrapes `/metrics` every 15s |
| `grafana` | `grafana/grafana:11.5.2` | 3000 | `127.0.0.1:3001` | Provisioned FinGuard operational dashboards |
