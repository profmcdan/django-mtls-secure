from django.contrib.auth.models import AbstractUser
from django.db import models

class User(AbstractUser):
    """
    Custom User Model containing registration details and tracking the last transaction date.
    """
    last_transaction_date = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.username
