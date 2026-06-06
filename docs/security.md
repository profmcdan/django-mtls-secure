# Microservice Security Design

This document details the multi-layered security framework protecting communications between the User API and Wallet API services.

---

## 1. Network Layer: IP Whitelisting

Both services enforce IP whitelisting using Nginx and Django settings:
- **X-Real-IP Trust**: In standard web setups, attackers can spoof IP headers like `X-Forwarded-For`. We secure this by configuring Nginx to override the `X-Real-IP` header using the TCP socket IP (`$remote_addr`). Django then reads `HTTP_X_REAL_IP`, guaranteeing IP authenticity.
- **CIDR Parsing**: Whitelists are configured via environment variables (e.g. `ALLOWED_IP_WHITELIST=172.16.0.0/12,10.0.0.0/8`). Django's permission class parses these subnets dynamically using the python `ipaddress` library.

---

## 2. Transport Layer: Mutual TLS (mTLS)

mTLS guarantees peer identity verification using TLS certificates:
1. **Nginx Terminated**: Nginx acts as the ingress controller. It requires client certificate validation using `ssl_verify_client on;` backed by a shared Certificate Authority (`ca.crt`).
2. **Subject DN Validation**: After verifying the certificate, Nginx forwards the Distinguished Name (DN) to Django via `X-SSL-Client-DN`. 
3. **Explicit Verification**: Inside Django, the custom permission checks that:
   - Verification status is exactly `SUCCESS`.
   - The Subject DN matches the expected service DN (e.g., `CN=user-api-client` for incoming calls to Wallet API).

---

## 3. Application Layer: HMAC Request Signing

HMAC guarantees payload integrity and authenticates the message source:
- **Shared Secret Key**: Both services share a secret key (`HMAC_SHARED_SECRET`) that is never sent over the network.
- **Payload Signature**: The signature is generated using HMAC-SHA256:
  `HMAC-SHA256(secret, timestamp + "\n" + method + "\n" + path + "\n" + body)`
- **Timing Attack Defense**: We compare the computed signature against the header signature using python's `hmac.compare_digest()`, providing constant-time evaluation to protect against timing-side-channel attacks.
- **Replay Protection**: The receiver checks if the timestamp header is older than 5 minutes (300 seconds). Requests with expired timestamps are discarded to prevent replay attacks.

---

## 4. Concurrency & Integrity: Atomic Ledger Updates

To prevent concurrent race conditions (e.g. double debiting or balance drift during multiple simultaneous API hits):
- **Database Row Locking**: When executing a debit or credit, Django opens a database transaction block (`transaction.atomic()`) and locks the target wallet row using `.select_for_update()`.
- **Query Structure**: This executes a SQL query equivalent to `SELECT ... FOR UPDATE`, forcing concurrent database processes to queue up until the lock is released.
- **Double Spend Protection**: Balance validations are conducted *inside* this row-locked session, assuring that no transaction executes on stale data.
