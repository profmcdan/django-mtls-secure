from django.urls import path
from .views import TriggerVerificationView, NotificationWebhookView

urlpatterns = [
    path('api/v1/trigger-verification/', TriggerVerificationView.as_view(), name='trigger-verification'),
    path('api/v1/notification/webhook/', NotificationWebhookView.as_view(), name='notification-webhook'),
]
