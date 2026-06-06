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
    
    signature = hmac.new(
        shared_secret.encode('utf-8'),
        msg,
        hashlib.sha256
    ).hexdigest()
    
    return signature

def make_secure_request(method: str, url: str, path: str, json_data: dict = None) -> requests.Response:
    """
    Wraps requests.request to include HMAC signing and mTLS certificates.
    """
    headers = {
        'Content-Type': 'application/json',
    }
    
    body_bytes = b""
    if json_data is not None:
        body_bytes = json.dumps(json_data).encode('utf-8')
    
    timestamp = str(int(time.time()))
    
    # Generate signature
    signature = generate_signature(
        shared_secret=settings.HMAC_SHARED_SECRET,
        timestamp=timestamp,
        method=method,
        path=path,
        body=body_bytes
    )
    
    headers['X-Timestamp'] = timestamp
    headers['X-Signature'] = signature
    
    # Configure mTLS certificates
    cert = None
    if settings.CLIENT_CERT_PATH and settings.CLIENT_KEY_PATH:
        cert = (settings.CLIENT_CERT_PATH, settings.CLIENT_KEY_PATH)
        logger.info(f"Using mTLS client cert: {settings.CLIENT_CERT_PATH}")
    else:
        logger.warning("mTLS certificates not configured for outbound request.")
        
    # Configure CA validation
    verify = settings.CA_CERT_PATH if settings.CA_CERT_PATH else True
    
    logger.info(f"Making secure request to {url} (path: {path}) with headers: {headers}")
    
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
