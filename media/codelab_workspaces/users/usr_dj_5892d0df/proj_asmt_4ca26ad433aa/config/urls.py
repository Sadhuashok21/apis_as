from django.urls import include, path
from posts import views as post_views

urlpatterns = [
    path("", post_views.blog_home, name="blog-home"),
    path("api/", include("posts.urls")),
]
