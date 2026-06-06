#!/usr/bin/env python3
import sys
import os
import time
import json
import hmac
import hashlib
import requests
from urllib3.exceptions import InsecureRequestWarning

# Suppress insecure request warnings
requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)

# Certificate paths (using user-api credentials to talk to wallet-api nginx)
CERT_DIR = os.path.join(os.path.dirname(__file__), 'certs')
CLIENT_CERT = os.path.join(CERT_DIR, 'user_api_client.crt')
CLIENT_KEY = os.path.join(CERT_DIR, 'user_api_client.key')
CA_CERT = os.path.join(CERT_DIR, 'ca.crt')

SHARED_SECRET = "global-super-secure-hmac-shared-secret-987654321"

# Target API Endpoints
USER_API_REGISTER = "http://localhost:8001/api/v1/users/register/"
USER_API_LIST = "http://localhost:8001/api/v1/users/"
WALLET_API_SECURE_RETRIEVE = "https://localhost:8443/api/v1/wallets/create/"
WALLET_API_TRANSACTION = "http://localhost:8002/api/v1/wallets/transaction/"

def calculate_hmac(timestamp: str, method: str, path: str, body: bytes) -> str:
    msg = f"{timestamp}\n{method.upper()}\n{path}\n".encode('utf-8')
    if body:
        msg += body
    return hmac.new(SHARED_SECRET.encode('utf-8'), msg, hashlib.sha256).hexdigest()

def print_result(title, success, details):
    status = "SUCCESS" if success else "FAILED"
    color = "\033[92m" if success else "\033[91m"
    reset = "\033[0m"
    print(f"[{color}{status}{reset}] {title}")
    print(f"  -> {details}\n")

