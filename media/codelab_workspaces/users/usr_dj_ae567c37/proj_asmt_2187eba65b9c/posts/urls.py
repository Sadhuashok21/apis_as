from django.urls import path
from . import views

urlpatterns = [
    path("posts/", views.posts_collection, name="posts-collection"),
]
