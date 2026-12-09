from django.db import models

class Users(models.Model):
    email=models.CharField(max_length=50)
    password=models.CharField(max_length=50)
    user_id=models.CharField(max_length=50,unique=True, null=False, blank=False)
    class Meta:
        db_table='Users'
        managed=True
