from django.urls import path
from .views import UserRegisterView, UserListView, UserWebhookView

urlpatterns = [
    path('api/v1/users/register/', UserRegisterView.as_view(), name='user-register'),
    path('api/v1/users/', UserListView.as_view(), name='user-list'),
    path('api/v1/users/webhook/', UserWebhookView.as_view(), name='user-webhook'),
]
