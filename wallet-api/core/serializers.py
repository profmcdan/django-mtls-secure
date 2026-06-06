from rest_framework import serializers
from .models import Wallet, Transaction

class WalletSerializer(serializers.ModelSerializer):
    class Meta:
        model = Wallet
        fields = ('id', 'user_id', 'account_number', 'balance', 'created_at')


class TransactionSerializer(serializers.ModelSerializer):
    account_number = serializers.CharField(write_only=True)
    
    class Meta:
        model = Transaction
        fields = ('id', 'account_number', 'type', 'amount', 'reference', 'created_at')

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("Amount must be greater than zero.")
        return value
