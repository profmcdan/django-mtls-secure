# Bidirectional Django Microservices (User & Wallet) Setup

Build and secure two Django REST API microservices (`user-api` and `wallet-api`) from scratch using Postgres, Redis, Celery, and Nginx ingress proxies. Dependencies will be managed using the **uv** package manager (`pyproject.toml`). All inter-service communications are protected using IP whitelisting, mutual TLS (mTLS), and HMAC signature verification.

---

## Architectural Workflow

```mermaid
sequenceDiagram
    autonumber
    actor Client
    participant U_Web as User API Web
    participant U_Cel as User Celery Worker
    participant W_Nginx as Wallet Nginx (8443)
    participant W_Web as Wallet API Web
    participant W_Cel as Wallet Celery Worker
    participant U_Nginx as User Nginx (9443)

    Client->>U_Web: 1. POST /api/v1/users/register/
    Note over U_Web: Create User profile
    U_Web-->>Client: 201 Created (User details)
    U_Web->>U_Cel: Enqueue task: create_wallet(user_id)
    
    rect rgb(200, 220, 240)
        Note over U_Cel: Async mTLS/HMAC Outbound Call
        U_Cel->>W_Nginx: POST /api/v1/wallets/create/ (Client Cert, HMAC signed)
        W_Nginx->>W_Web: Forward with mTLS headers
        Note over W_Web: Validate IP, Cert, and HMAC
        W_Web->>W_Web: Create Wallet & Account No
        W_Web-->>U_Cel: 201 Created (Wallet details)
    end

    Client->>W_Web: 2. POST /api/v1/wallets/transaction/ (via Client/Frontend)
    Note over W_Web: atomic select_for_update()<br/>Credit/Debit wallet balance
    W_Web-->>Client: 200 OK (Transaction details)
    W_Web->>W_Cel: Enqueue task: send_webhook(user_id, tx_date)

    rect rgb(220, 240, 200)
        Note over W_Cel: Async mTLS/HMAC Outbound Webhook
        W_Cel->>U_Nginx: POST /api/v1/users/webhook/ (Client Cert, HMAC signed)
        U_Nginx->>U_Web: Forward with mTLS headers
        Note over U_Web: Validate IP, Cert, and HMAC
        U_Web->>U_Web: Update user's last_transaction_date
        U_Web-->>W_Cel: 200 OK
    end
```

---

## Proposed Changes

We will create the directory structure inside `user-api` and `wallet-api`.

### 1. Global Certificates Generation

