import logging
from celery import shared_task
from django.conf import settings
from django.contrib.auth import get_user_model
from .utils import make_secure_request
import requests

logger = logging.getLogger(__name__)
User = get_user_model()

@shared_task(bind=True, max_retries=5, default_retry_delay=10)
def create_remote_wallet_task(self, user_id):
    """
    Asynchronously invokes the Wallet API to create a wallet for the newly registered user.
    Uses exponential backoff for network or server errors.
    """
    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        logger.error(f"Task aborting: User ID {user_id} does not exist.")
        return
        
    payload = {'user_id': user.id}
    path = '/api/v1/wallets/create/'
    
    logger.info(f"Triggering async wallet creation for user '{user.username}' (ID: {user.id})")
    
    try:
        response = make_secure_request(
            method='POST',
            url=settings.WALLET_API_URL,
            path=path,
            json_data=payload
        )
        
        if response.status_code in [200, 201]:
            logger.info(f"Wallet successfully provisioned for user {user.id}. Response: {response.text}")
            return response.json()
        else:
            logger.error(f"Failed to create wallet. Status: {response.status_code}, Response: {response.text}")
            if response.status_code >= 500:
                raise self.retry(exc=Exception(f"Wallet API returned status code {response.status_code}"))
                
    except requests.exceptions.RequestException as e:
        logger.error(f"Network error during wallet creation request: {e}")
        raise self.retry(exc=e)
