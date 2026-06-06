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

# Certificate directory
CERT_DIR = os.path.join(os.path.dirname(__file__), 'certs')
CA_CERT = os.path.join(CERT_DIR, 'ca.crt')

# Flow A Certs: Service 1 calling Service 2
S1_CLIENT_CERT = os.path.join(CERT_DIR, 'service1_client.crt')
S1_CLIENT_KEY = os.path.join(CERT_DIR, 'service1_client.key')

# Flow B Certs: Service 2 calling Service 1
S2_CLIENT_CERT = os.path.join(CERT_DIR, 'service2_client.crt')
S2_CLIENT_KEY = os.path.join(CERT_DIR, 'service2_client.key')

SHARED_SECRET = "super-secure-shared-hmac-secret-key-1234567890"

# Target URIs
FLOW_A_NGINX = "https://localhost:8443/api/v1/verify-token/"
FLOW_A_DIRECT = "http://localhost:8002/api/v1/verify-token/"

FLOW_B_NGINX = "https://localhost:9443/api/v1/notification/webhook/"
FLOW_B_DIRECT = "http://localhost:8001/api/v1/notification/webhook/"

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

def run_flow_tests(flow_name, nginx_url, direct_url, client_cert, client_key, path, payload):
    print(f"============================================================")
    print(f" Running Tests for {flow_name}")
    print(f"============================================================")
    
    flow_results = []
    
    # 1. Valid Request
    print(f"--- {flow_name} - Test 1: Authorized Secure Request (Valid mTLS, Valid HMAC, Valid IP) ---")
    timestamp = str(int(time.time()))
    body_bytes = json.dumps(payload).encode('utf-8')
    signature = calculate_hmac(timestamp, "POST", path, body_bytes)
    
    headers = {
        'Content-Type': 'application/json',
        'X-Timestamp': timestamp,
        'X-Signature': signature
    }
    
    try:
        response = requests.post(
            nginx_url,
            headers=headers,
            data=body_bytes,
            cert=(client_cert, client_key),
            verify=CA_CERT,
            timeout=5
        )
        success = response.status_code == 200
        print_result("Authorized request validation", success, f"Status: {response.status_code}, Response: {response.text.strip()}")
        flow_results.append(success)
    except Exception as e:
        print_result("Authorized request validation", False, f"Exception: {e}")
        flow_results.append(False)

    # 2. Missing Client Cert
    print(f"--- {flow_name} - Test 2: Missing Client Certificate (mTLS Violation) ---")
    try:
        response = requests.post(
            nginx_url,
            headers=headers,
            data=body_bytes,
            verify=CA_CERT,
            timeout=5
        )
        success = response.status_code == 400
        print_result("Missing certificate check", success, f"Status: {response.status_code} (Expected 400), Response: {response.text.strip()}")
        flow_results.append(success)
    except requests.exceptions.ConnectionError as ce:
        print_result("Missing certificate check", True, f"Connection closed by server as expected: {ce}")
        flow_results.append(True)
    except Exception as e:
        print_result("Missing certificate check", False, f"Unexpected exception: {e}")
        flow_results.append(False)

    # 3. Bad HMAC
    print(f"--- {flow_name} - Test 3: Bad HMAC Signature (HMAC Violation) ---")
    bad_headers = headers.copy()
    bad_headers['X-Signature'] = "invalidhmacsignature1234567890"
    try:
        response = requests.post(
            nginx_url,
            headers=bad_headers,
            data=body_bytes,
            cert=(client_cert, client_key),
            verify=CA_CERT,
            timeout=5
        )
        success = response.status_code == 403
        print_result("Bad HMAC signature check", success, f"Status: {response.status_code} (Expected 403), Response: {response.text.strip()}")
        flow_results.append(success)
    except Exception as e:
        print_result("Bad HMAC signature check", False, f"Exception: {e}")
        flow_results.append(False)

    # 4. Expired Timestamp
    print(f"--- {flow_name} - Test 4: Expired Timestamp / Replay Attack (HMAC Violation) ---")
    old_timestamp = str(int(time.time()) - 600)
    old_signature = calculate_hmac(old_timestamp, "POST", path, body_bytes)
    old_headers = {
        'Content-Type': 'application/json',
        'X-Timestamp': old_timestamp,
        'X-Signature': old_signature
    }
    try:
        response = requests.post(
            nginx_url,
            headers=old_headers,
            data=body_bytes,
            cert=(client_cert, client_key),
            verify=CA_CERT,
            timeout=5
        )
        success = response.status_code == 403
        print_result("Expired timestamp/replay check", success, f"Status: {response.status_code} (Expected 403), Response: {response.text.strip()}")
        flow_results.append(success)
    except Exception as e:
        print_result("Expired timestamp/replay check", False, f"Exception: {e}")
        flow_results.append(False)

    # 5. Proxy Bypass
    print(f"--- {flow_name} - Test 5: Direct Django Access Bypassing Nginx (mTLS Bypass Violation) ---")
    try:
        response = requests.post(
            direct_url,
            headers=headers,
            data=body_bytes,
            timeout=5
        )
        success = response.status_code == 403
        print_result("Direct Django bypass check", success, f"Status: {response.status_code} (Expected 403), Response: {response.text.strip()}")
        flow_results.append(success)
    except Exception as e:
        print_result("Direct Django bypass check", False, f"Exception: {e}")
        flow_results.append(False)
        
    return flow_results

if __name__ == "__main__":
    print("Starting Bidirectional Secure Communication Test Suite...\n")
    
    # Run Flow A: S1 calling S2
    results_a = run_flow_tests(
        flow_name="Flow A: S1 -> S2 (Token Verify)",
        nginx_url=FLOW_A_NGINX,
        direct_url=FLOW_A_DIRECT,
        client_cert=S1_CLIENT_CERT,
        client_key=S1_CLIENT_KEY,
        path="/api/v1/verify-token/",
        payload={'token': 'secret-production-token-999'}
    )
    
    # Run Flow B: S2 calling S1
    results_b = run_flow_tests(
        flow_name="Flow B: S2 -> S1 (Webhook Notification)",
        nginx_url=FLOW_B_NGINX,
        direct_url=FLOW_B_DIRECT,
        client_cert=S2_CLIENT_CERT,
        client_key=S2_CLIENT_KEY,
        path="/api/v1/notification/webhook/",
        payload={'event': 'user.deleted', 'data': {'user_id': 101}}
    )
    
    all_results = results_a + results_b
    passed = sum(1 for r in all_results if r)
    total = len(all_results)
    
    print("\n============================================================")
    print(" Bidirectional Test Suite Summary")
    print("============================================================")
    print(f"Passed: {passed}/{total}")
    if passed == total:
        print("\033[92mAll bidirectional security layers verified successfully!\033[0m")
        sys.exit(0)
    else:
        print("\033[91mSome security checks failed. Review details above.\033[0m")
        sys.exit(1)
