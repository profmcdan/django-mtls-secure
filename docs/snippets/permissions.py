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

        # 2. mTLS Client Certificate Check (Terminated by Nginx Ingress)
        if settings.SECURITY_MTLS_ENABLED:
            client_verify = request.META.get('HTTP_X_SSL_CLIENT_VERIFY')
            client_dn = request.META.get('HTTP_X_SSL_CLIENT_DN')
            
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
            body_bytes = request.body
            
            msg = f"{timestamp_str}\n{method.upper()}\n{path}\n".encode('utf-8')
            if body_bytes:
                msg += body_bytes
                
            expected_signature = hmac.new(
                settings.HMAC_SHARED_SECRET.encode('utf-8'),
                msg,
                hashlib.sha256
            ).hexdigest()
            
            if not hmac.compare_digest(expected_signature, signature):
                logger.warning("Access Denied: Signature mismatch.")
                raise PermissionDenied("HMAC signature mismatch.")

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
