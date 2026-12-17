from django.urls import path
from . import views

urlpatterns = [
    path("chat/", views.SkilTrixAIChatView.as_view(), name="skiltrix-ai-chat"),
    path("conversations/", views.SkilTrixAIConversationListView.as_view(), name="skiltrix-ai-conversations"),
    path("conversations/<str:conversation_id>/", views.SkilTrixAIConversationDetailView.as_view(), name="skiltrix-ai-conversation-detail"),
    path("feedback/", views.SkilTrixAIFeedbackView.as_view(), name="skiltrix-ai-feedback"),
    path("sources/", views.SkilTrixAISourcesView.as_view(), name="skiltrix-ai-sources"),

    # Admin Knowledge Management
    path("admin/crawl-status/", views.SkilTrixAIAdminCrawlStatusView.as_view(), name="skiltrix-ai-admin-crawl-status"),
    path("admin/start-crawl/", views.SkilTrixAIAdminStartCrawlView.as_view(), name="skiltrix-ai-admin-start-crawl"),
    path("admin/reindex/", views.SkilTrixAIAdminReindexView.as_view(), name="skiltrix-ai-admin-reindex"),
    path("admin/indexed-pages/", views.SkilTrixAIAdminIndexedPagesView.as_view(), name="skiltrix-ai-admin-indexed-pages"),
    path("admin/indexed-pages/<str:page_id>/", views.SkilTrixAIAdminPageDetailView.as_view(), name="skiltrix-ai-admin-page-detail"),
    path("admin/debug-logs/", views.SkilTrixAIAdminDebugLogsView.as_view(), name="skiltrix-ai-admin-debug-logs"),

    # Admin AI Training Center (Phase 2+)
    path("admin/articles/", views.SkilTrixAIAdminArticlesView.as_view(), name="skiltrix-ai-admin-articles"),
    path("admin/articles/<str:article_id>/", views.SkilTrixAIAdminArticleDetailView.as_view(), name="skiltrix-ai-admin-article-detail"),
    path("admin/articles/<str:article_id>/train/", views.SkilTrixAIAdminArticleTrainView.as_view(), name="skiltrix-ai-admin-article-train"),
    path("admin/train-pending/", views.SkilTrixAIAdminTrainPendingView.as_view(), name="skiltrix-ai-admin-train-pending"),
    path("admin/qas/", views.SkilTrixAIAdminQAListCreateView.as_view(), name="skiltrix-ai-admin-qas"),
    path("admin/qas/<str:qa_id>/", views.SkilTrixAIAdminQADetailView.as_view(), name="skiltrix-ai-admin-qa-detail"),
    path("admin/training-jobs/", views.SkilTrixAIAdminTrainingJobsView.as_view(), name="skiltrix-ai-admin-training-jobs"),
    path("admin/version-history/", views.SkilTrixAIAdminVersionHistoryView.as_view(), name="skiltrix-ai-admin-version-history"),
    path("admin/unanswered/", views.SkilTrixAIAdminUnansweredListView.as_view(), name="skiltrix-ai-admin-unanswered"),
    path("admin/unanswered/<str:record_id>/resolve/", views.SkilTrixAIAdminUnansweredResolveView.as_view(), name="skiltrix-ai-admin-unanswered-resolve"),
    path("admin/unanswered/<str:record_id>/retest/", views.SkilTrixAIAdminUnansweredRetestView.as_view(), name="skiltrix-ai-admin-unanswered-retest"),
    path("admin/playground/test/", views.SkilTrixAIAdminPlaygroundTestView.as_view(), name="skiltrix-ai-admin-playground-test"),
    path("admin/analytics/", views.SkilTrixAIAdminAnalyticsView.as_view(), name="skiltrix-ai-admin-analytics"),
]
