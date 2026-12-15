from django.urls import path, include
from . import views

urlpatterns = [

    # 2.0932
    path('2_093/blueprints', views.blueprints, name="blueprints"),
    path('2_093/blueprint', views.inner_bp, name="blueprint"),
    path('2_093/plawor', views.plawor, name="plawor"),
    path('2_093/mods', views.mods, name="mods"),

    path('2_093/feature', views.feature, name="feature"),

    # pages
    path('2_093/blueprint_page', views.page, name="blue_page"),
    path('2_093/pla_page', views.pla_page, name="pla_page"),
    # pages end

    # account and signin 
    path('2_093/profile', views.profile, name="profile"),
    path('2_093/create_account_pass', views.create_account_pass, name="create_account_pass"),
    path('2_093/change_password', views.change_password, name="change_password"),
    path('2_093/signin', views.signin, name="signin"),
    path('2_093/create_account', views.create_account, name="create_account"),
    # account and signin end

    # 2.093 end


    # 2.1 start

    path('2_1/blueprints', views.blueprints_2_1, name="blueprints_2_1"),
    path('2_1/blueprints/random', views.random_blueprints_2_1, name="random"),
    path('2_1/planets', views.planets_2_1, name="planets_2_1"),
    path('2_1/mods', views.mods_2_1, name="mods_2_1"),
    path('2_1/categories', views.categories_2_1, name="categories_2_1"),
    path('2_1/blueprints/bp', views.inner_bp, name="inner_bp"),

    path('2_1/search', views.search_2_1, name="search_2_1"),
    path('2_1/blueprint_page', views.page, name="blue_page_2_1"),
    path('2_1/inner_cat', views.inner_cat_2_1, name="inner_cat_2_1"),

    path('2_1/insert_dlv', views.insert_dlv, name="2_1_insert_dlv"),
    
    path('insert_dlv', views.insert_dlv, name="insert_dlv"),


    # 2.100 start 
    path('2_100/home_blue', views.home_blue_2_100, name="home_blue_2_100"),
    path('2_100/home_pla', views.home_pla_2_100, name="home_pla_2_100"),
    path('2_100/home_cat', views.home_cat_2_100, name="home_cat_2_100"),
    path('like_blueprint', views.like, name="like_blueprint"),
    path('check_like', views.check_like, name="check_like"),

    # 2.2 start (position-ordered & user uploaded blueprints with views)
    path('2_2/blueprints', views.blueprints_2_2, name="blueprints_2_2"),
    path('2_2/planets', views.planets_2_2, name="planets_2_2"),
    path('2_2/mods', views.mods_2_2, name="mods_2_2"),
    path('2_2/blueprints/bp', views.inner_bp, name="inner_bp_2_2"),
    path('2_2/user_blueprints', views.user_blueprints_2_2, name="user_blueprints_2_2"),
    path('2_2/ad_report', views.store_ad_serving_report, name="store_ad_serving_report"),
    path('2_2/ad_reports', views.list_ad_serving_reports, name="list_ad_serving_reports"),
    path('ad_report', views.store_ad_serving_report, name="ad_report"),



    # extra 
    path('2_1/favorites', views.favorites_2_1, name="favorites"),
        
    path('fcm', views.device_fcm, name="fcm"),


    path('upload/', views.Upload.as_view(), name="upload"),


    path('ser/', views.BPSerializers.as_view(), name="ser"),

    # Comments endpoints
    path('get_comments', views.get_comments, name="get_comments"),
    path('add_comment', views.add_comment, name="add_comment"),
    path('edit_comment', views.edit_comment, name="edit_comment"),
    path('delete_comment', views.delete_comment, name="delete_comment"),
    path('like_comment', views.like_comment, name="like_comment"),

]
