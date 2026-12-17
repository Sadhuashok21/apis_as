import os
from rest_framework import serializers

from .models import (
    AdminKnowledgeArticle,
    KnowledgeVersionHistory,
    TrainingJob,
    UnansweredQuestion,
    VerifiedQA,
)

ALLOWED_UPLOAD_EXTENSIONS = {".pdf", ".docx", ".txt", ".html", ".htm", ".md"}
MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB


def _clean_str_list(value) -> list[str]:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


class AdminKnowledgeArticleSerializer(serializers.ModelSerializer):
    created_by_name = serializers.SerializerMethodField()
    updated_by_name = serializers.SerializerMethodField()
    chunk_count = serializers.SerializerMethodField()

    class Meta:
        model = AdminKnowledgeArticle
        fields = [
            "article_id",
            "title",
            "category",
            "topic",
            "content",
            "tags",
            "programming_language",
            "difficulty",
            "source_type",
            "source_label",
            "original_filename",
            "file_size_bytes",
            "is_published",
            "processing_status",
            "error_message",
            "version",
            "chunk_count",
            "created_by_name",
            "updated_by_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "article_id",
            "original_filename",
            "file_size_bytes",
            "processing_status",
            "error_message",
            "version",
            "created_at",
            "updated_at",
        ]

    def get_created_by_name(self, obj):
        u = obj.created_by
        return getattr(u, "email", None) or getattr(u, "username", None) or ""

    def get_updated_by_name(self, obj):
        u = obj.updated_by
        return getattr(u, "email", None) or getattr(u, "username", None) or ""

    def get_chunk_count(self, obj):
        if obj.linked_page_id:
            return obj.linked_page.chunks.filter(is_active=True).count()
        return 0

    def validate_tags(self, value):
        return _clean_str_list(value)


def validate_uploaded_knowledge_file(file_obj) -> tuple[bool, str]:
    if not file_obj:
        return False, "No file provided."
    ext = os.path.splitext(file_obj.name or "")[1].lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        return False, f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}."
    if getattr(file_obj, "size", 0) > MAX_UPLOAD_SIZE_BYTES:
        return False, f"File exceeds maximum size of {MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)} MB."
    return True, ""


class VerifiedQASerializer(serializers.ModelSerializer):
    linked_article_id = serializers.CharField(source="linked_article.article_id", read_only=True, default=None)

    class Meta:
        model = VerifiedQA
        fields = [
            "qa_id",
            "question",
            "answer",
            "alternative_questions",
            "keywords",
            "tags",
            "category",
            "topic",
            "programming_language",
            "difficulty",
            "is_verified",
            "is_published",
            "linked_article_id",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["qa_id", "created_at", "updated_at"]

    def validate_alternative_questions(self, value):
        if isinstance(value, str):
            return [line.strip() for line in value.splitlines() if line.strip()]
        return _clean_str_list(value)

    def validate_keywords(self, value):
        return _clean_str_list(value)

    def validate_tags(self, value):
        return _clean_str_list(value)


class UnansweredQuestionSerializer(serializers.ModelSerializer):
    linked_article_id = serializers.CharField(source="linked_article.article_id", read_only=True, default=None)
    saved_as_qa_id = serializers.CharField(source="saved_as_qa.qa_id", read_only=True, default=None)

    class Meta:
        model = UnansweredQuestion
        fields = [
            "record_id",
            "question",
            "conversation_context",
            "retrieved_references",
            "similarity_scores",
            "ai_response",
            "failure_reason",
            "category",
            "programming_language",
            "status",
            "resolved_answer",
            "linked_article_id",
            "saved_as_qa_id",
            "resolved_at",
            "created_at",
        ]


class TrainingJobSerializer(serializers.ModelSerializer):
    target_article_id = serializers.CharField(source="target_article.article_id", read_only=True, default=None)
    target_article_title = serializers.CharField(source="target_article.title", read_only=True, default="")

    class Meta:
        model = TrainingJob
        fields = [
            "job_id",
            "job_type",
            "status",
            "target_article_id",
            "target_article_title",
            "total_items",
            "processed_items",
            "failed_items",
            "progress_percent",
            "error_message",
            "log_summary",
            "started_at",
            "finished_at",
        ]


class KnowledgeVersionHistorySerializer(serializers.ModelSerializer):
    changed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = KnowledgeVersionHistory
        fields = [
            "id",
            "entity_type",
            "entity_id",
            "version",
            "action",
            "title_snapshot",
            "audit_note",
            "changed_by_name",
            "created_at",
        ]

    def get_changed_by_name(self, obj):
        u = obj.changed_by
        return getattr(u, "email", None) or getattr(u, "username", None) or "System"
