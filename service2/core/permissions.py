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
    Detailed multi-layered security permission class for Service-to-Service communication.
    Performs:
    1. IP Whitelisting (supporting exact IP and CIDR blocks)
    2. mTLS Client Certificate Verification (forwarded by Nginx ingress)
    3. HMAC Request Signing Verification (preventing tampering & replay attacks)
    """

    def has_permission(self, request, view):
        # 1. IP Whitelisting Check
        if settings.SECURITY_IP_WHITELIST_ENABLED:
            client_ip = self._get_client_ip(request)
            if not self._is_ip_whitelisted(client_ip):
                logger.warning(f"Access Denied: Client IP '{client_ip}' is not whitelisted.")
                raise PermissionDenied(f"IP address {client_ip} not allowed.")
            logger.info(f"IP check passed for client IP: {client_ip}")

        # 2. mTLS Client Certificate Check
        if settings.SECURITY_MTLS_ENABLED:
            # Headers forwarded by Nginx proxy
            client_verify = request.META.get('HTTP_X_SSL_CLIENT_VERIFY')
            client_dn = request.META.get('HTTP_X_SSL_CLIENT_DN')
            
            logger.info(f"mTLS headers - Verify: {client_verify}, DN: {client_dn}")
            
            if client_verify != 'SUCCESS':
                logger.warning(f"Access Denied: Client TLS certificate verification failed. Status: {client_verify}")
                raise PermissionDenied("mTLS client certificate verification required.")
                
            if client_dn != settings.EXPECTED_CLIENT_DN:
                logger.warning(f"Access Denied: Client Distinguished Name (DN) '{client_dn}' does not match expected '{settings.EXPECTED_CLIENT_DN}'.")
                raise PermissionDenied("Unauthorized client certificate Subject DN.")
            logger.info(f"mTLS check passed for Client DN: {client_dn}")

        # 3. HMAC Signature Check
        if settings.SECURITY_HMAC_ENABLED:
            signature = request.META.get('HTTP_X_SIGNATURE')
            timestamp_str = request.META.get('HTTP_X_TIMESTAMP')
            
            if not signature or not timestamp_str:
                logger.warning("Access Denied: Missing HMAC signature or timestamp headers.")
                raise PermissionDenied("HMAC authentication headers missing.")
                
            # Verify timestamp freshness to prevent replay attacks
            try:
                request_time = int(timestamp_str)
                current_time = int(time.time())
                time_drift = abs(current_time - request_time)
                if time_drift > 300: # 5 minutes threshold
                    logger.warning(f"Access Denied: HMAC timestamp is too old or drift is too high ({time_drift}s).")
                    raise PermissionDenied("HMAC timestamp expired or invalid server-client time synchronization.")
            except ValueError:
                logger.warning(f"Access Denied: Invalid HMAC timestamp value: {timestamp_str}")
                raise PermissionDenied("Invalid HMAC timestamp.")
                
            # Reconstruct the HMAC message and calculate signature
            # Message format: timestamp\nmethod\npath\nbody
            method = request.method
            path = request.path
            body_bytes = request.body # Contains raw payload bytes
            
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
                logger.warning(f"Access Denied: HMAC signature verification failed. Calculated: {expected_signature}, Received: {signature}")
                raise PermissionDenied("HMAC signature mismatch.")
            logger.info("HMAC signature verification passed.")

        return True

    def _get_client_ip(self, request):
        """
        Extracts client IP address securely.
        Trusts X-Real-IP set by the trusted Nginx proxy (which overwrites it),
        falling back to REMOTE_ADDR for direct connections.
        Ignores X-Forwarded-For to prevent header-spoofing attacks.
        """
        client_ip = request.META.get('HTTP_X_REAL_IP')
        if not client_ip:
            client_ip = request.META.get('REMOTE_ADDR')
        return client_ip

    def _is_ip_whitelisted(self, client_ip):
        """
        Verifies if an IP falls within the allowed whitelist, checking CIDRs and plain IPs.
        """
        if not client_ip:
            return False
            
        try:
            ip_obj = ipaddress.ip_address(client_ip)
        except ValueError:
            logger.error(f"Invalid IP address format: {client_ip}")
            return False
            
        for pattern in settings.ALLOWED_IP_WHITELIST:
            try:
                # Check if pattern is a network CIDR block
                if '/' in pattern:
                    net = ipaddress.ip_network(pattern, strict=False)
                    if ip_obj in net:
                        return True
                else:
                    # Check exact IP address match
                    if ip_obj == ipaddress.ip_address(pattern):
                        return True
            except ValueError:
                logger.error(f"Invalid entry in ALLOWED_IP_WHITELIST: {pattern}")
                
        return False
