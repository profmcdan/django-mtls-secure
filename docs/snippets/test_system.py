#!/usr/bin/env python3
import os
import time
import hmac
import hashlib
import requests
from urllib3.exceptions import InsecureRequestWarning

requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)

CERT_DIR = os.path.join(os.path.dirname(__file__), 'certs')
CLIENT_CERT = os.path.join(CERT_DIR, 'user_api_client.crt')
CLIENT_KEY = os.path.join(CERT_DIR, 'user_api_client.key')
CA_CERT = os.path.join(CERT_DIR, 'ca.crt')

SHARED_SECRET = "global-super-secure-hmac-shared-secret-987654321"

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

    # 3. Retrieve Wallet details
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
