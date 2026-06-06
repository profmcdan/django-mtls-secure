# Secure Microservices System Architecture

This documentation describes the zero-trust system architecture of the User and Wallet microservices.

## Architecture & Integration Diagram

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

## Service Components

### 1. User API Service (`user-api`)
- **Django webapp**: Manages user profiles.
- **Postgres Database**: Storage for user records.
- **Redis**: Serves as the Celery message broker.
- **Celery Worker**: Dispatches async requests to the Wallet API to create wallets upon registration.
- **Nginx Ingress**: Exposes HTTPS port `9443` enforcing mTLS client verification.

### 2. Wallet API Service (`wallet-api`)
- **Django webapp**: Handles wallet creation and transactional ledger accounting.
- **Postgres Database**: Stores wallet balances and ledger transactions.
- **Redis**: Serves as the Celery message broker.
- **Celery Worker**: Dispatches transactional webhooks back to the User API.
- **Nginx Ingress**: Exposes HTTPS port `8443` enforcing mTLS client verification.

---

## Database Schema & Ledger Design

### User Database (`user_db`)
#### `core_user` Table:
- `id` (INT, Primary Key)
- `username` (VARCHAR)
- `email` (VARCHAR)
- `password` (VARCHAR)
- `last_transaction_date` (DATETIME, Nullable) - Updated asynchronously on webhook delivery.

### Wallet Database (`wallet_db`)
#### `core_wallet` Table:
- `id` (INT, Primary Key)
- `user_id` (INT) - References remote User record.
- `account_number` (VARCHAR, Unique) - 10-digit unique generated number starting with `10`.
- `balance` (DECIMAL(15, 2)) - Wallet ledger balance.

#### `core_transaction` Table:
- `id` (INT, Primary Key)
- `wallet_id` (INT, Foreign Key referencing `core_wallet`)
- `type` (VARCHAR: `CREDIT` or `DEBIT`)
- `amount` (DECIMAL(15, 2))
- `reference` (VARCHAR, Unique) - Transaction idempotency reference.
- `created_at` (DATETIME)
