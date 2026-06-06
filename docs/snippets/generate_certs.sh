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
