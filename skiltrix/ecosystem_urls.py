from django.urls import path
from . import ecosystem_views

urlpatterns = [
    path("technologies/", ecosystem_views.TechnologyListCreateView.as_view(), name="eco-technologies"),
    path("technologies/<str:tech_id>/", ecosystem_views.TechnologyDetailView.as_view(), name="eco-technology-detail"),
    path("learning-paths/", ecosystem_views.LearningPathListCreateView.as_view(), name="eco-learning-paths"),
    path("learning-paths/<str:path_key>/", ecosystem_views.LearningPathDetailView.as_view(), name="eco-learning-path-detail"),
    path("projects/", ecosystem_views.MarketplaceProjectListCreateView.as_view(), name="eco-projects"),
    path("projects/from-cms-page/", ecosystem_views.ProjectFromCmsPageView.as_view(), name="eco-project-from-cms"),
    path("projects/<str:project_key>/", ecosystem_views.MarketplaceProjectDetailView.as_view(), name="eco-project-detail"),
    path("projects/<str:project_key>/submit/", ecosystem_views.ProjectSubmitView.as_view(), name="eco-project-submit"),
    path("courses/<str:course_id>/", ecosystem_views.CourseEcosystemMetaView.as_view(), name="eco-course-meta"),
    path("recommendations/", ecosystem_views.SmartRecommendationView.as_view(), name="eco-recommendations"),
]