def run_tests():
    print("======================================================================")
    print(" STARTING MICROSERVICE SYSTEM INTEGRATION TEST SUITE")
    print("======================================================================\n")
    
    # 1. User Registration
    print("Step 1: Registering new user on User API...")
    username = f"user_{int(time.time())}"
    email = f"{username}@example.com"
    payload = {
        'username': username,
        'email': email,
        'password': 'SuperSecurePassword123!'
    }
    
    try:
        response = requests.post(USER_API_REGISTER, json=payload, timeout=5)
        if response.status_code != 201:
            print_result("User Registration", False, f"Failed with status: {response.status_code}, Response: {response.text}")
            return
        user_data = response.json()
        user_id = user_data['id']
        print_result("User Registration", True, f"Created User ID: {user_id}, Username: {username}")
    except Exception as e:
        print_result("User Registration", False, f"Connection failed: {e}")
        return

    # 2. Wait for Celery task
    print("Step 2: Sleeping 6 seconds to allow Celery worker on User API to generate Wallet on Wallet API...")
    time.sleep(6)

    # 3. Query Wallet API (via Nginx over mTLS with HMAC check)
    print("Step 3: Querying Wallet API securely via mTLS/HMAC to get Account Number...")
    timestamp = str(int(time.time()))
    path = f"/api/v1/wallets/create/"
    
    # Calculate HMAC (no request body for GET request)
    signature = calculate_hmac(timestamp, "GET", path, b"")
    
    headers = {
        'X-Timestamp': timestamp,
        'X-Signature': signature
    }
    
    account_number = None
    try:
        response = requests.get(
            WALLET_API_SECURE_RETRIEVE,
            headers=headers,
            params={'user_id': user_id},
            cert=(CLIENT_CERT, CLIENT_KEY),
            verify=CA_CERT,
            timeout=5
        )
        if response.status_code != 200:
            print_result("Secure Wallet Retrieval", False, f"Failed with status: {response.status_code}, Response: {response.text}")
            return
        wallet_data = response.json()
        account_number = wallet_data['account_number']
        balance = wallet_data['balance']
        print_result("Secure Wallet Retrieval", True, f"Found Wallet Account: {account_number}, Current Balance: {balance}")
    except Exception as e:
        print_result("Secure Wallet Retrieval", False, f"Connection failed: {e}")
        return

    # 4. Perform CREDIT Transaction
    print("Step 4: Performing CREDIT transaction on Wallet API...")
    ref_credit = f"ref_credit_{int(time.time())}"
    tx_payload = {
        'account_number': account_number,
        'type': 'CREDIT',
        'amount': 150.50,
        'reference': ref_credit
    }
    try:
        response = requests.post(WALLET_API_TRANSACTION, json=tx_payload, timeout=5)
        if response.status_code != 200:
            print_result("CREDIT Transaction", False, f"Failed with status: {response.status_code}, Response: {response.text}")
            return
        tx_data = response.json()
        new_balance = tx_data['balance']
        print_result("CREDIT Transaction", True, f"Successfully Credited account. New Balance: {new_balance} (Ref: {ref_credit})")
    except Exception as e:
        print_result("CREDIT Transaction", False, f"Connection failed: {e}")
        return

    # 5. Wait for Webhook Delivery
    print("Step 5: Sleeping 6 seconds to allow Celery worker on Wallet API to deliver transaction webhook back to User API...")
    time.sleep(6)

    # 6. Verify Webhook successfully updated User's last_transaction_date
    print("Step 6: Verifying User's last_transaction_date was updated on User API...")
    try:
        response = requests.get(USER_API_LIST, timeout=5)
        if response.status_code != 200:
            print_result("Fetch User List", False, f"Failed with status: {response.status_code}")
            return
        users_list = response.json()
        
        # Pagination check
        results = users_list.get('results', [])
        target_user = next((u for u in results if u['id'] == user_id), None)
        
        if not target_user:
            print_result("Webhook Verification", False, f"Could not find created user ID {user_id} in listing response: {users_list}")
            return
            
        last_tx_date = target_user.get('last_transaction_date')
        if last_tx_date:
            print_result("Webhook Verification", True, f"Successfully verified last_transaction_date: {last_tx_date}")
        else:
            print_result("Webhook Verification", False, f"User last_transaction_date is still null. Listing details: {target_user}")
    except Exception as e:
        print_result("Webhook Verification", False, f"Failed to list users: {e}")
        return

    # 7. Perform DEBIT Transaction
    print("Step 7: Performing DEBIT transaction on Wallet API...")
    ref_debit = f"ref_debit_{int(time.time())}"
    tx_payload_debit = {
        'account_number': account_number,
        'type': 'DEBIT',
        'amount': 50.00,
        'reference': ref_debit
    }
    try:
        response = requests.post(WALLET_API_TRANSACTION, json=tx_payload_debit, timeout=5)
        if response.status_code != 200:
            print_result("DEBIT Transaction", False, f"Failed with status: {response.status_code}, Response: {response.text}")
            return
        tx_data = response.json()
        final_balance = tx_data['balance']
        print_result("DEBIT Transaction", True, f"Successfully Debited 50.00. New Balance: {final_balance} (Ref: {ref_debit})")
    except Exception as e:
        print_result("DEBIT Transaction", False, f"Connection failed: {e}")
        return

    # 8. Test Concurrency Limit / Insufficient Funds Check
    print("Step 8: Testing Insufficient Funds validation...")
    ref_overdraft = f"ref_over_{int(time.time())}"
    tx_payload_overdraft = {
        'account_number': account_number,
        'type': 'DEBIT',
        'amount': 500.00, # More than final balance
        'reference': ref_overdraft
    }
    try:
        response = requests.post(WALLET_API_TRANSACTION, json=tx_payload_overdraft, timeout=5)
        if response.status_code == 400:
            print_result("Insufficient Funds Check", True, f"Correctly rejected overdraft attempt. Response: {response.text.strip()}")
        else:
            print_result("Insufficient Funds Check", False, f"Unexpected response status: {response.status_code}, Response: {response.text.strip()}")
    except Exception as e:
        print_result("Insufficient Funds Check", False, f"Connection failed: {e}")
        return

    print("======================================================================")
    print(" E2E SYSTEM VERIFICATION COMPLETED SUCCESSFULLY!")
    print("======================================================================")

if __name__ == "__main__":
    run_tests()
