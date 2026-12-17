import hashlib
import uuid
from django.conf import settings
from django.db import models


def _gen_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:14]}"


def gen_page_id() -> str:
    return _gen_id("pg")


def gen_chunk_id() -> str:
    return _gen_id("chk")


def gen_crawl_id() -> str:
    return _gen_id("crawl")


def gen_idx_id() -> str:
    return _gen_id("idx")


def gen_conv_id() -> str:
    return _gen_id("conv")


def gen_msg_id() -> str:
    return _gen_id("msg")


def gen_article_id() -> str:
    return _gen_id("art")


def gen_qa_id() -> str:
    return _gen_id("qa")


def gen_unans_id() -> str:
    return _gen_id("unans")


def gen_train_id() -> str:
    return _gen_id("trn")


def hash_text(value: str) -> str:
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


class CrawledPage(models.Model):
    CRAWL_STATUS_CHOICES = (
        ("pending", "Pending"),
        ("crawled", "Crawled"),
        ("unchanged", "Unchanged"),
        ("failed", "Failed"),
        ("removed", "Removed"),
    )
    SOURCE_TYPE_CHOICES = (
        ("web", "Web Crawl"),
        ("cms_page", "CMS Course Page"),
        ("tutorial", "Tutorial Lesson"),
        ("faq", "FAQ Entry"),
    )

    page_id = models.CharField(max_length=40, unique=True, default=gen_page_id, db_index=True)
    url = models.CharField(max_length=700)
    url_hash = models.CharField(max_length=64, unique=True, db_index=True)
    canonical_url = models.CharField(max_length=700, blank=True, default="")
    domain = models.CharField(max_length=255, db_index=True)
    source_type = models.CharField(max_length=20, choices=SOURCE_TYPE_CHOICES, default="web", db_index=True)
    http_status = models.IntegerField(null=True, blank=True)
    crawl_status = models.CharField(max_length=20, choices=CRAWL_STATUS_CHOICES, default="pending", db_index=True)
    content_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    raw_html = models.TextField(blank=True, default="")
    etag = models.CharField(max_length=255, blank=True, default="")
    last_modified_header = models.CharField(max_length=255, blank=True, default="")
    last_crawled_at = models.DateTimeField(null=True, blank=True, db_index=True)
    error_message = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "st_ai_crawled_pages"
        ordering = ["-updated_at"]

    def save(self, *args, **kwargs):
        if self.url and not self.url_hash:
            self.url_hash = hash_text(self.url)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.url} ({self.crawl_status})"


class ExtractedContent(models.Model):
    page = models.OneToOneField(CrawledPage, on_delete=models.CASCADE, related_name="extracted_content")
    title = models.CharField(max_length=300, blank=True, default="")
    meta_description = models.TextField(blank=True, default="")
    category = models.CharField(max_length=120, blank=True, default="", db_index=True)
    breadcrumbs = models.JSONField(default=list, blank=True)
    headings = models.JSONField(default=list, blank=True)
    main_text = models.TextField(blank=True, default="")
    tables_json = models.JSONField(default=list, blank=True)
    image_alts = models.JSONField(default=list, blank=True)
    word_count = models.PositiveIntegerField(default=0)
    content_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    extracted_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "st_ai_extracted_contents"

    def __str__(self):
        return self.title or self.page.url


class KnowledgeChunk(models.Model):
    CONTENT_TYPE_CHOICES = (
        ("prose", "Educational Prose"),
        ("code", "Code Example"),
        ("faq", "FAQ Pair"),
        ("table", "Structured Table"),
        ("compiler_doc", "Compiler Documentation"),
    )

    chunk_id = models.CharField(max_length=48, unique=True, default=gen_chunk_id, db_index=True)
    page = models.ForeignKey(CrawledPage, on_delete=models.CASCADE, related_name="chunks")
    extracted_content = models.ForeignKey(
        ExtractedContent, on_delete=models.CASCADE, related_name="chunks", null=True, blank=True
    )
    page_title = models.CharField(max_length=300, blank=True, default="")
    source_url = models.CharField(max_length=700)
    category = models.CharField(max_length=120, blank=True, default="", db_index=True)
    topic = models.CharField(max_length=200, blank=True, default="", db_index=True)
    heading = models.CharField(max_length=300, blank=True, default="")
    chunk_index = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=24, choices=CONTENT_TYPE_CHOICES, default="prose", db_index=True)
    programming_language = models.CharField(max_length=40, blank=True, default="", db_index=True)
    content = models.TextField()
    token_estimate = models.PositiveIntegerField(default=0)
    content_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "st_ai_knowledge_chunks"
        ordering = ["page_id", "chunk_index"]

    def __str__(self):
        return f"{self.page_title} [{self.chunk_index}]"


