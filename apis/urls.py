"""
URL configuration for apis project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from . import views
from . import admin_views
from . import admin_accounts_views
from . import admin_notifications_views
from skiltrix import payments_admin
from skiltrix.admin import company_assessments_dashboard_view
from transporthub import admin_api as th_admin_api
from django.conf import settings
from django.conf.urls.static import static

from cms.views import generate_sitemap_xml, generate_robots_txt


ADS_TXT_CONTENT = "google.com, pub-8687126461256058, DIRECT, f08c47fec0942fa0\n"

urlpatterns = [
    path('admin/company-assessments-dashboard/', admin.site.admin_view(company_assessments_dashboard_view), name="company-assessments-dashboard"),
    path('', views.index, name="index"),
    path('sitemap.xml', generate_sitemap_xml, name="sitemap_xml"),
    path('robots.txt', generate_robots_txt, name="robots_txt"),

    # Public Content Management System REST APIs
    path('api/content/', include('cms.urls')),

    # SkilTrix Dynamic Course Page Builder (Gutenberg / CMS) APIs
    path('api/admin/cms/', include('skiltrix.cms_urls')),
    path('api/cms/', include('skiltrix.cms_urls')),

    # Authenticated SkilTrix administration for compiler pricing and coupons
    path('api/admin/compiler-pricing/', payments_admin.product_config, name="compiler-product-config"),
    path('api/admin/compiler-coupons/', payments_admin.coupon_management, name="compiler-coupons"),
    path('api/admin/compiler-coupons/<int:coupon_id>/', payments_admin.coupon_management, name="compiler-coupon-detail"),
    path('api/admin/compiler-payment-report/', payments_admin.payment_report, name="compiler-payment-report"),

    # Admin Accounts & Privilege Management Endpoints
    path('api/admin/accounts/', admin_accounts_views.admin_accounts, name="admin_accounts"),
    path('api/admin/accounts/promote/', admin_accounts_views.admin_account_promote, name="admin_account_promote"),
    path('api/admin/accounts/search-users/', admin_accounts_views.admin_search_users, name="admin_search_users"),
    path('api/admin/accounts/<str:user_id>/', admin_accounts_views.admin_account_detail, name="admin_account_detail"),

    # Admin Management REST API Endpoints
    path('api/admin/stats/', admin_views.get_admin_stats, name="admin_stats"),
    path('api/admin/analytics/', admin_views.get_admin_analytics, name="admin_analytics"),
    path('api/admin/skiltrix/activity-analytics/', admin_views.get_skiltrix_activity_analytics, name="admin_skiltrix_activity_analytics"),
    path('api/admin/users/', admin_views.admin_users, name="admin_users"),
    path('api/admin/users/<int:user_id>/', admin_views.admin_users, name="admin_user_detail"),
    path('api/admin/logs/', admin_views.admin_logs, name="admin_logs"),
    path('api/admin/blueprints/', admin_views.admin_blueprints, name="admin_blueprints"),
    path('api/admin/blueprints/<str:bp_id>/', admin_views.admin_blueprints, name="admin_blueprint_detail"),
    path('api/admin/blueprints/<str:bp_id>/images/', admin_views.admin_blueprint_images, name="admin_blueprint_images"),
    path('api/admin/database/tables/', admin_views.admin_database_tables, name="admin_database_tables"),
    path('api/admin/database/tables/<str:table_name>/', admin_views.admin_database_table_data, name="admin_database_table_data"),
    path('api/admin/categories/', admin_views.admin_categories, name="admin_categories"),
    path('api/admin/categories/<str:cat_id>/', admin_views.admin_categories, name="admin_categories_detail"),
    path('api/admin/transport_hub/', th_admin_api.admin_transport_hub, name="admin_transport_hub"),
    path('api/admin/transport_hub/import-json/', th_admin_api.admin_transport_import_json, name="admin_transport_import_json"),
    path('api/admin/transport_hub/export/', th_admin_api.admin_transport_export, name="admin_transport_export"),
    path('api/admin/transport_hub/stations/', th_admin_api.admin_transport_stations, name="admin_transport_stations"),
    path('api/admin/transport_hub/stations/<int:station_id>/', th_admin_api.admin_transport_stations, name="admin_transport_station_detail"),
    path('api/admin/transport_hub/trains/', th_admin_api.admin_transport_trains, name="admin_transport_trains"),
    path('api/admin/transport_hub/trains/<int:train_id>/', th_admin_api.admin_transport_trains, name="admin_transport_train_detail"),
    path('api/admin/transport_hub/operating-days/', th_admin_api.admin_transport_operating_days, name="admin_transport_operating_days"),
    path('api/admin/transport_hub/operating-days/<int:day_id>/', th_admin_api.admin_transport_operating_days, name="admin_transport_operating_day_detail"),
    path('api/admin/transport_hub/accommodations/', th_admin_api.admin_transport_accommodations, name="admin_transport_accommodations"),
    path('api/admin/transport_hub/accommodations/<int:accom_id>/', th_admin_api.admin_transport_accommodations, name="admin_transport_accommodation_detail"),
    path('api/admin/transport_hub/train-accommodations/', th_admin_api.admin_transport_train_accommodations, name="admin_transport_train_accommodations"),
    path('api/admin/transport_hub/train-accommodations/<int:ta_id>/', th_admin_api.admin_transport_train_accommodations, name="admin_transport_train_accommodation_detail"),
    path('api/admin/transport_hub/stops/', th_admin_api.admin_transport_stops, name="admin_transport_stops"),
    path('api/admin/transport_hub/stops/<int:stop_id>/', th_admin_api.admin_transport_stops, name="admin_transport_stop_detail"),
    path('api/admin/contacts/', admin_views.admin_contact_submissions, name="admin_contact_submissions"),
    path('api/admin/contacts/<int:submission_id>/', admin_views.admin_contact_submissions, name="admin_contact_submission_detail"),
    path('api/admin/notifications/', admin_notifications_views.admin_notifications, name="admin_notifications"),
    path('api/admin/notifications/mark-all-read/', admin_notifications_views.admin_notifications_mark_all_read, name="admin_notifications_mark_all_read"),
    path('api/admin/notifications/<str:task_id>/', admin_notifications_views.admin_notifications, name="admin_notification_detail"),


    # Central Accounts & SSO Identity System
    path('api/accounts/', include('accounts.urls')),

    # spaceflight Simulator
    path('apps/sfs/', include('sfs.urls'), name="sfs"),

    path('apps/skiltrix/', include('skiltrix.urls'), name="skiltrix"),

    path('insertions/sfs_insert', views.insert_sfs_app, name="sfs_insert"),
    path('insertions/sfs_error', views.error_sfs_app, name="error_sfs"),

    path('signin/', views.signin, name="signin"),
    path('signup/forgot_password', views.forgot_password_i, name="forgot_password_i"),
    path('signup/', views.signup, name="signup"),
    path('signup/check_username', views.check_username, name="check_username"),
    path('signup/otp', views.otp_i, name="otp_i"),
    path('signup/check_mail', views.check_mail, name="check_mail"),
    path('signup/check_signin', views.check_signin, name="check_signin"),
    path('fcm', views.device_fcm, name="fcm"),
    path('attach_user_id/', views.attach_user_id, name="attach_user_id"),


    path('api/asai/', include("asai.urls")),
    path('asai/', include("asai.urls")),
    path('api/ai/', include("skiltrix_ai.urls")),
    path('transport/', include('transporthub.urls')),

] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)



handler404 = 'apis.views.er_404'
handler400 = 'apis.views.er_400'
handler401 = 'apis.views.er_401'
handler403 = 'apis.views.er_403'
handler408 = 'apis.views.er_408'
handler500 = 'apis.views.er_500'
handler502 = 'apis.views.er_502'
handler503 = 'apis.views.er_503'
handler504 = 'apis.views.er_504'
handler505 = 'apis.views.er_505'



