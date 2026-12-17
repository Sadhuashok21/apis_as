from django.urls import path
from . import cms_views

urlpatterns = [
    # Courses
    path("courses/", cms_views.cms_courses_api, name="cms-courses"),
    path("courses/<str:course_id>/", cms_views.cms_course_detail_api, name="cms-course-detail"),

    # Pages
    path("pages/", cms_views.cms_pages_api, name="cms-pages"),
    path("pages/<str:page_id>/", cms_views.cms_page_detail_api, name="cms-page-detail"),
    path("pages/<str:page_id>/publish/", cms_views.cms_publish_page_api, name="cms-page-publish"),
    path("pages/<str:page_id>/usage/", cms_views.cms_page_usage_api, name="cms-page-usage"),
    path("pages/<str:page_id>/attach/", cms_views.cms_page_attach_api, name="cms-page-attach"),
    path("pages/<str:page_id>/versions/", cms_views.cms_page_versions_api, name="cms-page-versions"),
    path("pages/<str:page_id>/rollback/", cms_views.cms_page_rollback_api, name="cms-page-rollback"),
    path("pages/<str:page_id>/duplicate/", cms_views.cms_page_duplicate_api, name="cms-page-duplicate"),

    # Modules, Learning Path Items & Progress
    path("courses/<str:course_id>/modules/", cms_views.cms_course_modules_api, name="cms-course-modules"),
    path("courses/<str:course_id>/attach-pages/", cms_views.cms_course_attach_pages_api, name="cms-course-attach-pages"),
    path("courses/<str:course_id>/attach-projects/", cms_views.cms_course_attach_projects_api, name="cms-course-attach-projects"),
    path("modules/<str:module_id>/", cms_views.cms_module_detail_api, name="cms-module-detail"),
    path("learning-items/<str:item_id>/", cms_views.cms_learning_item_delete_api, name="cms-learning-item-delete"),
    path("learning-items/<str:item_id>/move/", cms_views.cms_learning_item_move_api, name="cms-learning-item-move"),
    path("project-items/<str:item_id>/", cms_views.cms_project_item_delete_api, name="cms-project-item-delete"),
    path("project-items/<str:item_id>/move/", cms_views.cms_project_item_move_api, name="cms-project-item-move"),
    path("progress/toggle/", cms_views.cms_student_progress_toggle_api, name="cms-progress-toggle"),

    # Navigation & Hierarchy
    path("navigation/<str:course_id>/", cms_views.cms_navigation_tree_api, name="cms-navigation-tree"),

    # Media Library
    path("media/", cms_views.cms_media_api, name="cms-media"),
    path("media/<str:media_id>/", cms_views.cms_media_delete_api, name="cms-media-delete"),
]