class EmbeddingRecord(models.Model):
    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("ready", "Ready"),
        ("failed", "Failed"),
    )

    chunk = models.OneToOneField(KnowledgeChunk, on_delete=models.CASCADE, related_name="embedding")
    model_name = models.CharField(max_length=120, db_index=True)
    model_version = models.CharField(max_length=60, blank=True, default="v1")
    dimension = models.PositiveIntegerField(default=0)
    vector_json = models.JSONField(default=list, blank=True)
    content_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "st_ai_embedding_records"

    def __str__(self):
        return f"{self.chunk.chunk_id} ({self.model_name}, dim={self.dimension})"


class FAQKnowledge(models.Model):
    page = models.ForeignKey(CrawledPage, on_delete=models.CASCADE, related_name="faqs", null=True, blank=True)
    question = models.TextField()
    answer = models.TextField()
    category = models.CharField(max_length=120, blank=True, default="", db_index=True)
    source_url = models.CharField(max_length=700, blank=True, default="")
    content_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "st_ai_faq_knowledge"

    def __str__(self):
        return self.question[:80]


class CodeExample(models.Model):
    page = models.ForeignKey(CrawledPage, on_delete=models.CASCADE, related_name="code_examples", null=True, blank=True)
    chunk = models.ForeignKey(KnowledgeChunk, on_delete=models.SET_NULL, related_name="code_examples", null=True, blank=True)
    title = models.CharField(max_length=255, blank=True, default="")
    programming_language = models.CharField(max_length=40, blank=True, default="text", db_index=True)
    code = models.TextField()
    explanation = models.TextField(blank=True, default="")
    source_url = models.CharField(max_length=700, blank=True, default="")
    content_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "st_ai_code_examples"

    def __str__(self):
        return f"[{self.programming_language}] {self.title or self.source_url}"


class CrawlJob(models.Model):
    JOB_TYPE_CHOICES = (
        ("full", "Full Crawl"),
        ("incremental", "Incremental Crawl"),
        ("single", "Single URL"),
    )
    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("running", "Running"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    )

    job_id = models.CharField(max_length=48, unique=True, default=gen_crawl_id, db_index=True)
    job_type = models.CharField(max_length=20, choices=JOB_TYPE_CHOICES, default="incremental")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    base_url = models.CharField(max_length=500, blank=True, default="")
    discovered_count = models.PositiveIntegerField(default=0)
    crawled_count = models.PositiveIntegerField(default=0)
    unchanged_count = models.PositiveIntegerField(default=0)
    updated_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    log_summary = models.TextField(blank=True, default="")
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_crawl_jobs"
    )

    class Meta:
        db_table = "st_ai_crawl_jobs"
        ordering = ["-started_at"]


class IndexingJob(models.Model):
    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("running", "Running"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    )

    job_id = models.CharField(max_length=48, unique=True, default=gen_idx_id, db_index=True)
    crawl_job = models.ForeignKey(CrawlJob, on_delete=models.SET_NULL, null=True, blank=True, related_name="indexing_jobs")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    embedding_model = models.CharField(max_length=120, blank=True, default="")
    dimension = models.PositiveIntegerField(default=0)
    total_chunks = models.PositiveIntegerField(default=0)
    embedded_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True, default="")

    class Meta:
        db_table = "st_ai_indexing_jobs"
        ordering = ["-started_at"]


class AIConversation(models.Model):
    conversation_id = models.CharField(max_length=48, unique=True, default=gen_conv_id, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="skiltrix_ai_conversations"
    )
    session_key = models.CharField(max_length=64, blank=True, default="", db_index=True)
    title = models.CharField(max_length=255, default="New SkilTrix AI Chat")
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        db_table = "st_ai_conversations"
        ordering = ["-updated_at"]


