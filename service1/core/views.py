from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.conf import settings
from .utils import make_secure_request
from .permissions import SafeS1OrS2Permission
import requests
import logging

logger = logging.getLogger(__name__)

class TriggerVerificationView(APIView):
    """
    Triggers the secure API call to Service 2 to verify a token.
    """
    def post(self, request, *args, **kwargs):
        token = request.data.get('token', 'default-dev-token-xyz')
        payload = {'token': token}
        
        # Path MUST match the exact HTTP request path expected by Service 2 for HMAC calculation
        path = '/api/v1/verify-token/'
        
        logger.info(f"Triggering verification for token '{token}' to Service 2...")
        
        try:
            response = make_secure_request(
                method='POST',
                url=settings.SERVICE2_URL,
                path=path,
                json_data=payload
            )
            
            try:
                response_json = response.json()
            except ValueError:
                response_json = {'raw_content': response.text}
                
            return Response({
                'status': 'triggered',
                'service2_status_code': response.status_code,
                'service2_response': response_json
            }, status=status.HTTP_200_OK if response.status_code == 200 else status.HTTP_400_BAD_REQUEST)
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Error communicating with Service 2: {e}")
            return Response({
                'error': 'Failed to connect to Service 2',
                'details': str(e)
            }, status=status.HTTP_502_BAD_GATEWAY)


class NotificationWebhookView(APIView):
    """
    Webhook endpoint for receiving notifications from Service 2.
    Protected by SafeS1OrS2Permission.
    """
    permission_classes = [SafeS1OrS2Permission]

    def post(self, request, *args, **kwargs):
        event = request.data.get('event')
        data = request.data.get('data')
        
        if not event:
            return Response({
                'error': 'Event parameter is required.'
            }, status=status.HTTP_400_BAD_REQUEST)
            
        logger.info(f"Webhook notification received: Event='{event}', Data={data}")
        
        return Response({
            'status': 'received',
            'event': event,
            'client_dn': request.META.get('HTTP_X_SSL_CLIENT_DN', 'N/A'),
            'client_ip': request.META.get('HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR'))
        }, status=status.HTTP_200_OK)
