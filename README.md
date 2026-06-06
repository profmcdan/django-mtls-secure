# Bidirectional Secure Inter-Service Communication (Django Services)

This repository implements a zero-trust, peer-to-peer secure communication architecture between two Django REST API services using **IP Whitelisting**, **HMAC Request Signing**, and **Mutual TLS (mTLS)**.

## Security Architecture

Both services act as clients and servers, terminated by local Nginx ingress proxies:

```
┌─────────────────────────────────┐                 ┌─────────────────────────────────┐
│        Django Service 1         │                 │        Django Service 2         │
│         Client & Server         │                 │         Server & Client         │
└──────┬───────────────────▲──────┘                 └──────┬───────────────────▲──────┘
       │ (Flow A Outgoing) │ (Flow B Incoming)             │ (Flow B Outgoing) │ (Flow A Incoming)
       │ Signs with HMAC   │ Validates HMAC                │ Signs with HMAC   │ Validates HMAC
       │ Attaches Cert     │ Validates mTLS/IP             │ Attaches Cert     │ Validates mTLS/IP
       ▼                   │                               ▼                   │
┌──────────────────────────┴──────┐                 ┌──────────────────────────┴──────┐
│  Service 1 Nginx Proxy (9443)   │                 │  Service 2 Nginx Proxy (8443)   │
│   (Enforces mTLS against CA)    │                 │   (Enforces mTLS against CA)    │
└──────────────────────────▲──────┘                 └──────────────────────────▲──────┘
                           │ (Flow B HTTPS Call)                               │ (Flow A HTTPS Call)
                           └─────────────────[Docker Network]──────────────────┘
```

### Flow A (Service 1 calling Service 2)
1. **Service 1 (Client)** makes an HTTPS call to `https://service2-nginx:8443/api/v1/verify-token/` presenting `service1_client.crt` and signing the payload with the shared HMAC key.
2. **Service 2 Nginx Proxy** validates the certificate against `ca.crt`, terminates SSL, and forwards the request to Django with `X-SSL-Client-Verify: SUCCESS` and `X-SSL-Client-DN: CN=service1-client`.
3. **Service 2 Django** verifies that the source IP matches the whitelist, the client cert DN is exactly `CN=service1-client`, and the HMAC signature matches.

### Flow B (Service 2 calling Service 1)
1. **Service 2 (Client)** makes an HTTPS call to `https://service1-nginx:9443/api/v1/notification/webhook/` presenting `service2_client.crt` and signing the payload with the shared HMAC key.
2. **Service 1 Nginx Proxy** validates the certificate against `ca.crt`, terminates SSL, and forwards the request to Django with `X-SSL-Client-Verify: SUCCESS` and `X-SSL-Client-DN: CN=service2-client`.
3. **Service 1 Django** verifies that the source IP matches the whitelist, the client cert DN is exactly `CN=service2-client`, and the HMAC signature matches.

---

## Directory Structure

```
├── README.md               # Architecture and setup guide (This file)
├── docker-compose.yml      # Orchestrates all services
├── test_connection.py      # Verification test suite for Flow A and Flow B
├── certs/
│   └── generate_certs.sh   # Generates CA, client, and server certs
├── service1/               # Service 1 (Client & Server)
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── .env
│   ├── nginx.conf          # Nginx configurations for Service 1 mTLS
│   ├── manage.py
│   ├── service1_proj/      # Django Settings & routing
│   └── core/               # Inbound/Outgoing security handlers
└── service2/               # Service 2 (Server & Client)
    ├── Dockerfile
    ├── requirements.txt
    ├── .env
    ├── nginx.conf          # Nginx configurations for Service 2 mTLS
    ├── manage.py
    ├── service2_proj/      # Django Settings & routing
    └── core/               # Inbound/Outgoing security handlers
```

---

## Quick Start & Setup

### 1. Generate Certificates
Run the certificate generator script to create a custom local Certificate Authority and distinct client/server certificates for both services:
```bash
./certs/generate_certs.sh
```

### 2. Launch the Containers
Bring up the entire stack using:
```bash
docker compose up --build -d
```
This launches:
- **Service 1**: Running Django at `http://localhost:8001` (Direct bypass test port)
- **Service 1 Nginx Ingress**: Running HTTPS on port `9443`
- **Service 2**: Running Django at `http://localhost:8002` (Direct bypass test port)
- **Service 2 Nginx Ingress**: Running HTTPS on port `8443`

---

## Verification and Testing

### Method A: Automated Test Suite (Recommended)
Verify both Flow A and Flow B security constraints from outside the containers:
```bash
# Make sure you have python 'requests' installed
uv run --with requests test_connection.py
```

It validates 10 scenarios (5 for each flow):
1. **Valid Secure Request**: Passes with correct cert, HMAC, and whitelisted IP (`200 OK`).
2. **Missing Client Certificate**: Rejected by Nginx (`400 Bad Request` / Connection Closed).
3. **Bad HMAC Signature**: Rejected by Django (`403 Forbidden`).
4. **Expired Timestamp (Replay Attack)**: Rejected by Django (`403 Forbidden`).
5. **Direct Access Bypass**: Calling Gunicorn directly on ports 8001/8002 is rejected by Django (`403 Forbidden` due to missing mTLS headers).

### Method B: Cross-Service API Triggers
You can trigger the HTTP calls across the internal docker network.

#### Trigger Flow A (S1 -> S2):
Call Service 1's trigger view, which will securely invoke Service 2:
```bash
curl -X POST http://localhost:8001/api/v1/trigger-verification/ \
     -H "Content-Type: application/json" \
     -d '{"token": "demo-token-12345"}'
```
**Expected Response**:
`{"status":"triggered","service2_status_code":200,"service2_response":{"status":"verified",...}}`

#### Trigger Flow B (S2 -> S1):
Call Service 2's trigger view, which will securely invoke Service 1:
```bash
curl -X POST http://localhost:8002/api/v1/trigger-webhook/ \
     -H "Content-Type: application/json" \
     -d '{"event": "invoice.paid", "data": {"amount": 500}}'
```
**Expected Response**:
`{"status":"triggered","service1_status_code":200,"service1_response":{"status":"received",...}}`