class AIMessage(models.Model):
    ROLE_CHOICES = (
        ("user", "User"),
        ("assistant", "Assistant"),
        ("system", "System"),
    )

    message_id = models.CharField(max_length=48, unique=True, default=gen_msg_id, db_index=True)
    conversation = models.ForeignKey(AIConversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    content = models.TextField()
    model_name = models.CharField(max_length=120, blank=True, default="")
    is_grounded = models.BooleanField(default=True)
    confidence_score = models.FloatField(default=0.0)
    latency_ms = models.PositiveIntegerField(default=0)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "st_ai_messages"
        ordering = ["created_at"]


class AISourceReference(models.Model):
    message = models.ForeignKey(AIMessage, on_delete=models.CASCADE, related_name="sources")
    chunk = models.ForeignKey(KnowledgeChunk, on_delete=models.SET_NULL, null=True, blank=True)
    page_title = models.CharField(max_length=300)
    source_url = models.CharField(max_length=700)
    heading = models.CharField(max_length=300, blank=True, default="")
    snippet = models.TextField(blank=True, default="")
    similarity_score = models.FloatField(default=0.0)
    rank = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "st_ai_source_references"
        ordering = ["rank"]


class AIUsageLog(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="skiltrix_ai_usage_logs"
    )
    conversation = models.ForeignKey(AIConversation, on_delete=models.SET_NULL, null=True, blank=True)
    endpoint = models.CharField(max_length=120, default="/api/ai/chat/")
    model_name = models.CharField(max_length=120, blank=True, default="")
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    estimated_cost_usd = models.DecimalField(max_digits=12, decimal_places=6, default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    grounded = models.BooleanField(default=True)
    unanswered = models.BooleanField(default=False, db_index=True)
    question_preview = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "st_ai_usage_logs"
        ordering = ["-created_at"]


class AIUserFeedback(models.Model):
    RATING_CHOICES = (
        ("up", "Helpful"),
        ("down", "Not Helpful"),
    )

    message = models.ForeignKey(AIMessage, on_delete=models.CASCADE, related_name="feedbacks")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="skiltrix_ai_feedbacks"
    )
    rating = models.CharField(max_length=10, choices=RATING_CHOICES)
    comment = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "st_ai_user_feedback"
        ordering = ["-created_at"]


class AIRequestDebugLog(models.Model):
    """Per-request pipeline trace for admin debugging (no sensitive auth/PII stored)."""
    conversation = models.ForeignKey(AIConversation, on_delete=models.SET_NULL, null=True, blank=True)
    original_message = models.TextField(blank=True, default="")
    detected_intent = models.CharField(max_length=64, blank=True, default="", db_index=True)
    extracted_code = models.TextField(blank=True, default="")
    detected_language = models.CharField(max_length=32, blank=True, default="")
    selected_compiler = models.CharField(max_length=64, blank=True, default="")
    compiler_input = models.TextField(blank=True, default="")
    compiler_output = models.TextField(blank=True, default="")
    retrieved_chunks_json = models.JSONField(default=list, blank=True)
    final_answer = models.TextField(blank=True, default="")
    source_references_json = models.JSONField(default=list, blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "st_ai_request_debug_logs"
        ordering = ["-created_at"]


class AdminKnowledgeArticle(models.Model):
    SOURCE_CHOICES = (
        ("manual", "Manual Article"),
        ("file_upload", "Uploaded Document"),
        ("tutorial", "Programming Tutorial"),
        ("code_example", "Code Example"),
        ("error_guide", "Compiler / Error Guide"),
    )
    DIFFICULTY_CHOICES = (
        ("beginner", "Beginner"),
        ("intermediate", "Intermediate"),
        ("advanced", "Advanced"),
    )
    PROCESSING_CHOICES = (
        ("pending", "Pending"),
        ("processing", "Processing"),
        ("indexed", "Indexed"),
        ("failed", "Failed"),
    )

    article_id = models.CharField(max_length=48, unique=True, default=gen_article_id, db_index=True)
    title = models.CharField(max_length=300)
    category = models.CharField(max_length=120, blank=True, default="General", db_index=True)
    topic = models.CharField(max_length=200, blank=True, default="", db_index=True)
    content = models.TextField(blank=True, default="")
    tags = models.JSONField(default=list, blank=True)
    programming_language = models.CharField(max_length=40, blank=True, default="", db_index=True)
    difficulty = models.CharField(max_length=20, choices=DIFFICULTY_CHOICES, default="beginner", db_index=True)
    source_type = models.CharField(max_length=24, choices=SOURCE_CHOICES, default="manual", db_index=True)
    source_label = models.CharField(max_length=300, blank=True, default="Admin Training Center")
    uploaded_file = models.FileField(upload_to="skiltrix_ai/uploads/", null=True, blank=True)
    original_filename = models.CharField(max_length=255, blank=True, default="")
    file_size_bytes = models.PositiveIntegerField(default=0)
    is_published = models.BooleanField(default=False, db_index=True)
    processing_status = models.CharField(max_length=20, choices=PROCESSING_CHOICES, default="pending", db_index=True)
    error_message = models.TextField(blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    linked_page = models.OneToOneField(
        CrawledPage, on_delete=models.SET_NULL, null=True, blank=True, related_name="admin_article"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_articles_created"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_articles_updated"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "st_ai_admin_articles"
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.title} ({self.processing_status})"


class KnowledgeVersionHistory(models.Model):
    ACTION_CHOICES = (
        ("created", "Created"),
        ("updated", "Updated"),
        ("published", "Published"),
        ("unpublished", "Unpublished"),
        ("trained", "Trained / Indexed"),
        ("deleted", "Deleted"),
    )

    article = models.ForeignKey(
        AdminKnowledgeArticle, on_delete=models.CASCADE, related_name="version_history", null=True, blank=True
    )
    entity_type = models.CharField(max_length=40, default="article", db_index=True)
    entity_id = models.CharField(max_length=48, blank=True, default="", db_index=True)
    version = models.PositiveIntegerField(default=1)
    action = models.CharField(max_length=24, choices=ACTION_CHOICES, default="updated")
    title_snapshot = models.CharField(max_length=300, blank=True, default="")
    content_snapshot = models.TextField(blank=True, default="")
    audit_note = models.CharField(max_length=500, blank=True, default="")
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_knowledge_audits"
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "st_ai_knowledge_history"
        ordering = ["-created_at"]


class VerifiedQA(models.Model):
    DIFFICULTY_CHOICES = AdminKnowledgeArticle.DIFFICULTY_CHOICES

    qa_id = models.CharField(max_length=48, unique=True, default=gen_qa_id, db_index=True)
    question = models.TextField()
    answer = models.TextField()
    alternative_questions = models.JSONField(default=list, blank=True)
    keywords = models.JSONField(default=list, blank=True)
    tags = models.JSONField(default=list, blank=True)
    category = models.CharField(max_length=120, blank=True, default="General", db_index=True)
    topic = models.CharField(max_length=200, blank=True, default="", db_index=True)
    programming_language = models.CharField(max_length=40, blank=True, default="", db_index=True)
    difficulty = models.CharField(max_length=20, choices=DIFFICULTY_CHOICES, default="beginner")
    is_verified = models.BooleanField(default=True, db_index=True)
    is_published = models.BooleanField(default=True, db_index=True)
    linked_article = models.ForeignKey(
        AdminKnowledgeArticle, on_delete=models.SET_NULL, null=True, blank=True, related_name="verified_qas"
    )
    linked_faq = models.OneToOneField(
        FAQKnowledge, on_delete=models.SET_NULL, null=True, blank=True, related_name="verified_qa"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_qas_created"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_qas_updated"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "st_ai_verified_qas"
        ordering = ["-updated_at"]

    def __str__(self):
        return self.question[:90]


class UnansweredQuestion(models.Model):
    STATUS_CHOICES = (
        ("pending", "Pending Review"),
        ("resolved", "Resolved"),
        ("ignored", "Ignored"),
    )

    record_id = models.CharField(max_length=48, unique=True, default=gen_unans_id, db_index=True)
    question = models.TextField()
    conversation = models.ForeignKey(
        AIConversation, on_delete=models.SET_NULL, null=True, blank=True, related_name="unanswered_records"
    )
    conversation_context = models.JSONField(default=list, blank=True)
    retrieved_references = models.JSONField(default=list, blank=True)
    similarity_scores = models.JSONField(default=list, blank=True)
    ai_response = models.TextField(blank=True, default="")
    failure_reason = models.CharField(max_length=255, blank=True, default="low_confidence")
    category = models.CharField(max_length=120, blank=True, default="", db_index=True)
    programming_language = models.CharField(max_length=40, blank=True, default="", db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    resolved_answer = models.TextField(blank=True, default="")
    linked_article = models.ForeignKey(
        AdminKnowledgeArticle, on_delete=models.SET_NULL, null=True, blank=True, related_name="resolved_questions"
    )
    saved_as_qa = models.ForeignKey(
        VerifiedQA, on_delete=models.SET_NULL, null=True, blank=True, related_name="source_unanswered"
    )
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_unanswered_resolved"
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "st_ai_unanswered_questions"
        ordering = ["-created_at"]

    def __str__(self):
        return f"[{self.status}] {self.question[:80]}"


class TrainingJob(models.Model):
    JOB_TYPE_CHOICES = (
        ("article_ingest", "Article / File Ingestion"),
        ("qa_sync", "Verified Q&A Sync"),
        ("incremental_update", "Incremental Index Update"),
        ("full_rebuild", "Full Vector Index Rebuild"),
    )
    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("running", "Running"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    )

    job_id = models.CharField(max_length=48, unique=True, default=gen_train_id, db_index=True)
    job_type = models.CharField(max_length=32, choices=JOB_TYPE_CHOICES, default="incremental_update", db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    target_article = models.ForeignKey(
        AdminKnowledgeArticle, on_delete=models.SET_NULL, null=True, blank=True, related_name="training_jobs"
    )
    total_items = models.PositiveIntegerField(default=0)
    processed_items = models.PositiveIntegerField(default=0)
    failed_items = models.PositiveIntegerField(default=0)
    progress_percent = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True, default="")
    log_summary = models.TextField(blank=True, default="")
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="ai_training_jobs"
    )
    started_at = models.DateTimeField(auto_now_add=True, db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "st_ai_training_jobs"
        ordering = ["-started_at"]
