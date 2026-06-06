import logging
from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework.views import APIView
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework import status
from .serializers import UserRegisterSerializer, UserSerializer
from .tasks import create_remote_wallet_task
from .permissions import SafeS1OrS2Permission

logger = logging.getLogger(__name__)
User = get_user_model()

class UserRegisterView(APIView):
    """
    Handles user registration and schedules background Celery task to request a wallet from the Wallet API.
    """
    def post(self, request, *args, **kwargs):
        serializer = UserRegisterSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()
            logger.info(f"User registered successfully: {user.username} (ID: {user.id})")
            
            # Enqueue Celery task to make outgoing mTLS/HMAC call to create wallet
            create_remote_wallet_task.delay(user.id)
            
            return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class UserListView(ListAPIView):
    """
    Returns a paginated list of all users.
    """
    queryset = User.objects.all().order_by('id')
    serializer_class = UserSerializer


class UserWebhookView(APIView):
    """
    Secure Webhook endpoint called by Wallet API.
    Protected by SafeS1OrS2Permission (enforcing mTLS cert verification, client IP whitelist, and HMAC check).
    """
    permission_classes = [SafeS1OrS2Permission]

    def post(self, request, *args, **kwargs):
        event = request.data.get('event')
        event_data = request.data.get('data', {})
        
        if event != 'transaction.completed':
            logger.warning(f"Webhook received unknown event: {event}")
            return Response({'error': f"Unknown event type: {event}"}, status=status.HTTP_400_BAD_REQUEST)
            
        user_id = event_data.get('user_id')
        transaction_date = event_data.get('transaction_date')
        
        if not user_id or not transaction_date:
            return Response({'error': 'Missing user_id or transaction_date in event data.'}, status=status.HTTP_400_BAD_REQUEST)
            
        logger.info(f"Received secure webhook: Transaction completed for User ID {user_id} at {transaction_date}")
        
        try:
            with transaction.atomic():
                # Lock row using select_for_update to prevent concurrent update anomalies
                user = User.objects.select_for_update().get(id=user_id)
                user.last_transaction_date = transaction_date
                user.save()
                
            logger.info(f"Successfully updated last_transaction_date to {transaction_date} for user {user.username}")
            return Response({'status': 'processed', 'username': user.username}, status=status.HTTP_200_OK)
            
        except User.DoesNotExist:
            logger.error(f"Webhook error: User ID {user_id} not found in database.")
            return Response({'error': f"User with ID {user_id} does not exist."}, status=status.HTTP_404_NOT_FOUND)
