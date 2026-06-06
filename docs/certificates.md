# Certificates Management Guide

This document describes how to generate and manage the SSL/TLS certificates used to secure communications between the services.

---

## 1. Development Environment Certs

In development, we use self-signed certificates and a custom Certificate Authority (CA). The [generate_certs.sh](file:///Users/danielale/Documents/software-projects/secure-services/certs/generate_certs.sh) script handles the bootstrap process:

```bash
# From the root directory, execute:
./certs/generate_certs.sh
```

### Generated Artifacts
- `ca.crt` / `ca.key`: Local Certificate Authority root certificate. This CA is used to sign all client and server certificates.
- `user_api_server.crt` / `user_api_server.key`: Server certificate for User Nginx (`user-api-nginx`). Configured with Subject Alternative Names (SANs) for `user-api-nginx` and `localhost`.
- `user_api_client.crt` / `user_api_client.key`: Client certificate presented by the User API Django container when calling Wallet API.
- `wallet_api_server.crt` / `wallet_api_server.key`: Server certificate for Wallet Nginx (`wallet-api-nginx`). Configured with SANs for `wallet-api-nginx` and `localhost`.
- `wallet_api_client.crt` / `wallet_api_client.key`: Client certificate presented by the Wallet API Django container when calling User API.

---

## 2. Production Environment Guidelines

Self-signed CAs are suitable for development, but production deployments require professional PKI (Public Key Infrastructure) standards:

### Key Storage & PKI Architecture
1. **Secret Managers / Vaults**: Never store private keys (`.key`) in the code repository or directly in Docker images. Inject them at runtime using secure key vaults (e.g. AWS Secrets Manager, HashiCorp Vault, Google Secret Manager).
2. **Private CA Hierarchy**:
   - Establish an isolated, air-gapped **Root CA** which signs an **Intermediate CA**.
   - Use the **Intermediate CA** to issue short-lived microservice certificates.
   - Tools like **HashiCorp Vault PKI secrets engine** can issue dynamic certificates on-the-fly for containers.

### Certificate Life-Cycle
- **Short Expirations**: Production certs should have short lifetimes (e.g., 30 to 90 days) to mitigate the impact of key compromise.
- **Automated Rotation**: Implement tools like `cert-manager` (in Kubernetes) or daemon scripts to automatically renew certificates before expiration.
- **Revocation Checking**:
   - Configure Nginx with **Certificate Revocation Lists (CRL)** (`ssl_crl` directive) or **OCSP Stapling** to immediately block compromised certificates.
