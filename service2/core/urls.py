from django.urls import path
from .views import VerifyTokenView, TriggerWebhookView

urlpatterns = [
    path('api/v1/verify-token/', VerifyTokenView.as_view(), name='verify-token'),
    path('api/v1/trigger-webhook/', TriggerWebhookView.as_view(), name='trigger-webhook'),
]
