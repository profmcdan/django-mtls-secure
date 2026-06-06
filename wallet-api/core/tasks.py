import logging
from celery import shared_task
from django.conf import settings
from .utils import make_secure_request
import requests

logger = logging.getLogger(__name__)

@shared_task(bind=True, max_retries=3, default_retry_delay=5)
def send_transaction_webhook_task(self, user_id, transaction_date_str):
    """
    Asynchronously sends a secure webhook callback notification to User API
    after a wallet transaction completes, to update the user's last_transaction_date.
    """
    payload = {
        'event': 'transaction.completed',
        'data': {
            'user_id': user_id,
            'transaction_date': transaction_date_str
        }
    }
    
    # Path MUST match the exact HTTP request path expected by User API for HMAC validation
    path = '/api/v1/users/webhook/'
    
    logger.info(f"Sending async webhook for user ID {user_id} (date: {transaction_date_str}) to User API...")
    
    try:
        response = make_secure_request(
            method='POST',
            url=settings.USER_API_WEBHOOK_URL,
            path=path,
            json_data=payload
        )
        
        if response.status_code == 200 or response.status_code == 204:
            logger.info(f"Webhook delivered successfully for user ID {user_id}. Response: {response.text}")
            return response.json()
        else:
            logger.error(f"Failed to deliver webhook. Status: {response.status_code}, Response: {response.text}")
            if response.status_code >= 500:
                raise self.retry(exc=Exception(f"Remote server returned status {response.status_code}"))
                
    except requests.exceptions.RequestException as e:
        logger.error(f"Connection error delivering webhook for user ID {user_id}: {e}")
        raise self.retry(exc=e)
