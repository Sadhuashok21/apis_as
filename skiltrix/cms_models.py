import uuid
from django.db import models
from django.utils import timezone


class CmsCourse(models.Model):
    """
    Metadata representation of a dynamic curriculum or course in Skiltrix CMS.
    Page contents are generated as physical TSX/CSS/JS files, never stored in DB.
    """
    STATUS_CHOICES = (
        ("draft", "Draft"),
        ("published", "Published"),
        ("archived", "Archived"),
    )

    course_id = models.CharField(max_length=60, unique=True, default=uuid.uuid4, db_index=True)
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=100, unique=True, db_index=True)
    description = models.TextField(blank=True, default="")
    category = models.CharField(max_length=60, default="languages")
    icon = models.CharField(max_length=60, default="book-open")
    image = models.CharField(max_length=500, blank=True, default="")
    linked_course_id = models.CharField(max_length=60, blank=True, default="", db_index=True, help_text="Optional Courses.course_id to combine Video lectures with CMS Theory pages")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="published", db_index=True)
    order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "st_cms_courses"
        ordering = ["order", "title"]

    def __str__(self):
        return f"{self.title} ({self.slug})"


class CmsPage(models.Model):
    """
    Hierarchical page metadata for dynamic courses.
    Educational body content is strictly compiled and written to physical project files.
    """
    STATUS_CHOICES = (
        ("draft", "Draft"),
        ("published", "Published"),
    )

    TARGET_CHOICES = (
        ("_blank", "New Tab"),
        ("_self", "Current Tab"),
    )

    page_id = models.CharField(max_length=70, unique=True, default=uuid.uuid4, db_index=True)
    course = models.ForeignKey(CmsCourse, on_delete=models.CASCADE, related_name="pages", to_field="course_id")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children")
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=100, db_index=True)
    url_path = models.CharField(max_length=255, unique=True, db_index=True, help_text="e.g. /courses/c-programming/variables/")
    
    # Physical file locations
    file_path = models.CharField(max_length=500, help_text="Path to generated index.tsx")
    css_path = models.CharField(max_length=500, help_text="Path to generated index.css")
    js_path = models.CharField(max_length=500, blank=True, default="", help_text="Path to generated index.js (optional)")

    page_order = models.IntegerField(default=1)
    page_type = models.CharField(max_length=20, default="theory", db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft", db_index=True)
    is_archived = models.BooleanField(default=False, db_index=True)
    estimated_minutes = models.PositiveIntegerField(default=15)
    learning_outcomes = models.JSONField(default=list, blank=True)
    category = models.ForeignKey(
        "CmsPageCategory", on_delete=models.SET_NULL, null=True, blank=True, related_name="pages"
    )
    tags = models.ManyToManyField("CmsPageTag", blank=True, related_name="pages")

    # SEO metadata
    seo_title = models.CharField(max_length=255, blank=True, default="")
    seo_description = models.TextField(blank=True, default="")

    # YouTube video settings
    video_title = models.CharField(max_length=255, blank=True, default="")
    video_url = models.CharField(max_length=500, blank=True, default="")
    video_thumbnail = models.CharField(max_length=500, blank=True, default="")
    video_target = models.CharField(max_length=10, choices=TARGET_CHOICES, default="_blank")

    # Draft content (persisted so Save Draft survives page refresh without publishing)
    draft_html = models.TextField(blank=True, default="")
    draft_css = models.TextField(blank=True, default="")
    draft_js = models.TextField(blank=True, default="")

    # Sequential Topic Navigation
    prev_page = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="next_links")
    next_page = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="prev_links")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "st_cms_pages"
        ordering = ["page_order", "id"]
        indexes = [
            models.Index(fields=["course", "parent", "page_order"]),
            models.Index(fields=["url_path", "status"]),
        ]

    def __str__(self):
        return f"{self.title} [{self.url_path}]"


class CmsMedia(models.Model):
    """
    Media library records for images, thumbnails, and diagrams.
    Stored on disk/CDN, never stored in DB as binary blobs.
    """
    media_id = models.CharField(max_length=70, unique=True, default=uuid.uuid4, db_index=True)
    title = models.CharField(max_length=255)
    file_name = models.CharField(max_length=255)
    file_url = models.CharField(max_length=500)
    file_type = models.CharField(max_length=50, default="image/png")
    file_size_kb = models.IntegerField(default=0)
    alt_text = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "st_cms_media"
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class CmsBuildJob(models.Model):
    """
    Record of frontend build and atomic publishing jobs.
    """
    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("running", "Running"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    )

    job_id = models.CharField(max_length=70, unique=True, default=uuid.uuid4)
    triggered_by = models.CharField(max_length=100, default="admin")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    output_log = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "st_cms_build_jobs"
        ordering = ["-started_at"]


