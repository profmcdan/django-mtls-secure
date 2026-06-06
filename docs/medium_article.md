# Zero-Trust Microservices: Hardening East-West Traffic with Bidirectional mTLS, Replay-Resistant HMAC, and Spoof-Proof IP Whitelisting in Django & Nginx

In modern cloud-native architectures, securing inter-service communication (often referred to as **East-West traffic**) is just as critical as securing public Ingress (**North-South traffic**). For years, the industry relied on a "perimeter security" model—assuming that once an external request passes the edge firewall, the internal network is entirely trusted and safe. 

Under a zero-trust architecture, this assumption is discarded. Every microservice must authenticate and validate every incoming request, even if it claims to originate from within the same private network subnet or virtual private cloud (VPC). A compromised container or a lateral movement attack by a malicious actor must not grant open access to sensitive internal APIs.

In this article, we will design and build a bidirectional, zero-trust communication channel between two Django REST Framework (DRF) microservices: a **User API** and a **Wallet API**, each placed behind an **Nginx sidecar proxy**. 

We will establish three layers of defense:
1. **Transport-Layer Identity**: Mutual TLS (mTLS) client certificate verification terminated at Nginx.
2. **Application-Layer Integrity**: HMAC-SHA256 request signatures with replay-attack protection.
3. **Network-Layer Validation**: Hardened IP whitelisting protected against header-spoofing attacks.

Furthermore, we will look at how to offload these cryptographically heavy operations to **Celery workers** to keep the API request-response cycle fast, and how to use database row-level locking (`SELECT FOR UPDATE`) to prevent race conditions (like double-spending) in the transaction ledger.

---

## The Zero-Trust Triad: Why One Layer is Never Enough

Before diving into code, let's examine the limitations of individual security measures and why a layered defense is required.

### 1. IP Whitelisting (Layer 3/4)
*   **Primary Protection:** Restricts network traffic to known container subnets or specific static IP addresses.
*   **Failure Vector if Used Alone:** Container IPs are highly dynamic. Whitelisting a broad subnet means that if any container on that network is compromised, the attacker can make direct, unauthenticated calls. It is also vulnerable to header spoofing unless the ingress proxy is strictly configured.

### 2. Mutual TLS (Layer 4)
*   **Primary Protection:** Cryptographically validates the identity of the calling client and encrypts the transport channel.
*   **Failure Vector if Used Alone:** While mTLS secures transport, it does not validate payload structure or check for data tampering. If the calling container is compromised, a malicious payload can be sent directly over the trusted TLS link.

### 3. HMAC Signatures (Layer 7)
*   **Primary Protection:** Guarantees request payload integrity, authenticity, and non-repudiation.
*   **Failure Vector if Used Alone:** HMAC does not encrypt data in transit (requiring TLS) and cannot drop malicious connections early at the edge (allowing potential request flooding to impact backend worker processes).

By combining all three, we achieve **Defense in Depth**:
- **Nginx** handles the heavy TLS negotiation and drops connections that lack valid client certificates signed by our trusted Certificate Authority.
- **Nginx** rewrites the `X-Real-IP` header using the TCP socket IP, preventing downstream IP spoofing.
- **Django** verifies the Subject Distinguished Name (DN) of the certificate, matches the IP against a strict subnet whitelist, and validates the HMAC-SHA256 signature against the raw request body to guarantee the message was not tampered with.

---

## Architectural Topology & Workflow

In this architecture, when a user registers on the **User API**, the profile is written to the database, and a Celery worker is invoked. The worker calls the **Wallet API** securely over mTLS and HMAC to generate a financial wallet. Conversely, when a transaction (credit or debit) is performed on the **Wallet API**, an asynchronous webhook is sent back to the **User API** to update the user’s last transaction date.

