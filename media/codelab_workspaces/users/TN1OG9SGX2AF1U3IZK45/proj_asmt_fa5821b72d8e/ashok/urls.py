from django.urls import path
from . import views
urlpatterns=[
    path("",views.ashok,name="ashok"),
    path("ashok1/",views.ashok1.as_view(),name="ashok1"),
    path("dummy/",views.dummy,name="dummy"),
    path("dummy1/",views.dummy1,name="dummy1"),
    ]