class CmsPageCategory(models.Model):
    category_id = models.CharField(max_length=60, unique=True, default=uuid.uuid4, db_index=True)
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120, unique=True, db_index=True)
    description = models.TextField(blank=True, default="")

    class Meta:
        db_table = "st_cms_categories"
        ordering = ["name"]

    def __str__(self):
        return self.name


class CmsPageTag(models.Model):
    tag_id = models.CharField(max_length=60, unique=True, default=uuid.uuid4, db_index=True)
    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=80, unique=True, db_index=True)

    class Meta:
        db_table = "st_cms_tags"
        ordering = ["name"]

    def __str__(self):
        return self.name


class CmsPageVersion(models.Model):
    version_id = models.CharField(max_length=70, unique=True, default=uuid.uuid4, db_index=True)
    page = models.ForeignKey(CmsPage, on_delete=models.CASCADE, related_name="versions", to_field="page_id")
    version_number = models.PositiveIntegerField(default=1)
    title = models.CharField(max_length=255)
    draft_html = models.TextField(blank=True, default="")
    draft_css = models.TextField(blank=True, default="")
    draft_js = models.TextField(blank=True, default="")
    seo_title = models.CharField(max_length=255, blank=True, default="")
    seo_description = models.TextField(blank=True, default="")
    change_note = models.CharField(max_length=300, blank=True, default="")
    created_by = models.CharField(max_length=120, blank=True, default="admin")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "st_cms_page_versions"
        ordering = ["-version_number", "-created_at"]


class CmsCourseModule(models.Model):
    module_id = models.CharField(max_length=70, unique=True, default=uuid.uuid4, db_index=True)
    course = models.ForeignKey(CmsCourse, on_delete=models.CASCADE, related_name="cms_modules", to_field="course_id")
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, default="")
    sequence_number = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "st_cms_course_modules"
        ordering = ["sequence_number", "id"]

    def __str__(self):
        return f"{self.course.title} — {self.title}"


class CmsLearningPathItem(models.Model):
    """
    Many-to-Many bridge connecting a CmsCourse (+ optional CmsCourseModule) to a reusable CmsPage
    without duplicating page content.
    """
    item_id = models.CharField(max_length=70, unique=True, default=uuid.uuid4, db_index=True)
    course = models.ForeignKey(CmsCourse, on_delete=models.CASCADE, related_name="learning_items", to_field="course_id")
    module = models.ForeignKey(
        CmsCourseModule, on_delete=models.SET_NULL, null=True, blank=True, related_name="items", to_field="module_id"
    )
    cms_page = models.ForeignKey(
        CmsPage, on_delete=models.PROTECT, related_name="course_mappings", to_field="page_id"
    )
    display_title_override = models.CharField(max_length=255, blank=True, default="")
    custom_description = models.TextField(blank=True, default="")
    sequence_number = models.PositiveIntegerField(default=1)
    is_required = models.BooleanField(default=True)
    estimated_minutes = models.PositiveIntegerField(default=15)
    prerequisites = models.ManyToManyField("self", symmetrical=False, blank=True, related_name="unlocks_items")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "st_cms_learning_items"
        ordering = ["sequence_number", "id"]
        unique_together = ("course", "module", "cms_page")


class StudentCmsPageProgress(models.Model):
    """Independent per-course completion tracking for reusable CMS pages."""
    user = models.ForeignKey(
        "sfs.AllUsers", db_column="user_id", to_field="user_id", on_delete=models.CASCADE, related_name="cms_page_progress"
    )
    course = models.ForeignKey(CmsCourse, on_delete=models.CASCADE, related_name="student_progress", to_field="course_id")
    cms_page = models.ForeignKey(CmsPage, on_delete=models.CASCADE, related_name="student_progress", to_field="page_id")
    is_completed = models.BooleanField(default=True)
    completed_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "st_cms_student_progress"
        unique_together = ("user", "course", "cms_page")


class CmsCourseProjectItem(models.Model):
    """
    Relationship bridge attaching an existing MarketplaceProject into a CmsCourse (+ optional CmsCourseModule folder)
    without duplicating the underlying project, submissions, or progress.
    """
    item_id = models.CharField(max_length=70, unique=True, default=uuid.uuid4, db_index=True)
    course = models.ForeignKey(CmsCourse, on_delete=models.CASCADE, related_name="project_items", to_field="course_id")
    module = models.ForeignKey(
        CmsCourseModule, on_delete=models.SET_NULL, null=True, blank=True, related_name="project_items", to_field="module_id"
    )
    project = models.ForeignKey(
        "skiltrix.MarketplaceProject", on_delete=models.PROTECT, related_name="course_folder_mappings", to_field="project_id"
    )
    sequence_number = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "st_cms_course_project_items"
        ordering = ["sequence_number", "id"]
        unique_together = ("course", "module", "project")
