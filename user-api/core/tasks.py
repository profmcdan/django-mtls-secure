import logging
from celery import shared_task
from django.conf import settings
from django.contrib.auth import get_user_model
from .utils import make_secure_request
import requests

logger = logging.getLogger(__name__)
User = get_user_model()

@shared_task(bind=True, max_retries=3, default_retry_delay=5)
def create_remote_wallet_task(self, user_id):
    """
    Asynchronously invokes the Wallet API to create a wallet for the newly registered user.
    """
    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        logger.error(f"Cannot create remote wallet: User ID {user_id} does not exist.")
        return
        
    payload = {
        'user_id': user.id
    }
    
    # Path MUST match the exact HTTP request path expected by Wallet API for HMAC signature verification
    path = '/api/v1/wallets/create/'
    
    logger.info(f"Sending async wallet creation request for user '{user.username}' (ID: {user.id})...")
    
    try:
        response = make_secure_request(
            method='POST',
            url=settings.WALLET_API_URL,
            path=path,
            json_data=payload
        )
        
        if response.status_code == 200 or response.status_code == 201:
            logger.info(f"Successfully created wallet for user {user.id}. Response: {response.text}")
            return response.json()
        else:
            logger.error(f"Failed to create wallet. Status: {response.status_code}, Response: {response.text}")
            # Retry if it's a transient server error
            if response.status_code >= 500:
                raise self.retry(exc=Exception(f"Remote server returned status {response.status_code}"))
                
    except requests.exceptions.RequestException as e:
        logger.error(f"Connection error requesting wallet creation for user {user.id}: {e}")
        raise self.retry(exc=e)