We will update [generate_certs.sh](file:///Users/danielale/Documents/software-projects/secure-services/certs/generate_certs.sh) to issue SAN certificates for `user-api-nginx` and `wallet-api-nginx` and store them in the shared `certs` folder.

---

### 2. User API Service (`user-api`)

#### [NEW] [pyproject.toml](file:///Users/danielale/Documents/software-projects/secure-services/user-api/pyproject.toml)
- Declare project metadata and dependencies: `Django`, `djangorestframework`, `requests`, `python-dotenv`, `gunicorn`, `celery`, `redis`, `psycopg2-binary`.

#### [NEW] [Dockerfile](file:///Users/danielale/Documents/software-projects/secure-services/user-api/Dockerfile)
- Multi-stage Dockerfile using `uv` to install dependencies and run Gunicorn.

#### [NEW] [docker-compose.yml](file:///Users/danielale/Documents/software-projects/secure-services/user-api/docker-compose.yml)
- Sets up `db` (Postgres), `redis` (Celery broker), `web` (Django/Gunicorn), `celery_worker` (Celery tasks), and `nginx` (mTLS ingress proxy on port `9443`).
- Attaches all services to the external bridge network `secure_network`.

#### [NEW] [.env](file:///Users/danielale/Documents/software-projects/secure-services/user-api/.env)
- Database credentials, Redis URLs, HMAC shared secret, client cert paths, expected client cert DN (`CN=wallet-client`), and IP whitelists.

#### [NEW] [nginx.conf](file:///Users/danielale/Documents/software-projects/secure-services/user-api/nginx.conf)
- Listens on `9443 ssl`, enforces mTLS, and proxies requests to `web:8000`.

#### [NEW] [Models & Views](file:///Users/danielale/Documents/software-projects/secure-services/user-api/core/)
- **`core/models.py`**: Custom `User` model inheriting from `AbstractUser` with a `last_transaction_date` field.
- **`core/views.py`**:
  - `UserRegisterView`: Register a user, enqueues the Celery wallet creation task.
  - `UserListView`: Paginated list of users.
  - `UserWebhookView`: Secure webhook endpoint to update `last_transaction_date`.
- **`core/permissions.py`**: `SafeS1OrS2Permission` verification class (IP whitelisting, mTLS DN check, HMAC verification).
- **`core/tasks.py`**: Celery worker task `create_remote_wallet_task` that invokes `wallet-api` securely using `utils.py`.
- **`core/utils.py`**: Shared HMAC signer and HTTP client wrapper.

---

### 3. Wallet API Service (`wallet-api`)

#### [NEW] [pyproject.toml](file:///Users/danielale/Documents/software-projects/secure-services/wallet-api/pyproject.toml)
- Declare dependencies (same as `user-api`).

#### [NEW] [Dockerfile](file:///Users/danielale/Documents/software-projects/secure-services/wallet-api/Dockerfile)
- Multi-stage Dockerfile using `uv`.

#### [NEW] [docker-compose.yml](file:///Users/danielale/Documents/software-projects/secure-services/wallet-api/docker-compose.yml)
- Sets up `db` (Postgres), `redis` (Celery broker), `web` (Django/Gunicorn), `celery_worker`, and `nginx` (mTLS ingress proxy on port `8443`).
- Attaches to the external bridge network `secure_network`.

#### [NEW] [.env](file:///Users/danielale/Documents/software-projects/secure-services/wallet-api/.env)
- Configures database, Celery, HMAC shared secret, client certificate paths, expected client cert DN (`CN=user-client`), and IP whitelists.

#### [NEW] [nginx.conf](file:///Users/danielale/Documents/software-projects/secure-services/wallet-api/nginx.conf)
- Listens on `8443 ssl`, enforces mTLS, and proxies requests to `web:8000`.

#### [NEW] [Models & Views](file:///Users/danielale/Documents/software-projects/secure-services/wallet-api/core/)
- **`core/models.py`**:
  - `Wallet`: Fields `user_id` (integer referencing remote user), `account_number`, `balance`.
  - `Transaction`: Fields `wallet`, `type` (CREDIT/DEBIT), `amount`, `reference`, `created_at`.
- **`core/views.py`**:
  - `WalletCreateView`: Creates a wallet with a unique 10-digit account number. Protected by `SafeS1OrS2Permission`.
  - `TransactionView`: Credits/debits a wallet atomically (`select_for_update()`) and enqueues Celery task to send a webhook.
- **`core/permissions.py`**: `SafeS1OrS2Permission` validation.
- **`core/tasks.py`**: Celery task `send_transaction_webhook_task` that sends the secure webhook callback to `user-api`.
- **`core/utils.py`**: HMAC signature generator and requests wrapper.

---

### 4. Root Documentation & Scripts (`docs/`)

#### [NEW] [docs/README.md](file:///Users/danielale/Documents/software-projects/secure-services/docs/README.md)
- Complete guide on architecture, database schemes, transactional logic, and execution steps.

#### [NEW] [docs/security.md](file:///Users/danielale/Documents/software-projects/secure-services/docs/security.md)
- Explains mTLS handshake flow, HMAC signing formulas, replay protection, timing attack mitigation, and proxy IP validation.

#### [NEW] [docs/certificates.md](file:///Users/danielale/Documents/software-projects/secure-services/docs/certificates.md)
- Detailed instructions for generating development and production Certificates and CA authorities.

#### [NEW] [test_system.py](file:///Users/danielale/Documents/software-projects/secure-services/test_system.py)
- A master test script validating registration, paginated listing, wallet creation, wallet transactions, webhook notifications, and security bypass attempts.

---

## Verification Plan

### Automated Tests
- Run `test_system.py` verifying:
  - User registration -> confirms Celery triggers wallet creation.
  - Fetching user listing (pagination checks).
  - Executing transactions (credit/debit limits, atomic database locking).
  - Webhook callback execution -> checks if `last_transaction_date` is updated.
  - Security validation errors on invalid certs/signatures/IPs.

### Manual Verification
1. Run updated `./certs/generate_certs.sh`.
2. Start both microservices using:
   - `cd user-api && docker compose up -d`
   - `cd wallet-api && docker compose up -d`
3. Execute registration and transaction tests via `curl` and inspect Celery logs.
