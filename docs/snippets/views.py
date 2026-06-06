import logging
from django.db import transaction as db_transaction
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from .models import Wallet, Transaction
from .serializers import TransactionSerializer
from .tasks import send_transaction_webhook_task

logger = logging.getLogger(__name__)

class TransactionView(APIView):
    """
    Handles secure ledger entries (CREDIT/DEBIT).
    Enforces row locking via select_for_update() inside an atomic transaction.
    """
    def post(self, request, *args, **kwargs):
        serializer = TransactionSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
            
        account_number = serializer.validated_data['account_number']
        tx_type = serializer.validated_data['type']
        amount = serializer.validated_data['amount']
        reference = serializer.validated_data['reference']
        
        try:
            with db_transaction.atomic():
                # Acquire exclusive row-level lock on the specific wallet
                # Blocks concurrent updates to this account until transaction commits
                wallet = Wallet.objects.select_for_update().get(account_number=account_number)
                
                if tx_type == 'DEBIT':
                    if wallet.balance < amount:
                        logger.warning(f"Overdraft block: Account {account_number}. Balance: {wallet.balance}, Requested: {amount}")
                        return Response({
                            'error': 'Insufficient funds.',
                            'balance': str(wallet.balance)
                        }, status=status.HTTP_400_BAD_REQUEST)
                    wallet.balance -= amount
                elif tx_type == 'CREDIT':
                    wallet.balance += amount
                
                wallet.save()
                
                # Create the transaction ledger entry
                tx = Transaction.objects.create(
                    wallet=wallet,
                    type=tx_type,
                    amount=amount,
                    reference=reference
                )
                
            logger.info(f"Successfully processed {tx_type} for account {account_number} (Ref: {reference})")
            
            # Dispatch Celery task to deliver transaction webhook back to User API
            send_transaction_webhook_task.delay(wallet.user_id, tx.created_at.isoformat())
            
            return Response({
                'status': 'success',
                'account_number': wallet.account_number,
                'balance': str(wallet.balance),
                'transaction': {
                    'id': tx.id,
                    'type': tx.type,
                    'amount': str(tx.amount),
                    'reference': tx.reference,
                    'created_at': tx.created_at.isoformat()
                }
            }, status=status.HTTP_200_OK)
            
        except Wallet.DoesNotExist:
            logger.error(f"Transaction failed: Account {account_number} not found.")
            return Response({'error': f"Wallet with account number {account_number} does not exist."}, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Transaction error for Ref {reference}: {e}")
            return Response({'error': 'Failed to process transaction.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