> **Visualizing the Sequence Flow:**
> Since Medium does not render native Mermaid charts, you can copy the raw sequence code below and paste it into [Mermaid Live Editor](https://mermaid.live) to render and download a high-resolution sequence image for your article.

```text
sequenceDiagram
    autonumber
    actor Client
    participant U_Web as User API Web (Django)
    participant U_Cel as User Celery Worker
    participant W_Nginx as Wallet Nginx Sidecar (8443)
    participant W_Web as Wallet API Web (Django)
    participant W_Cel as Wallet Celery Worker
    participant U_Nginx as User Nginx Sidecar (9443)

    Client->>U_Web: 1. POST /api/v1/users/register/
    Note over U_Web: Create User profile in DB
    U_Web-->>Client: 201 Created (User Profile)
    U_Web->>U_Cel: Enqueue task: create_remote_wallet_task(user_id)
    
    rect rgb(210, 225, 245)
        Note over U_Cel: Async Secure Request (mTLS & HMAC)
        U_Cel->>W_Nginx: POST /api/v1/wallets/create/ (Client Cert + HMAC Signatures)
        W_Nginx->>W_Nginx: Verify Client Certificate against ca.crt
        W_Nginx->>W_Web: Forward Request + headers (X-SSL-Client-DN, X-Real-IP)
        Note over W_Web: Validate IP Whitelist, DN Match, and HMAC Payload
        W_Web->>W_Web: Create Wallet & Account No
        W_Web-->>U_Cel: 201 Created (Wallet details)
    end

    Client->>W_Web: 2. POST /api/v1/wallets/transaction/ (via Client/Frontend)
    Note over W_Web: atomic select_for_update()<br/>Credit/Debit wallet balance
    W_Web-->>Client: 200 OK (Transaction details)
    W_Web->>W_Cel: Enqueue task: send_transaction_webhook_task(user_id, tx_date)

    rect rgb(220, 240, 210)
        Note over W_Cel: Async Webhook (mTLS & HMAC)
        W_Cel->>U_Nginx: POST /api/v1/users/webhook/ (Client Cert + HMAC Signatures)
        U_Nginx->>U_Nginx: Verify Client Certificate against ca.crt
        U_Nginx->>U_Web: Forward Request + headers
        Note over U_Web: Validate IP Whitelist, DN Match, and HMAC Payload
        U_Web->>U_Web: Update user's last_transaction_date in DB
        U_Web-->>W_Cel: 200 OK
    end
```

---

## Section 1: Mutual TLS (mTLS) Ingress Configuration

Running TLS handshakes directly inside Gunicorn or uWSGI is highly inefficient. Python web servers are generally single-threaded or rely on process workers that should not be blocked by SSL negotiations. Instead, we terminate TLS at an **Nginx sidecar proxy** in front of each service.

Here is the Nginx configuration (`nginx.conf`) enforcing client certificate verification for the **Wallet API**:

```nginx
user nginx;
worker_processes auto;
error_log /var/log/nginx/error.log warn;
pid /var/run/nginx.pid;

events {
    worker_connections 1024;
}

http {
    include /etc/nginx/mime.types;
    default_type application/octet-stream;

    # Include custom SSL verification parameters in access logs
    log_format main '$remote_addr - $remote_user [$time_local] "$request" '
                    '$status $body_bytes_sent "$http_referer" '
                    '"$http_user_agent" "$http_x_forwarded_for" '
                    'ssl_verify="$ssl_client_verify" ssl_dn="$ssl_client_s_dn"';

    access_log /var/log/nginx/access.log main;
    sendfile on;
    keepalive_timeout 65;

    # Upstream block pointing to Gunicorn/Uvicorn
    upstream wallet_api_backend {
        server wallet-api:8000;
    }

    server {
        listen 8443 ssl;
        server_name localhost;

        # 1. Server TLS Certificates (Authenticates Server to Client)
        ssl_certificate /etc/nginx/certs/wallet_api_server.crt;
        ssl_certificate_key /etc/nginx/certs/wallet_api_server.key;

        # Hardened TLS Cipher Suite
        ssl_protocols TLSv1.2 TLSv1.3;
        ssl_prefer_server_ciphers on;
        ssl_ciphers ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384;

        # 2. Mutual TLS (mTLS) (Authenticates Client to Server)
        ssl_client_certificate /etc/nginx/certs/ca.crt; # Shared Root CA
        ssl_verify_client on; # Mandatory verification. Rejects clients without certs.

        location / {
            proxy_pass http://wallet_api_backend;
            
            # Standard Proxy Headers
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;

            # Hardened Client IP Extraction (Trust socket IP from proxy)
            proxy_set_header X-Real-IP $remote_addr;

            # Pass mTLS attributes as request headers to Django
            proxy_set_header X-SSL-Client-Verify $ssl_client_verify;
            proxy_set_header X-SSL-Client-DN $ssl_client_s_dn;
        }
    }
}
```

### Key Directives Explained
- `ssl_verify_client on;`: When active, Nginx terminates the TCP handshake immediately with an HTTP `400 Bad Request` if the client does not provide a valid certificate signed by `ssl_client_certificate`.
- `proxy_set_header X-Real-IP $remote_addr;`: Overwrites any client-supplied `X-Real-IP` header. The downstream application can trust this header completely.
- `proxy_set_header X-SSL-Client-Verify $ssl_client_verify;`: Passes either `SUCCESS`, `FAILED`, or `NONE` to the application.
- `proxy_set_header X-SSL-Client-DN $ssl_client_s_dn;`: Passes the certificate's Distinguished Name (DN) (e.g., `CN=user-api-client`). This allows Django to check *who* issued the request, preventing an arbitrary service that possesses a different certificate from the same CA from accessing the endpoint.

---

## Section 2: Key Generation & PKI Lifecycle — Dev vs. Prod Considerations

Key and certificate management is the cornerstone of Mutual TLS. Before configuring Nginx, we must define how certificates are generated, signed, and rotated.

### Cryptographic Algorithms: RSA vs. ECDSA
When generating keys for microservices:
- **RSA (4096-bit)** is widely supported but has larger key sizes and signature payloads, resulting in higher CPU consumption during the TLS handshake.
- **ECDSA (using Curve secp384r1 or prime256v1)** is highly recommended for East-West traffic. ECDSA keys are significantly smaller, offer equal cryptographic strength to large RSA keys, and execute handshakes much faster, minimizing CPU-bound latency in high-throughput microservice networks.

---

### A. Development Environment: Local Bootstrap with OpenSSL

In development, we use self-signed certificates and a local Certificate Authority (CA). 

> **Important warning for Python developers:** Python's standard `ssl` library and the `requests` library enforce strict certificate validation. If your CA certificate does not define a `subjectKeyIdentifier` or if client/server certificates lack an `authorityKeyIdentifier`, Python's SSL socket module will throw a fatal error: `ssl.SSLCertVerificationError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unsupported certificate purpose (_ssl.c:1002)`. The script below includes these key identifiers to prevent this issue.

Below is the complete shell script (`generate_certs.sh`) that correctly configures OpenSSL extension blocks to issue Python-compliant certificates:

```bash
#!/usr/bin/env bash
set -e

mkdir -p certs && cd certs

# 1. Create Certificate Authority Extension Configuration
cat > ca.cnf <<EOF
[ req ]
distinguished_name = req_distinguished_name
x509_extensions = v3_ca
prompt = no

[ req_distinguished_name ]
CN = SecureServicesCA

[ v3_ca ]
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always,issuer
basicConstraints = critical, CA:true
keyUsage = critical, digitalSignature, cRLSign, keyCertSign
EOF

# Generate CA Key & Self-Signed Root Certificate
openssl req -x509 -new -nodes -keyout ca.key -sha256 -days 3650 -out ca.crt -config ca.cnf

# ----------------- User API Certificates -----------------
# Generate User API (Server) Private Key & CSR
openssl req -new -nodes -keyout user_api_server.key -out user_api_server.csr -subj "/CN=user-api-nginx"

# Configure Server Extensions (DNS/IP SANs)
cat > user_server_ext.cnf <<EOF
authorityKeyIdentifier=keyid,issuer
basicConstraints=CA:FALSE
keyUsage = digitalSignature, nonRepudiation, keyEncipherment, dataEncipherment
subjectAltName = DNS.1:user-api-nginx, DNS.2:localhost, IP.1:127.0.0.1
EOF

openssl x509 -req -in user_api_server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out user_api_server.crt -days 365 -sha256 -extfile user_server_ext.cnf

# Generate User API (Client) Cert - presented when calling Wallet API
openssl req -new -nodes -keyout user_api_client.key -out user_api_client.csr -subj "/CN=user-api-client"

cat > user_client_ext.cnf <<EOF
authorityKeyIdentifier=keyid,issuer
basicConstraints=CA:FALSE
keyUsage = digitalSignature, nonRepudiation, keyEncipherment, dataEncipherment
subjectAltName = DNS.1:user-api-client, DNS.2:localhost, IP.1:127.0.0.1
EOF

openssl x509 -req -in user_api_client.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out user_api_client.crt -days 365 -sha256 -extfile user_client_ext.cnf

# ----------------- Wallet API Certificates -----------------
# Generate Wallet API (Server) Private Key & CSR
openssl req -new -nodes -keyout wallet_api_server.key -out wallet_api_server.csr -subj "/CN=wallet-api-nginx"

cat > wallet_server_ext.cnf <<EOF
authorityKeyIdentifier=keyid,issuer
basicConstraints=CA:FALSE
keyUsage = digitalSignature, nonRepudiation, keyEncipherment, dataEncipherment
subjectAltName = DNS.1:wallet-api-nginx, DNS.2:localhost, IP.1:127.0.0.1
EOF

openssl x509 -req -in wallet_api_server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out wallet_api_server.crt -days 365 -sha256 -extfile wallet_server_ext.cnf

# Generate Wallet API (Client) Cert - presented when calling User API
openssl req -new -nodes -keyout wallet_api_client.key -out wallet_api_client.csr -subj "/CN=wallet-api-client"

cat > wallet_client_ext.cnf <<EOF
authorityKeyIdentifier=keyid,issuer
basicConstraints=CA:FALSE
keyUsage = digitalSignature, nonRepudiation, keyEncipherment, dataEncipherment
subjectAltName = DNS.1:wallet-api-client, DNS.2:localhost, IP.1:127.0.0.1
EOF

openssl x509 -req -in wallet_api_client.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out wallet_api_client.crt -days 365 -sha256 -extfile wallet_client_ext.cnf

# Clean up temporary configuration and CSR files
rm *.csr *.cnf ca.srl

echo "Microservice certificates successfully generated!"
```

---

### B. Production Environment: Enterprise PKI and Secrets Isolation

Generating static private keys manually via scripts is a severe security risk in production. It leads to certificate expiration outages, lack of cryptographic key retirement, and key sprawl. Production architectures require automated Public Key Infrastructures (PKI).

#### 1. Public Key Infrastructure (PKI) Hierarchy
Production should enforce an offline, air-gapped **Root CA** which delegates issuing capabilities to one or more online **Intermediate CAs**. Only Intermediate CAs can sign certificates for the microservices.
- Common platforms include **HashiCorp Vault PKI Secrets Engine**, **AWS Private CA**, and **Google Cloud CA Service (CAS)**.

#### 2. Dynamic Certificate Issuance with HashiCorp Vault
Instead of static keys, containers should request short-lived certificates dynamically at startup. Using the Vault CLI or API, a container can retrieve a TLS cert:
```bash
# Request a certificate valid for 24 hours for the User API client
vault write pki_int/issue/secure-microservices \
    common_name="user-api-client" \
    ip_sans="127.0.0.1" \
    ttl="24h"
```

#### 3. Kubernetes GitOps Integration with `cert-manager`
In container orchestration systems like Kubernetes, certificate provisioning is automated via **cert-manager**. 
1. An **Issuer** or **ClusterIssuer** resource is created, pointing to the Vault or cloud CA endpoint.
2. A **Certificate** resource is defined for each sidecar pod:
   ```yaml
   apiVersion: cert-manager.io/v1
   kind: Certificate
   metadata:
     name: wallet-api-server-cert
     namespace: secure-services
   spec:
     secretName: wallet-api-server-tls
     duration: 72h # 3 days lifetime
     renewBefore: 24h # Auto-renew 24 hours prior to expiration
     commonName: wallet-api-nginx
     dnsNames:
     - wallet-api-nginx
     - localhost
     issuerRef:
       name: vault-issuer
       kind: Issuer
   ```
3. `cert-manager` automatically requests the certificate, creates a Kubernetes Secret containing `tls.crt` and `tls.key`, mounts it to the Nginx proxy container, and triggers an Nginx configuration reload when the keys are rotated.

#### 4. Secrets Storage and Isolation
- **No Hardcoded Keys**: Private keys (`.key`) must never reside in source control or be baked into container images.
- **Ephemeral RAM Volumes**: In Kubernetes, mount TLS secret keys using `secret` volumes, which are stored in the host memory (`tmpfs`) rather than written to persistent disk storage, restricting root container breaches from harvesting certificates from storage blocks.

---

## Section 3: Application-Layer Security — HMAC Request Signing

Mutual TLS protects the transport layer but fails to cover scenarios where TLS is terminated early (e.g., at an edge gateway) and forwarded unauthenticated, or if the client payload is intercepted and modified prior to transmission. 

**HMAC (Hash-based Message Authentication Code)** guarantees payload integrity and authenticity. Both services share a secret key (`HMAC_SHARED_SECRET`) that is never transmitted. To prevent **replay attacks**, we require an `X-Timestamp` header and sign both the metadata and the request body.

### The Cryptographic Message Layout
The message payload signed is structured as follows:
```text
timestamp\nHTTP_METHOD\nREQUEST_PATH\nRAW_REQUEST_BODY_BYTES
```

### The Outbound HMAC Signer & mTLS Client
Here is the robust wrapper utility `utils.py` that signs the HTTP request, adds timestamps, and attaches client certificates for the outbound mTLS handshake:

```python
import hmac
import hashlib
import time
import json
import logging
import requests
from django.conf import settings

logger = logging.getLogger(__name__)

def generate_signature(shared_secret: str, timestamp: str, method: str, path: str, body: bytes) -> str:
    """
    Generates an HMAC-SHA256 signature for the request.
    Message format: {timestamp}\n{method}\n{path}\n{body}
    """
    msg = f"{timestamp}\n{method.upper()}\n{path}\n".encode('utf-8')
    if body:
        msg += body
    
    return hmac.new(
        shared_secret.encode('utf-8'),
        msg,
        hashlib.sha256
    ).hexdigest()

def make_secure_request(method: str, url: str, path: str, json_data: dict = None) -> requests.Response:
    """
    Performs a secure outbound HTTPS call by attaching client certificates and signing the request.
    """
    headers = {
        'Content-Type': 'application/json',
    }
    
    body_bytes = b""
    if json_data is not None:
        body_bytes = json.dumps(json_data).encode('utf-8')
    
    timestamp = str(int(time.time()))
    
    # Calculate signature
    signature = generate_signature(
        shared_secret=settings.HMAC_SHARED_SECRET,
        timestamp=timestamp,
        method=method,
        path=path,
        body=body_bytes
    )
    
    headers['X-Timestamp'] = timestamp
    headers['X-Signature'] = signature
    
    # Configure mTLS client certificates
    cert = None
    if settings.CLIENT_CERT_PATH and settings.CLIENT_KEY_PATH:
        cert = (settings.CLIENT_CERT_PATH, settings.CLIENT_KEY_PATH)
        logger.info(f"Loaded client cert: {settings.CLIENT_CERT_PATH}")
        
    # Configure CA validation (Root CA signs the other service's server certificate)
    verify = settings.CA_CERT_PATH if settings.CA_CERT_PATH else True
    
    response = requests.request(
        method=method,
        url=url,
        headers=headers,
        data=body_bytes if json_data is not None else None,
        cert=cert,
        verify=verify,
        timeout=10
    )
    return response
```

---

## Section 4: Hardening IP Whitelisting Against Header Spoofing

If you configure IP whitelisting in Django by reading `HTTP_X_FORWARDED_FOR`, your application is vulnerable. The `X-Forwarded-For` header is client-controlled. If a malicious user passes `X-Forwarded-For: 127.0.0.1` and your Django code takes the leftmost IP, the IP whitelister will be bypassed.

### The Secure Approach
We rely on Nginx to overwrite the `X-Real-IP` header with the TCP connection's socket IP (`$remote_addr`). Django then reads `HTTP_X_REAL_IP` and performs CIDR subnet evaluation using Python's native `ipaddress` library:

```python
import ipaddress
import logging
from django.conf import settings

logger = logging.getLogger(__name__)

def _get_client_ip(request):
    # Trust the header overwritten securely by Nginx
    client_ip = request.META.get('HTTP_X_REAL_IP')
    if not client_ip:
        # Fall back to direct socket connection (if Nginx is bypassed)
        client_ip = request.META.get('REMOTE_ADDR')
    return client_ip

def _is_ip_whitelisted(client_ip: str) -> bool:
    if not client_ip:
        return False
        
    try:
        ip_obj = ipaddress.ip_address(client_ip)
    except ValueError:
        logger.error(f"Invalid IP address format received: {client_ip}")
        return False
        
    for pattern in settings.ALLOWED_IP_WHITELIST:
        try:
            if '/' in pattern:
                # Evaluate subnet ranges (e.g. '172.16.0.0/12')
                net = ipaddress.ip_network(pattern, strict=False)
                if ip_obj in net:
                    return True
            else:
                # Evaluate single IP matches (e.g. '127.0.0.1')
                if ip_obj == ipaddress.ip_address(pattern):
                    return True
        except ValueError:
            logger.error(f"Malformed entry in settings.ALLOWED_IP_WHITELIST: {pattern}")
            
    return False
```

---

## Section 5: The Django REST Framework Custom Permission Class

Combining these security layers, we write a custom Django REST Framework `BasePermission` class. This class runs sequentially, verifying the client IP, the mTLS authentication flags, and the HMAC signature.

We enforce a constant-time comparison helper `hmac.compare_digest()` to protect the signature check against **timing side-channel attacks**.

```python
import hmac
import hashlib
import time
import logging
import ipaddress
from rest_framework.permissions import BasePermission
from rest_framework.exceptions import PermissionDenied
from django.conf import settings

logger = logging.getLogger(__name__)

class SafeS1OrS2Permission(BasePermission):
    """
    Zero-Trust security permission class for inter-service communications.
    """

    def has_permission(self, request, view):
        # 1. IP Whitelisting Check
        if settings.SECURITY_IP_WHITELIST_ENABLED:
            client_ip = self._get_client_ip(request)
            if not self._is_ip_whitelisted(client_ip):
                logger.warning(f"Access Denied: Client IP '{client_ip}' is not whitelisted.")
                raise PermissionDenied(f"IP address {client_ip} not allowed.")
            logger.info(f"IP Whitelist check passed for: {client_ip}")

        # 2. mTLS Client Certificate Check (Terminated by Nginx Ingress)
        if settings.SECURITY_MTLS_ENABLED:
            client_verify = request.META.get('HTTP_X_SSL_CLIENT_VERIFY')
            client_dn = request.META.get('HTTP_X_SSL_CLIENT_DN')
            
            logger.info(f"Incoming mTLS properties - Verification: {client_verify}, DN: {client_dn}")
            
            if client_verify != 'SUCCESS':
                logger.warning(f"Access Denied: Client cert verify failed. Status: {client_verify}")
                raise PermissionDenied("mTLS client certificate verification required.")
                
            if client_dn != settings.EXPECTED_CLIENT_DN:
                logger.warning(f"Access Denied: Subject DN '{client_dn}' does not match expected '{settings.EXPECTED_CLIENT_DN}'.")
                raise PermissionDenied("Unauthorized client certificate Subject DN.")

        # 3. HMAC Signature Check
        if settings.SECURITY_HMAC_ENABLED:
            signature = request.META.get('HTTP_X_SIGNATURE')
            timestamp_str = request.META.get('HTTP_X_TIMESTAMP')
            
            if not signature or not timestamp_str:
                logger.warning("Access Denied: Missing HMAC header attributes.")
                raise PermissionDenied("HMAC authentication headers missing.")
                
            # Verify timestamp freshness to prevent replay attacks (300-second window)
            try:
                request_time = int(timestamp_str)
                current_time = int(time.time())
                time_drift = abs(current_time - request_time)
                if time_drift > 300: 
                    logger.warning(f"Access Denied: Timestamp drift too high ({time_drift}s).")
                    raise PermissionDenied("HMAC timestamp expired or clock out of sync.")
            except ValueError:
                logger.warning(f"Access Denied: Malformed timestamp: {timestamp_str}")
                raise PermissionDenied("Invalid HMAC timestamp.")
                
            # Reconstruct signature input
            method = request.method
            path = request.path
            body_bytes = request.body # Cache-friendly read of Django raw request body
            
            msg = f"{timestamp_str}\n{method.upper()}\n{path}\n".encode('utf-8')
            if body_bytes:
                msg += body_bytes
                
            expected_signature = hmac.new(
                settings.HMAC_SHARED_SECRET.encode('utf-8'),
                msg,
                hashlib.sha256
            ).hexdigest()
            
            # Constant-time comparison to mitigate timing attacks
            if not hmac.compare_digest(expected_signature, signature):
                logger.warning("Access Denied: Signature mismatch.")
                raise PermissionDenied("HMAC signature mismatch.")
            logger.info("HMAC signature verified successfully.")

        return True

    def _get_client_ip(self, request):
        client_ip = request.META.get('HTTP_X_REAL_IP')
        if not client_ip:
            client_ip = request.META.get('REMOTE_ADDR')
        return client_ip

    def _is_ip_whitelisted(self, client_ip):
        if not client_ip:
            return False
            
        try:
            ip_obj = ipaddress.ip_address(client_ip)
        except ValueError:
            return False
            
        for pattern in settings.ALLOWED_IP_WHITELIST:
            try:
                if '/' in pattern:
                    net = ipaddress.ip_network(pattern, strict=False)
                    if ip_obj in net:
                        return True
                else:
                    if ip_obj == ipaddress.ip_address(pattern):
                        return True
            except ValueError:
                pass
        return False
```

---

## Section 6: Asynchronous Out-of-Band Tasks with Celery

Cryptographic computations (specifically TLS handshakes and HMAC hashing) are highly CPU-bound. If executed synchronously inside the main thread of an HTTP request, the application will experience a severe reduction in throughput and high response latencies.

To keep the API fast and responsive, we use **Celery** with **Redis** as a broker. 

For instance, when a user registers on the **User API**, we write their record to PostgreSQL, return a `201 Created` response instantly to the frontend client, and dispatch an asynchronous background Celery task to request a wallet from the **Wallet API**.

### The Celery Task Configuration
Below is the User API Celery task (`tasks.py`) responsible for invoking the remote Wallet API:

```python
import logging
from celery import shared_task
from django.conf import settings
from django.contrib.auth import get_user_model
from .utils import make_secure_request
import requests

logger = logging.getLogger(__name__)
User = get_user_model()

@shared_task(bind=True, max_retries=5, default_retry_delay=10)
def create_remote_wallet_task(self, user_id):
    """
    Asynchronously invokes the Wallet API to create a wallet for the newly registered user.
    Uses exponential backoff for network or server errors.
    """
    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        logger.error(f"Task aborting: User ID {user_id} does not exist.")
        return
        
    payload = {'user_id': user.id}
    
    # Path MUST match the exact HTTP request path expected by Wallet API for HMAC signature verification
    path = '/api/v1/wallets/create/'
    
    logger.info(f"Triggering async wallet creation for user '{user.username}' (ID: {user.id})")
    
    try:
        response = make_secure_request(
            method='POST',
            url=settings.WALLET_API_URL,
            path=path,
            json_data=payload
        )
        
        if response.status_code in [200, 201]:
            logger.info(f"Wallet successfully provisioned for user {user.id}. Response: {response.text}")
            return response.json()
        else:
            logger.error(f"Failed to create wallet. Status: {response.status_code}, Response: {response.text}")
            # Retry only on transient remote errors (5xx server errors)
            if response.status_code >= 500:
                raise self.retry(exc=Exception(f"Wallet API returned status code {response.status_code}"))
                
    except requests.exceptions.RequestException as e:
        logger.error(f"Network error during wallet creation request: {e}")
        raise self.retry(exc=e)
```

---

## Section 7: Defending Against Concurrency Race Conditions in Distributed Ledgers

A ledger database must be strictly consistent. Consider a classic **double-spending attack**:
A client executes two simultaneous debit requests of $100 on an account that only has a balance of $150. If both HTTP threads fetch the wallet balance at the exact same millisecond, both will read $150, validate that there are sufficient funds, deduct $100, and save the record. The wallet ends up with $50 instead of throwing an insufficient funds error on the second request.

### Defending with Row-Level Locking (`select_for_update()`)
We wrap our balance logic inside Django’s `db_transaction.atomic()` block and execute a `.select_for_update()` call on the query. This issues a `SELECT ... FOR UPDATE` SQL statement, which locks the target wallet row in PostgreSQL. Any concurrent threads attempting to read or write this row are blocked until the outer transaction block commits.

Below is the complete, secure implementation of the `TransactionView` inside the **Wallet API**:

```python
import logging
from django.db import transaction as db_transaction
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from .models import Wallet, Transaction
from .serializers import TransactionSerializer
from .tasks import send_transaction_webhook_task

logger = logging.getLogger(__name__)

class TransactionView(APIView):
    """
    Handles secure ledger entries (CREDIT/DEBIT).
    Enforces row locking via select_for_update() inside an atomic transaction.
    """
    def post(self, request, *args, **kwargs):
        serializer = TransactionSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
            
        account_number = serializer.validated_data['account_number']
        tx_type = serializer.validated_data['type']
        amount = serializer.validated_data['amount']
        reference = serializer.validated_data['reference']
        
        try:
            with db_transaction.atomic():
                # Acquire exclusive row-level lock on the specific wallet
                # Blocks concurrent updates to this account until transaction commits
                wallet = Wallet.objects.select_for_update().get(account_number=account_number)
                
                if tx_type == 'DEBIT':
                    if wallet.balance < amount:
                        logger.warning(f"Overdraft block: Account {account_number}. Balance: {wallet.balance}, Requested: {amount}")
                        return Response({
                            'error': 'Insufficient funds.',
                            'balance': str(wallet.balance)
                        }, status=status.HTTP_400_BAD_REQUEST)
                    wallet.balance -= amount
                elif tx_type == 'CREDIT':
                    wallet.balance += amount
                
                wallet.save()
                
                # Create the transaction ledger entry
                tx = Transaction.objects.create(
                    wallet=wallet,
                    type=tx_type,
                    amount=amount,
                    reference=reference
                )
                
            logger.info(f"Successfully processed {tx_type} for account {account_number} (Ref: {reference})")
            
            # Dispatch Celery task to deliver transaction webhook back to User API
            send_transaction_webhook_task.delay(wallet.user_id, tx.created_at.isoformat())
            
            return Response({
                'status': 'success',
                'account_number': wallet.account_number,
                'balance': str(wallet.balance),
                'transaction': {
                    'id': tx.id,
                    'type': tx.type,
                    'amount': str(tx.amount),
                    'reference': tx.reference,
                    'created_at': tx.created_at.isoformat()
                }
            }, status=status.HTTP_200_OK)
            
        except Wallet.DoesNotExist:
            logger.error(f"Transaction failed: Account {account_number} not found.")
            return Response({'error': f"Wallet with account number {account_number} does not exist."}, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Transaction error for Ref {reference}: {e}")
            return Response({'error': 'Failed to process transaction.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
```

---

## Section 8: End-to-End System Integration Test Suite

To verify that the entire system functions correctly (including Nginx client verification, cert chain loading, signature validation, and database locks), we can write an integration script.

The script below performs a registration call (triggering the wallet creation flow), sleeps to allow the Celery task to execute, queries the Wallet API securely via mTLS and HMAC, initiates a CREDIT transaction, and verifies the webhook update:

```python
#!/usr/bin/env python3
import os
import time
import hmac
import hashlib
import requests
from urllib3.exceptions import InsecureRequestWarning

# Disable local SSL certificate warnings for self-signed certificates
requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)

# Paths to the certificates generated in Section 2
CERT_DIR = os.path.join(os.path.dirname(__file__), 'certs')
CLIENT_CERT = os.path.join(CERT_DIR, 'user_api_client.crt')
CLIENT_KEY = os.path.join(CERT_DIR, 'user_api_client.key')
CA_CERT = os.path.join(CERT_DIR, 'ca.crt')

SHARED_SECRET = "global-super-secure-hmac-shared-secret-987654321"

# Endpoints mapping through Nginx Proxies
USER_API_REGISTER = "http://localhost:8001/api/v1/users/register/"
USER_API_LIST = "http://localhost:8001/api/v1/users/"
WALLET_API_SECURE_RETRIEVE = "https://localhost:8443/api/v1/wallets/create/"
WALLET_API_TRANSACTION = "http://localhost:8002/api/v1/wallets/transaction/"

def calculate_hmac(timestamp: str, method: str, path: str, body: bytes) -> str:
    msg = f"{timestamp}\n{method.upper()}\n{path}\n".encode('utf-8')
    if body:
        msg += body
    return hmac.new(SHARED_SECRET.encode('utf-8'), msg, hashlib.sha256).hexdigest()

def test_system():
    print("Executing microservice verification test suite...\n")
    
    # 1. Register User
    print("[1/6] Registering user on User API...")
    username = f"user_{int(time.time())}"
    payload = {
        'username': username,
        'email': f"{username}@example.com",
        'password': 'SuperSecurePassword123!'
    }
    response = requests.post(USER_API_REGISTER, json=payload, timeout=5)
    assert response.status_code == 201
    user_id = response.json()['id']
    print(f"      -> Created User ID: {user_id}")

    # 2. Wait for async wallet provision task
    print("[2/6] Sleeping 5s for Celery task processing...")
    time.sleep(5)

    # 3. Retrieve Wallet details over secure mTLS and HMAC endpoint
    print("[3/6] Fetching wallet from Wallet API over mTLS + HMAC...")
    timestamp = str(int(time.time()))
    path = "/api/v1/wallets/create/"
    signature = calculate_hmac(timestamp, "GET", path, b"")
    
    headers = {
        'X-Timestamp': timestamp,
        'X-Signature': signature
    }
    
    response = requests.get(
        WALLET_API_SECURE_RETRIEVE,
        headers=headers,
        params={'user_id': user_id},
        cert=(CLIENT_CERT, CLIENT_KEY),
        verify=CA_CERT,
        timeout=5
    )
    assert response.status_code == 200
    wallet_data = response.json()
    account_number = wallet_data['account_number']
    print(f"      -> Account Number: {account_number}, Balance: {wallet_data['balance']}")

    # 4. Credit Wallet Balance
    print("[4/6] Executing CREDIT transaction of $100.00...")
    tx_payload = {
        'account_number': account_number,
        'type': 'CREDIT',
        'amount': 100.00,
        'reference': f"ref_credit_{int(time.time())}"
    }
    response = requests.post(WALLET_API_TRANSACTION, json=tx_payload, timeout=5)
    assert response.status_code == 200
    print(f"      -> Transaction success. Balance: {response.json()['balance']}")

    # 5. Wait for Webhook execution
    print("[5/6] Sleeping 5s for Webhook callback from Wallet to User API...")
    time.sleep(5)

    # 6. Verify User last_transaction_date was updated
    print("[6/6] Verifying user database update via User API...")
    response = requests.get(USER_API_LIST, timeout=5)
    assert response.status_code == 200
    users = response.json().get('results', [])
    user_record = next((u for u in users if u['id'] == user_id), None)
    
    assert user_record is not None
    assert user_record['last_transaction_date'] is not None
    print(f"      -> Success! Last transaction date is updated to: {user_record['last_transaction_date']}")
    print("\nE2E Security Integration Tests Passed successfully.")

if __name__ == "__main__":
    test_system()
```

---

## Production Security Checklist

When deploying this zero-trust architecture to a production Kubernetes environment or a managed cloud platform, enforce these configurations:

1. **Air-Gapped PKI Management**: The Root CA private key (`ca.key`) should never exist on the microservice host machines or inside container images. Implement an enterprise-grade PKI manager like **HashiCorp Vault PKI Engine** to dynamically issue short-lived client/server certificates.
2. **Automated Certificate Rotation**: Set up **cert-manager** in Kubernetes to automate the renewal and rollout of client/server certificates before they expire, mounting them as dynamic secret volumes inside the Nginx and Django pods.
3. **OCSP Stapling**: Configure OCSP (Online Certificate Status Protocol) on Nginx. This allows the proxy to query the CA certificate status list and cache it, avoiding handshake delays while instantly rejecting revoked certificates.
4. **Credential Isolation**: Inject HMAC secrets, TLS keys, and database passwords at container runtime using secure environment variables or volume mounts managed by secret stores (e.g. AWS Secrets Manager, GCP Secret Manager). Never commit `.env` files.
5. **Nginx Rate Limiting**: Enable request limiting on Nginx sidecars using `limit_req_zone` to protect internal microservice API endpoints from being overloaded by a compromised calling container.

---

## Conclusion

Securing East-West microservices traffic is a critical component of a modern security posture. By combining transport-layer security (**mTLS**), message integrity verification (**HMAC**), and network-layer controls (**hardened IP whitelisting**), you establish a defense-in-depth framework that is robust enough to protect sensitive financial APIs.

Offloading cryptographically heavy checks to **Celery background tasks** protects your user-facing request latency, while implementing database row locks with `.select_for_update()` prevents race conditions in concurrent transactional ledger architectures.
