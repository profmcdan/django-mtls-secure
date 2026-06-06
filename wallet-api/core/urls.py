from django.urls import path
from .views import WalletCreateView, TransactionView

urlpatterns = [
    path('api/v1/wallets/create/', WalletCreateView.as_view(), name='wallet-create'),
    path('api/v1/wallets/transaction/', TransactionView.as_view(), name='wallet-transaction'),
]
