from django.db import models

class Wallet(models.Model):
    """
    Represents a client wallet linked to a remote User ID.
    """
    user_id = models.IntegerField(unique=True) # References User ID in User API
    account_number = models.CharField(max_length=20, unique=True)
    balance = models.DecimalField(max_digits=15, decimal_places=2, default=0.00)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Wallet {self.account_number} (User: {self.user_id}, Balance: {self.balance})"


class Transaction(models.Model):
    """
    Tracks transactions (credits & debits) applied to wallets.
    """
    TRANSACTION_TYPES = (
        ('CREDIT', 'Credit'),
        ('DEBIT', 'Debit'),
    )
    
    wallet = models.ForeignKey(Wallet, on_delete=models.CASCADE, related_name='transactions')
    type = models.CharField(max_length=10, choices=TRANSACTION_TYPES)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    reference = models.CharField(max_length=100, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Tx {self.reference} | {self.type} of {self.amount} on Account {self.wallet.account_number}"
