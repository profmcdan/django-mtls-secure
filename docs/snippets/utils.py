import hmac
import hashlib
import time
import json
import requests
from django.conf import settings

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
        
    # Configure CA validation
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
