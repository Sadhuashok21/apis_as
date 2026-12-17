import uuid
from django.db import models
from sfs.models import AllUsers


def _short_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def gen_tech_id() -> str:
    return _short_id("tech")


def gen_path_id() -> str:
    return _short_id("path")


def gen_stage_id() -> str:
    return _short_id("stg")


def gen_proj_id() -> str:
    return _short_id("proj")


def gen_sub_id() -> str:
    return _short_id("psub")


class Technology(models.Model):
    CATEGORY_CHOICES = (
        ("Language", "Programming Language"),
        ("Framework", "Framework / Library"),
        ("Database", "Database"),
        ("Tool", "Tool / IDE"),
        ("Platform", "Platform / Engine"),
    )

    tech_id = models.CharField(max_length=50, unique=True, default=gen_tech_id, db_index=True)
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120, unique=True, db_index=True)
    category = models.CharField(max_length=40, choices=CATEGORY_CHOICES, default="Language", db_index=True)
    description = models.TextField(blank=True, default="")
    icon = models.CharField(max_length=60, blank=True, default="code")
    difficulty = models.CharField(max_length=24, default="beginner")
    prerequisites = models.ManyToManyField("self", symmetrical=False, blank=True, related_name="unlocks_technologies")
    related_technologies = models.ManyToManyField("self", symmetrical=True, blank=True)
    is_published = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = True
        db_table = "st_eco_technologies"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.category})"


class CourseEcosystemMeta(models.Model):
    """
    Non-invasive extension table for existing st_courses so we preserve Courses
    while adding technology links, prerequisites, objectives, and next-step recommendations.
    """
    course = models.OneToOneField(
        "skiltrix.Courses",
        on_delete=models.CASCADE,
        related_name="ecosystem_meta",
        to_field="course_id",
        db_column="course_id",
    )
    technologies = models.ManyToManyField(Technology, blank=True, related_name="courses")
    prerequisites = models.ManyToManyField("skiltrix.Courses", blank=True, related_name="unlocks_courses")
    recommended_next_courses = models.ManyToManyField("skiltrix.Courses", blank=True, related_name="recommended_from_courses")
    learning_objectives = models.JSONField(default=list, blank=True)
    estimated_hours = models.PositiveIntegerField(default=10)
    is_project_course = models.BooleanField(default=False, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = True
        db_table = "st_eco_course_meta"


class LearningPath(models.Model):
    DIFFICULTY_CHOICES = (
        ("beginner", "Beginner"),
        ("intermediate", "Intermediate"),
        ("advanced", "Advanced"),
    )

    path_id = models.CharField(max_length=50, unique=True, default=gen_path_id, db_index=True)
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=140, unique=True, db_index=True)
    category = models.CharField(max_length=80, default="Software Engineering", db_index=True)
    description = models.TextField(blank=True, default="")
    career_outcome = models.CharField(max_length=200, blank=True, default="")
    cover_image = models.CharField(max_length=500, blank=True, default="")
    difficulty = models.CharField(max_length=24, choices=DIFFICULTY_CHOICES, default="beginner")
    estimated_weeks = models.PositiveIntegerField(default=8)
    technologies = models.ManyToManyField(Technology, blank=True, related_name="learning_paths")
    prerequisite_paths = models.ManyToManyField("self", symmetrical=False, blank=True, related_name="unlocks_paths")
    recommended_next_path = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="previous_paths"
    )
    is_published = models.BooleanField(default=True, db_index=True)
    order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = True
        db_table = "st_eco_learning_paths"
        ordering = ["order", "title"]

    def __str__(self):
        return self.title


class LearningPathStage(models.Model):
    stage_id = models.CharField(max_length=50, unique=True, default=gen_stage_id, db_index=True)
    learning_path = models.ForeignKey(LearningPath, on_delete=models.CASCADE, related_name="stages")
    stage_order = models.PositiveIntegerField(default=1)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    topics = models.JSONField(default=list, blank=True)
    course = models.ForeignKey(
        "skiltrix.Courses",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        to_field="course_id",
        related_name="learning_path_stages",
    )
    cms_course = models.ForeignKey(
        "skiltrix.CmsCourse",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        to_field="course_id",
        related_name="learning_path_stages",
    )
    technology = models.ForeignKey(
        Technology, on_delete=models.SET_NULL, null=True, blank=True, related_name="path_stages"
    )
    is_capstone = models.BooleanField(default=False)

    class Meta:
        managed = True
        db_table = "st_eco_path_stages"
        ordering = ["stage_order", "id"]


class MarketplaceProject(models.Model):
    DIFFICULTY_CHOICES = (
        ("beginner", "Beginner"),
        ("intermediate", "Intermediate"),
        ("advanced", "Advanced"),
    )

    project_id = models.CharField(max_length=50, unique=True, default=gen_proj_id, db_index=True)
    title = models.CharField(max_length=220)
    slug = models.SlugField(max_length=140, unique=True, db_index=True)
    category = models.CharField(max_length=80, default="Web Development", db_index=True)
    cover_image = models.CharField(max_length=500, blank=True, default="")
    short_description = models.TextField(blank=True, default="")
    difficulty = models.CharField(max_length=24, choices=DIFFICULTY_CHOICES, default="beginner", db_index=True)
    estimated_hours = models.PositiveIntegerField(default=6)
    is_free = models.BooleanField(default=True, db_index=True)
    price = models.FloatField(default=0.0)
    technologies = models.ManyToManyField(Technology, blank=True, related_name="projects")
    connected_courses = models.ManyToManyField("skiltrix.Courses", blank=True, related_name="recommended_projects")
    connected_paths = models.ManyToManyField(LearningPath, blank=True, related_name="capstone_projects")
    skills_required = models.JSONField(default=list, blank=True)
    learning_objectives = models.JSONField(default=list, blank=True)
    implementation_steps = models.JSONField(default=list, blank=True)
    starter_code = models.TextField(blank=True, default="")
    starter_language = models.CharField(max_length=40, blank=True, default="python")
    expected_output = models.TextField(blank=True, default="")
    demo_url = models.CharField(max_length=500, blank=True, default="")
    linked_cms_page = models.ForeignKey(
        "skiltrix.CmsPage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        to_field="page_id",
        related_name="marketplace_projects",
    )
    is_published = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = True
        db_table = "st_eco_projects"
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class ProjectSubmission(models.Model):
    STATUS_CHOICES = (
        ("in_progress", "In Progress"),
        ("submitted", "Submitted"),
        ("completed", "Completed"),
    )

    submission_id = models.CharField(max_length=50, unique=True, default=gen_sub_id, db_index=True)
    project = models.ForeignKey(MarketplaceProject, on_delete=models.CASCADE, related_name="submissions")
    user = models.ForeignKey(
        AllUsers, db_column="user_id", to_field="user_id", on_delete=models.CASCADE, related_name="project_submissions"
    )
    github_url = models.URLField(max_length=500, blank=True, default="")
    live_demo_url = models.URLField(max_length=500, blank=True, default="")
    notes = models.TextField(blank=True, default="")
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default="submitted", db_index=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = True
        db_table = "st_eco_project_submissions"
        unique_together = ("project", "user")
        ordering = ["-updated_at"]
