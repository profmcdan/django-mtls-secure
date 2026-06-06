import logging
import random
from django.db import transaction as db_transaction
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from .models import Wallet, Transaction
from .serializers import WalletSerializer, TransactionSerializer
from .permissions import SafeS1OrS2Permission
from .tasks import send_transaction_webhook_task

logger = logging.getLogger(__name__)

class WalletCreateView(APIView):
    """
    Handles wallet creation and retrieval.
    Protected by SafeS1OrS2Permission.
    """
    permission_classes = [SafeS1OrS2Permission]

    def get(self, request, *args, **kwargs):
        user_id = request.query_params.get('user_id')
        if not user_id:
            return Response({'error': 'user_id is required.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            wallet = Wallet.objects.get(user_id=user_id)
            return Response(WalletSerializer(wallet).data, status=status.HTTP_200_OK)
        except Wallet.DoesNotExist:
            return Response({'error': 'Wallet not found.'}, status=status.HTTP_404_NOT_FOUND)

    def post(self, request, *args, **kwargs):
        user_id = request.data.get('user_id')
        if not user_id:
            return Response({'error': 'user_id is required.'}, status=status.HTTP_400_BAD_REQUEST)
            
        # Check if wallet already exists for user
        if Wallet.objects.filter(user_id=user_id).exists():
            wallet = Wallet.objects.get(user_id=user_id)
            return Response(WalletSerializer(wallet).data, status=status.HTTP_200_OK)

        # Generate unique 10-digit account number (starting with 10)
        account_number = None
        while True:
            temp_acc = f"10{random.randint(10000000, 99999999)}"
            if not Wallet.objects.filter(account_number=temp_acc).exists():
                account_number = temp_acc
                break
                
        logger.info(f"Generating secure wallet for user ID {user_id} with Account Number: {account_number}")
        
        wallet = Wallet.objects.create(
            user_id=user_id,
            account_number=account_number,
            balance=0.00
        )
        
        return Response(WalletSerializer(wallet).data, status=status.HTTP_201_CREATED)


class TransactionView(APIView):
    """
    Exposes API to Credit and Debit a wallet.
    Performs atomic select_for_update() row locking to prevent race conditions during concurrent requests.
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
                # Acquire a row lock on the specific wallet to serialize concurrent updates
                wallet = Wallet.objects.select_for_update().get(account_number=account_number)
                
                if tx_type == 'DEBIT':
                    if wallet.balance < amount:
                        logger.warning(f"Failed transaction: Insufficient funds on account {account_number}. Balance: {wallet.balance}, Requested: {amount}")
                        return Response({
                            'error': 'Insufficient funds.',
                            'balance': str(wallet.balance)
                        }, status=status.HTTP_400_BAD_REQUEST)
                    wallet.balance -= amount
                elif tx_type == 'CREDIT':
                    wallet.balance += amount
                
                wallet.save()
                
                # Create the transaction log entry
                tx = Transaction.objects.create(
                    wallet=wallet,
                    type=tx_type,
                    amount=amount,
                    reference=reference
                )
                
            logger.info(f"Successfully processed {tx_type} transaction on account {account_number} (Ref: {reference})")
            
            # Dispatch Celery task to notify User API about the transaction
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
            logger.error(f"Transaction failed: Account number {account_number} does not exist.")
            return Response({'error': f"Wallet with account number {account_number} does not exist."}, status=status.HTTP_404_NOT_FOUND)
        except Exception as e:
            logger.error(f"Failed transaction processing for Ref {reference}: {e}")
            return Response({'error': 'Failed to process transaction.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
