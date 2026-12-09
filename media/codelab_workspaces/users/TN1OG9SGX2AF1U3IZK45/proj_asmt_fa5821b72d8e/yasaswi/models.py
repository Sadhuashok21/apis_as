from django.db import models

class Yashu(models.Model):
    name=models.CharField(max_length=30)
    nick_name=models.CharField(max_length=20)
    roll_no=models.CharField(max_length=30,unique=True,null=False,blank=False)
    class Meta:
        db_table='Yashu'
        managed=True
