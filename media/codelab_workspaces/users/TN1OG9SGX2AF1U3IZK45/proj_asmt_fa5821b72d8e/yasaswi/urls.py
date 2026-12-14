from django.urls import path
from . import views
from .models import Yashu
urlpatterns=[
    path('',views.index),
    path('fun/',views.yasaswi),
    path("yas/",views.yas.as_view()),
    path("/api/db_data",views.yash),


    path('form/', views.form)
]