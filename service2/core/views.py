from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.conf import settings
from .permissions import SafeS1OrS2Permission
from .utils import make_secure_request
import requests
import logging

logger = logging.getLogger(__name__)

class VerifyTokenView(APIView):
    """
    Endpoint called by Service 1 to verify a security token.
    Protected by SafeS1OrS2Permission class.
    """
    permission_classes = [SafeS1OrS2Permission]

    def post(self, request, *args, **kwargs):
        token = request.data.get('token')
        
        if not token:
            return Response({
                'error': 'Token parameter is required.'
            }, status=status.HTTP_400_BAD_REQUEST)
            
        logger.info(f"Successfully verified token: '{token}' under secure channel.")
        
        return Response({
            'status': 'verified',
            'token': token,
            'client_dn': request.META.get('HTTP_X_SSL_CLIENT_DN', 'N/A'),
            'client_ip': request.META.get('HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR'))
        }, status=status.HTTP_200_OK)


class TriggerWebhookView(APIView):
    """
    Triggers the secure API call (webhook) to Service 1.
    """
    def post(self, request, *args, **kwargs):
        event = request.data.get('event', 'user.created')
        event_data = request.data.get('data', {'user_id': 42, 'username': 'alice'})
        
        payload = {
            'event': event,
            'data': event_data
        }
        
        # Path MUST match the exact HTTP request path expected by Service 1 for HMAC calculation
        path = '/api/v1/notification/webhook/'
        
        logger.info(f"Triggering webhook event '{event}' to Service 1...")
        
        try:
            response = make_secure_request(
                method='POST',
                url=settings.SERVICE1_URL,
                path=path,
                json_data=payload
            )
            
            try:
                response_json = response.json()
            except ValueError:
                response_json = {'raw_content': response.text}
                
            return Response({
                'status': 'triggered',
                'service1_status_code': response.status_code,
                'service1_response': response_json
            }, status=status.HTTP_200_OK if response.status_code == 200 else status.HTTP_400_BAD_REQUEST)
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Error communicating with Service 1 Webhook: {e}")
            return Response({
                'error': 'Failed to connect to Service 1 Webhook',
                'details': str(e)
            }, status=status.HTTP_502_BAD_GATEWAY)
