from rest_framework import serializers
from .models import (
    Companies, Internship, Courses, Videos, Comments, Ratings, Language,
    CourseCategories, Resumes, Skills, Education, Code, Likes,
    UserProfile, Badges, UserBadges, DailyActivity,
    CodingProblems, TestCases, CodeSubmissions, UserProblemStatus,
    CodingAssessment, AssessmentQuestion, AssessmentAttempt,
    AssessmentSection, AssessmentQuestionItem, AssessmentEvent, CompanyBlueprint,
    AssessmentTestCase, QuestionPool,
    CompilerSnippets, SyntaxMatrix,
    Quizzes, QuizQuestions, QuizOptions, QuizAttempts, QuizUserAnswers,
    InterviewCategories, InterviewQuestions, CompanyRoadmaps, MockInterviewSessions,
    Discussions, DiscussionReplies, DiscussionLikes, DiscussionBookmarks,
    CourseModules, CourseLessons, CourseEnrollments,
    VideoSubtitles, VideoProgress, VideoNotes,
    InternshipApplications, SavedInternships, Notifications
)
from sfs.models import AllUsers


# ==============================================================================
# 1. USER & PROFILE SERIALIZERS
# ==============================================================================

class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = AllUsers
        fields = ["user_id", "username", "name", "lastname", "email", "profile"]


class BadgesSerializer(serializers.ModelSerializer):
    class Meta:
        model = Badges
        fields = "__all__"


class UserBadgesSerializer(serializers.ModelSerializer):
    badge = BadgesSerializer(read_only=True)

    class Meta:
        model = UserBadges
        fields = ["user_badge_id", "badge", "earned_at"]


class DailyActivitySerializer(serializers.ModelSerializer):
    class Meta:
        model = DailyActivity
        fields = ["activity_id", "date", "minutes_spent", "problems_solved", "quizzes_completed", "xp_earned"]


class UserProfileSerializer(serializers.ModelSerializer):
    user = UserSummarySerializer(read_only=True)
    earned_badges = serializers.SerializerMethodField()

    class Meta:
        model = UserProfile
        fields = "__all__"

    def get_earned_badges(self, obj):
        user_badges = UserBadges.objects.filter(user=obj.user).select_related("badge")
        return [ub.badge.name for ub in user_badges]


class ResumeSerializer(serializers.ModelSerializer):
    pdf_url = serializers.SerializerMethodField()

    class Meta:
        model = Resumes
        fields = "__all__"

    def get_pdf_url(self, obj):
        from apis.cdn_utils import get_st_pdf_url
        return get_st_pdf_url(obj.name)


class SkillSerializer(serializers.ModelSerializer):
    class Meta:
        model = Skills
        fields = "__all__"


class EducationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Education
        fields = "__all__"


# ==============================================================================
# 2. CODING & PRACTICE SERIALIZERS
# ==============================================================================

class TestCasePublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = TestCases
        fields = ["test_case_id", "input_data", "expected_output", "is_sample", "category", "points", "order"]


class CodingProblemListSerializer(serializers.ModelSerializer):
    is_solved = serializers.SerializerMethodField()

    class Meta:
        model = CodingProblems
        fields = [
            "problem_id", "title", "slug", "difficulty", "question_type", "category", "topics",
            "acceptance_rate", "points", "solved_count", "total_attempts",
            "is_solved"
        ]

    def get_is_solved(self, obj):
        request = self.context.get("request")
        if request and request.user and request.user.is_authenticated:
            return UserProblemStatus.objects.filter(user=request.user, problem=obj, solved=True).exists()
        user_id = request.query_params.get("user_id") if request else None
        if user_id:
            return UserProblemStatus.objects.filter(user_id=user_id, problem=obj, solved=True).exists()
        return False


class CodingProblemDetailSerializer(serializers.ModelSerializer):
    sample_test_cases = serializers.SerializerMethodField()
    starter_codes = serializers.SerializerMethodField()
    has_solution = serializers.SerializerMethodField()
    locked_files = serializers.SerializerMethodField()

    class Meta:
        model = CodingProblems
        fields = [
            "problem_id", "title", "slug", "difficulty", "question_type", "category", "topics",
            "acceptance_rate", "points", "description", "input_format",
            "output_format", "constraints", "expected_complexity",
            "error_snippet", "expected_behavior",
            "time_limit_seconds", "memory_limit_mb",
            "starter_codes", "project_files", "locked_files",
            "hints", "sample_test_cases", "has_solution", "created_at"
        ]

    def get_locked_files(self, obj):
        if obj.question_type != "django_debug" or not obj.project_files:
            return []
        from .django_assessment_runner import compute_locked_files
        return compute_locked_files(obj.project_files)

    def get_sample_test_cases(self, obj):
        samples = obj.test_cases.filter(is_sample=True).order_by("order")
        return TestCasePublicSerializer(samples, many=True).data

    def get_starter_codes(self, obj):
        return {
            "python": obj.starter_python,
            "java": obj.starter_java,
            "cpp": obj.starter_cpp,
            "c": obj.starter_c,
            "javascript": obj.starter_javascript,
            "sql": obj.starter_sql,
        }

    def get_has_solution(self, obj):
        return bool(obj.solution_code or obj.explanation)


class AssessmentSectionSerializer(serializers.ModelSerializer):
    class Meta:
        model = AssessmentSection
        fields = [
            "section_id", "title", "section_type", "order",
            "duration_minutes", "instructions", "total_marks"
        ]


class AssessmentTestCasePublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = AssessmentTestCase
        fields = ["id", "case_id", "input_data", "expected_output", "weight", "order"]


class AssessmentQuestionItemCandidateSerializer(serializers.ModelSerializer):
    problem = CodingProblemDetailSerializer(read_only=True)
    public_test_cases = serializers.SerializerMethodField()
    options = serializers.SerializerMethodField()

    class Meta:
        model = AssessmentQuestionItem
        fields = [
            "item_id", "slug", "section", "section_assignment", "problem",
            "question_type", "title", "prompt", "instructions",
            "input_format", "output_format", "constraints", "examples", "hints",
            "starter_code", "function_signature", "language", "difficulty", "category",
            "subcategory", "company_style", "options", "time_limit_seconds", "memory_limit_mb",
            "order", "marks", "negative_marks", "public_test_cases",
            "buggy_code", "error_message", "expected_behavior", "debugging_task",
            "environment_info", "framework_version"
        ]

    def get_public_test_cases(self, obj):
        # 1. Direct AssessmentTestCase records (Public only!)
        direct_tests = obj.test_cases.filter(is_active=True, test_type="Public").order_by("order", "id")
        if direct_tests.exists():
            return AssessmentTestCasePublicSerializer(direct_tests, many=True).data

        # 2. Or if linked to CodingProblem, return public/sample test cases
        if obj.problem:
            sample_tests = obj.problem.test_cases.filter(is_sample=True).order_by("order")
            return [
                {
                    "id": tc.id,
                    "case_id": tc.test_case_id,
                    "input_data": tc.input_data,
                    "expected_output": tc.expected_output,
                    "weight": tc.points,
                    "order": tc.order,
                }
                for tc in sample_tests
            ]
        return []

    def get_options(self, obj):
        opts = obj.options or []
        # If randomize_options is enabled on the assessment, shuffle deterministically
        if obj.assessment and getattr(obj.assessment, "randomize_options", False) and isinstance(opts, list):
            import random
            shuffled = list(opts)
            attempt_id = self.context.get("attempt_id") if isinstance(self.context, dict) else None
            seed = f"{attempt_id}_{obj.pk}" if attempt_id else str(obj.pk)
            r = random.Random(seed)
            r.shuffle(shuffled)
            return shuffled
        return opts


class AssessmentQuestionItemFullSerializer(serializers.ModelSerializer):
    problem = CodingProblemListSerializer(read_only=True)

    class Meta:
        model = AssessmentQuestionItem
        fields = [
            "item_id", "section", "problem", "question_type", "title",
            "prompt", "options", "correct_answers", "explanation", "order",
            "marks", "negative_marks"
        ]


class AssessmentQuestionSerializer(serializers.ModelSerializer):
    problem = CodingProblemDetailSerializer(read_only=True)

    class Meta:
        model = AssessmentQuestion
        fields = ["item_id", "order", "marks", "problem"]


class CodingAssessmentListSerializer(serializers.ModelSerializer):
    question_count = serializers.SerializerMethodField()
    section_count = serializers.SerializerMethodField()

    class Meta:
        model = CodingAssessment
        fields = [
            "assessment_id", "title", "slug", "category", "company_tag",
            "description", "difficulty", "duration_minutes", "total_marks",
            "pass_percentage", "is_company_mock", "is_pro_only",
            "proctoring_enabled", "question_count", "section_count"
        ]

    def get_question_count(self, obj):
        item_count = obj.question_items.count()
        return item_count if item_count > 0 else obj.questions.count()

    def get_section_count(self, obj):
        return obj.sections.count()


class CodingAssessmentDetailSerializer(serializers.ModelSerializer):
    sections = AssessmentSectionSerializer(many=True, read_only=True)
    question_items = serializers.SerializerMethodField()
    questions = AssessmentQuestionSerializer(many=True, read_only=True)

    class Meta:
        model = CodingAssessment
        fields = [
            "assessment_id", "title", "slug", "category", "company_tag",
            "description", "difficulty", "duration_minutes", "total_marks",
            "pass_percentage", "negative_marking_percentage", "is_company_mock",
            "is_pro_only", "proctoring_enabled", "require_fullscreen",
            "require_screen_share", "max_tab_switches", "max_fullscreen_exits",
            "allow_return_to_previous", "auto_submit_on_violations",
            "randomize_questions", "sections", "question_items", "questions"
        ]

    def get_question_items(self, obj):
        assigned_ids = self.context.get("assigned_question_ids")
        if assigned_ids:
            items = list(AssessmentQuestionItem.objects.filter(item_id__in=assigned_ids).select_related("section", "problem").prefetch_related("test_cases"))
            items_by_id = {item.item_id: item for item in items}
            ordered = [items_by_id[qid] for qid in assigned_ids if qid in items_by_id]
            return AssessmentQuestionItemCandidateSerializer(ordered, many=True, context=self.context).data
        qs = obj.question_items.filter(status="Published").order_by("order", "id")
        return AssessmentQuestionItemCandidateSerializer(qs, many=True, context=self.context).data


CodingAssessmentSerializer = CodingAssessmentListSerializer


class AssessmentAttemptSerializer(serializers.ModelSerializer):
    assessment_title = serializers.ReadOnlyField(source="assessment.title")
    company_tag = serializers.ReadOnlyField(source="assessment.company_tag")
    duration_minutes = serializers.ReadOnlyField(source="assessment.duration_minutes")

    class Meta:
        model = AssessmentAttempt
        fields = [
            "attempt_id", "assessment", "assessment_title", "company_tag", "duration_minutes",
            "status", "started_at", "expires_at", "completed_at",
            "total_score", "max_possible_score", "percentage", "passed",
            "integrity_score", "tab_switch_count", "fullscreen_exit_count",
            "screen_share_stop_count", "network_disconnect_count",
            "skill_breakdown", "section_scores", "saved_drafts",
            "selected_answers", "current_section", "current_question_index"
        ]


class AssessmentEventSerializer(serializers.ModelSerializer):
    user_name = serializers.ReadOnlyField(source="user.name")
    username = serializers.ReadOnlyField(source="user.username")

    class Meta:
        model = AssessmentEvent
        fields = ["event_id", "attempt", "user", "username", "user_name", "event_type", "timestamp", "metadata"]


class CompanyBlueprintSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompanyBlueprint
        fields = [
            "blueprint_id", "company_name", "slug", "description", "category",
            "sections_config", "recommended_topics", "duration_minutes",
            "tier", "icon_name", "is_active", "created_at"
        ]


class CodeSubmissionSerializer(serializers.ModelSerializer):
    user_name = serializers.ReadOnlyField(source="user.name")
    problem_title = serializers.ReadOnlyField(source="problem.title")

    class Meta:
        model = CodeSubmissions
        fields = [
            "submission_id", "user", "user_name", "problem", "problem_title",
            "language", "code", "status", "passed_test_cases", "total_test_cases",
            "execution_time_ms", "memory_kb", "error_message", "score", "created_at"
        ]
        read_only_fields = ["passed_test_cases", "total_test_cases", "execution_time_ms", "memory_kb", "error_message"]
        extra_kwargs = {
            "status": {"required": False},
            "score": {"required": False},
            "code": {"required": False},
            "language": {"required": False},
            "problem": {"required": False},
            "user": {"required": False},
        }


class CompilerSnippetSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompilerSnippets
        fields = "__all__"


class SyntaxMatrixSerializer(serializers.ModelSerializer):
    class Meta:
        model = SyntaxMatrix
        fields = "__all__"


# ==============================================================================
# 3. QUIZZES SERIALIZERS
# ==============================================================================

class QuizOptionPublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuizOptions
        fields = ["option_id", "option_text", "order"]


class QuizQuestionPublicSerializer(serializers.ModelSerializer):
    options = QuizOptionPublicSerializer(many=True, read_only=True)

    class Meta:
        model = QuizQuestions
        fields = ["question_id", "question_text", "code_snippet", "language", "points", "order", "options"]


class QuizListSerializer(serializers.ModelSerializer):
    best_score = serializers.SerializerMethodField()
    attempts = serializers.SerializerMethodField()

    class Meta:
        model = Quizzes
        fields = [
            "quiz_id", "title", "slug", "topic", "difficulty",
            "duration_minutes", "passing_score", "total_questions", "points", "icon", "best_score", "attempts"
        ]

    def _attempts(self, obj):
        request = self.context.get("request")
        user_id = request.query_params.get("user_id") if request else None
        if not user_id:
            return QuizAttempts.objects.none()
        return QuizAttempts.objects.filter(user_id=user_id, quiz=obj)

    def get_best_score(self, obj):
        return self._attempts(obj).order_by("-percentage").values_list("percentage", flat=True).first() or 0

    def get_attempts(self, obj):
        return self._attempts(obj).count()


class QuizDetailSerializer(serializers.ModelSerializer):
    questions = QuizQuestionPublicSerializer(many=True, read_only=True)

    class Meta:
        model = Quizzes
        fields = [
            "quiz_id", "title", "slug", "topic", "difficulty",
            "duration_minutes", "passing_score", "total_questions", "points", "icon", "questions"
        ]


class QuizAttemptSerializer(serializers.ModelSerializer):
    quiz_title = serializers.ReadOnlyField(source="quiz.title")

    class Meta:
        model = QuizAttempts
        fields = [
            "attempt_id", "user", "quiz", "quiz_title", "score", "total_questions",
            "correct_count", "incorrect_count", "percentage", "passed", "time_taken_seconds", "created_at"
        ]


# ==============================================================================
# 4. INTERVIEW PREPARATION SERIALIZERS
# ==============================================================================

class InterviewCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = InterviewCategories
        fields = "__all__"


class InterviewQuestionSerializer(serializers.ModelSerializer):
    category_name = serializers.ReadOnlyField(source="category.name")

    class Meta:
        model = InterviewQuestions
        fields = [
            "interview_id", "category", "category_name", "topic", "difficulty",
            "question", "short_answer", "explanation", "code", "language",
            "tags", "frequent_companies", "created_at"
        ]


class CompanyRoadmapSerializer(serializers.ModelSerializer):
    company_name = serializers.ReadOnlyField(source="company.name")

    class Meta:
        model = CompanyRoadmaps
        fields = ["roadmap_id", "company", "company_name", "step_number", "title", "description", "category"]


# ==============================================================================
# 5. COMMUNITY & DISCUSSION SERIALIZERS
# ==============================================================================

class DiscussionReplySerializer(serializers.ModelSerializer):
    user = UserSummarySerializer(read_only=True)

    class Meta:
        model = DiscussionReplies
        fields = ["reply_id", "discussion", "user", "content", "code", "likes_count", "is_accepted", "created_at"]


class DiscussionListSerializer(serializers.ModelSerializer):
    user = UserSummarySerializer(read_only=True)
    author_name = serializers.ReadOnlyField(source="user.name")
    author_profile = serializers.ReadOnlyField(source="user.profile")

    class Meta:
        model = Discussions
        fields = [
            "discussion_id", "user", "author_name", "author_profile", "title", "content", "code", "language", "tag", "likes_count",
            "comments_count", "is_solved", "is_pinned", "created_at"
        ]
        read_only_fields = [
            "discussion_id", "user", "author_name", "author_profile", "likes_count", "comments_count", "is_solved", "is_pinned", "created_at"
        ]


class DiscussionDetailSerializer(serializers.ModelSerializer):
    user = UserSummarySerializer(read_only=True)
    author_name = serializers.ReadOnlyField(source="user.name")
    author_profile = serializers.ReadOnlyField(source="user.profile")
    replies = DiscussionReplySerializer(many=True, read_only=True)

    class Meta:
        model = Discussions
        fields = [
            "discussion_id", "user", "author_name", "author_profile", "title", "content", "code", "language",
            "tag", "likes_count", "comments_count", "is_solved", "is_pinned",
            "created_at", "replies"
        ]
        read_only_fields = [
            "discussion_id", "user", "author_name", "author_profile", "likes_count", "comments_count", "is_solved", "is_pinned",
            "created_at", "replies"
        ]


# ==============================================================================
# 6. COURSES & MEDIA SERIALIZERS
# ==============================================================================

class CourseLessonSerializer(serializers.ModelSerializer):
    class Meta:
        model = CourseLessons
        fields = ["lesson_id", "title", "lesson_type", "duration_minutes", "is_free_preview", "order"]


class CourseModuleSerializer(serializers.ModelSerializer):
    lessons = CourseLessonSerializer(many=True, read_only=True)

    class Meta:
        model = CourseModules
        fields = ["module_id", "title", "description", "order", "lessons"]


class VideoSubtitleSerializer(serializers.ModelSerializer):
    class Meta:
        model = VideoSubtitles
        fields = ["subtitle_id", "language_code", "label", "vtt_url"]


class CommentSerializer(serializers.ModelSerializer):
    user_name = serializers.ReadOnlyField(source="user.name")
    video_id = serializers.CharField(source="video.video_id", read_only=True)
    video_title = serializers.ReadOnlyField(source="video.title")
    parent_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Comments
        fields = [
            "id",
            "comment",
            "video",
            "video_id",
            "video_title",
            "user",
            "user_name",
            "parent",
            "parent_id",
            "created_at",
        ]
        extra_kwargs = {
            "video": {"required": False},
            "user": {"required": False},
            "parent": {"required": False, "allow_null": True},
        }

def _user_has_course_access(request, course) -> bool:
    """Return True if the course is free or the authenticated requester is enrolled or admin."""
    if not course or not (getattr(course, "is_paid", False) and (getattr(course, "price", 0) or 0) > 0):
        return True
    if not request:
        return False
    user = getattr(request, "user", None)
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_staff", False) or getattr(user, "user_type", "") == "admin":
        return True
    from .models import CourseEnrollments
    return CourseEnrollments.objects.filter(user=user, course=course).exists()


class VideoDetailSerializer(serializers.ModelSerializer):
    subtitles = VideoSubtitleSerializer(many=True, read_only=True)
    comments = CommentSerializer(source="comment_video_id", many=True, read_only=True)
    comments_count = serializers.SerializerMethodField()
    course_id = serializers.CharField(write_only=True, required=False, allow_null=True, allow_blank=True)
    course_name = serializers.ReadOnlyField(source="course.name")
    course_is_paid = serializers.SerializerMethodField()
    course_price = serializers.SerializerMethodField()
    is_locked = serializers.SerializerMethodField()
    instructor = serializers.SerializerMethodField()
    video_url = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()
    duration = serializers.SerializerMethodField()

    class Meta:
        model = Videos
        fields = [
            "video_id", "title", "description", "video", "image",
            "video_url", "image_url", "duration_seconds", "duration",
            "chapters", "transcript", "lesson_notes", "code_snippet", "code_language",
            "like", "share", "views", "course", "course_id", "course_name",
            "course_is_paid", "course_price", "is_locked", "instructor",
            "subtitles", "comments", "comments_count", "created_at"
        ]
        extra_kwargs = {
            "video_id": {"required": False},
            "video": {"required": False, "allow_blank": True},
            "image": {"required": False, "allow_blank": True},
            "description": {"required": False, "allow_blank": True},
            "course": {"required": False, "allow_null": True},
            "duration_seconds": {"required": False},
            "chapters": {"required": False},
            "transcript": {"required": False},
            "lesson_notes": {"required": False, "allow_blank": True},
            "code_snippet": {"required": False, "allow_blank": True},
            "code_language": {"required": False, "allow_blank": True},
        }

    def validate_transcript(self, value):
        if value is None or value == "":
            return []
        if not isinstance(value, list):
            raise serializers.ValidationError("Transcript must be a list of {start, end, text} items.")
        cleaned = []
        for item in value:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            start = max(0, int(item.get("start") or 0))
            end = max(start, int(item.get("end") or start))
            cleaned.append({"start": start, "end": end, "text": text})
        cleaned.sort(key=lambda c: c["start"])
        return cleaned

    def validate_chapters(self, value):
        if value is None or value == "":
            return []
        if not isinstance(value, list):
            raise serializers.ValidationError("Chapters must be a list of {time, title} items.")
        cleaned = []
        for item in value:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            raw_time = item.get("time", 0)
            seconds = 0
            if isinstance(raw_time, (int, float)):
                seconds = max(0, int(raw_time))
            elif isinstance(raw_time, str):
                parts = raw_time.strip().split(":")
                try:
                    if len(parts) == 2:
                        seconds = max(0, int(parts[0]) * 60 + int(parts[1]))
                    elif len(parts) == 3:
                        seconds = max(0, int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2]))
                    else:
                        seconds = max(0, int(float(raw_time)))
                except (TypeError, ValueError):
                    seconds = 0
            cleaned.append({"time": seconds, "title": title})
        cleaned.sort(key=lambda c: c["time"])
        return cleaned

    def get_course_is_paid(self, obj):
        return bool(obj.course and obj.course.is_paid and (obj.course.price or 0) > 0)

    def get_course_price(self, obj):
        return float(obj.course.price or 0) if obj.course else 0.0

    def get_is_locked(self, obj):
        return not _user_has_course_access(self.context.get("request"), obj.course)

    def get_duration(self, obj):
        sec = getattr(obj, "duration_seconds", 0) or 0
        if sec <= 0:
            return ""
        return f"{sec // 60}:{sec % 60:02d}"

    def get_instructor(self, obj):
        name = (obj.user.name or "").strip() if obj.user else ""
        if not name or "sadhu ashok" in name.lower():
            return "SkilTrix"
        return name

    def get_video_url(self, obj):
        if self.get_is_locked(obj):
            return ""
        from apis.cdn_utils import get_st_video_url
        return get_st_video_url(obj.video)

    def get_image_url(self, obj):
        from apis.cdn_utils import get_st_image_url
        return get_st_image_url(obj.image)

    def get_comments_count(self, obj):
        return obj.comment_video_id.count()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if data.get("is_locked"):
            data["video"] = ""
            data["video_url"] = ""
        return data


class CourseDetailSerializer(serializers.ModelSerializer):
    modules = CourseModuleSerializer(many=True, read_only=True)
    image_url = serializers.SerializerMethodField()
    videos = serializers.SerializerMethodField()
    students_count = serializers.SerializerMethodField()
    rating = serializers.SerializerMethodField()

    class Meta:
        model = Courses
        fields = [
            "course_id", "name", "image", "image_url", "type", "is_paid",
            "price", "compare_price", "discount_percent",
            "status", "created_at", "modules", "videos", "students_count", "rating"
        ]
        extra_kwargs = {
            "course_id": {"required": False},
            "image": {"required": False, "allow_blank": True},
            "price": {"required": False},
            "compare_price": {"required": False},
            "discount_percent": {"required": False},
        }

    def validate(self, attrs):
        is_paid = attrs.get("is_paid", getattr(self.instance, "is_paid", False))
        if not is_paid:
            attrs["price"] = 0
            attrs["compare_price"] = 0
            attrs["discount_percent"] = 0
            return attrs

        price = max(0.0, float(attrs.get("price", getattr(self.instance, "price", 0)) or 0))
        compare_price = max(0.0, float(attrs.get("compare_price", getattr(self.instance, "compare_price", 0)) or 0))
        discount = max(0.0, min(100.0, float(attrs.get("discount_percent", getattr(self.instance, "discount_percent", 0)) or 0)))

        if compare_price > price > 0 and ("discount_percent" not in attrs or not attrs["discount_percent"]):
            discount = round(((compare_price - price) / compare_price) * 100, 1)
        elif compare_price > 0 and compare_price <= price:
            discount = 0.0

        attrs["price"] = price
        attrs["compare_price"] = compare_price
        attrs["discount_percent"] = discount
        return attrs

    def get_image_url(self, obj):
        from apis.cdn_utils import get_st_image_url
        return get_st_image_url(obj.image)

    def get_students_count(self, obj):
        from .models import CourseEnrollments
        return CourseEnrollments.objects.filter(course=obj).count()

    def get_rating(self, obj):
        from .models import Ratings
        from django.db.models import Avg
        avg = Ratings.objects.filter(course=obj).aggregate(Avg("rating"))["rating__avg"]
        return round(float(avg), 1) if avg is not None else None

    def get_videos(self, obj):
        from apis.cdn_utils import get_st_video_url, get_st_image_url
        has_access = _user_has_course_access(self.context.get("request"), obj)
        vids = obj.courses_video_id.filter(status="active").order_by("created_at")
        if not vids.exists():
            vids = obj.courses_video_id.all().order_by("created_at")
        results = []
        for v in vids:
            sec = getattr(v, "duration_seconds", 0) or 0
            dur_min = max(1, round(sec / 60)) if sec > 0 else 2
            results.append({
                "video_id": v.video_id,
                "title": v.title,
                "description": v.description,
                "video_url": get_st_video_url(v.video) if has_access else "",
                "is_locked": not has_access,
                "image_url": get_st_image_url(v.image),
                "duration_seconds": sec,
                "duration": f"{sec // 60}:{sec % 60:02d}" if sec > 0 else "",
                "duration_minutes": dur_min,
                "like": v.like,
                "views": v.views,
                "created_at": v.created_at.isoformat() if hasattr(v, "created_at") and v.created_at else None
            })
        return results

    def to_representation(self, instance):
        data = super().to_representation(instance)
        has_access = _user_has_course_access(self.context.get("request"), instance)
        # If the course has no explicit CourseModules (or modules have 0 lessons),
        # but has Videos assigned to it in st_videos, automatically synthesize a
        # complete video curriculum module so lessons, durations, and video lectures appear!
        existing_modules = data.get("modules") or []
        has_lessons = any(len(m.get("lessons") or []) > 0 for m in existing_modules)

        if not has_lessons:
            course_videos = instance.courses_video_id.filter(status="active").order_by("created_at")
            if not course_videos.exists():
                course_videos = instance.courses_video_id.all().order_by("created_at")

            if course_videos.exists():
                from apis.cdn_utils import get_st_video_url, get_st_image_url
                synthesized_lessons = []
                for idx, v in enumerate(course_videos, start=1):
                    sec = getattr(v, "duration_seconds", 0) or 0
                    dur_min = max(1, round(sec / 60)) if sec > 0 else 2
                    synthesized_lessons.append({
                        "lesson_id": v.video_id,
                        "title": v.title,
                        "lesson_type": "video",
                        "duration_seconds": sec,
                        "duration_minutes": dur_min,
                        "duration": f"{sec // 60}:{sec % 60:02d}" if sec > 0 else f"{dur_min}:00",
                        "is_free_preview": not instance.is_paid,
                        "is_locked": not has_access,
                        "order": idx,
                        "video_url": get_st_video_url(v.video) if has_access else "",
                        "image_url": get_st_image_url(v.image),
                        "description": v.description,
                    })
                data["modules"] = [
                    {
                        "module_id": f"mod_{instance.course_id}_videos",
                        "title": "Course Curriculum & Video Lessons",
                        "description": f"Video lectures and walkthroughs for {instance.name}",
                        "order": 1,
                        "lessons": synthesized_lessons,
                    }
                ]
        return data


class CourseEnrollmentSerializer(serializers.ModelSerializer):
    course = CourseDetailSerializer(read_only=True)
    course_name = serializers.ReadOnlyField(source="course.name")

    class Meta:
        model = CourseEnrollments
        fields = ["enrollment_id", "user", "course", "course_name", "progress_percent", "completed_videos", "is_completed", "enrolled_at", "completed_at"]


# ==============================================================================
# 7. INTERNSHIPS & COMPANIES SERIALIZERS
# ==============================================================================

class CompanySerializer(serializers.ModelSerializer):
    roadmaps = CompanyRoadmapSerializer(many=True, read_only=True)
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = Companies
        fields = ["company_id", "name", "image", "image_url", "description", "status", "roadmaps", "created_at"]
        extra_kwargs = {
            "company_id": {"required": False},
            "image": {"required": False, "allow_blank": True},
            "description": {"required": False, "allow_blank": True}
        }

    def get_image_url(self, obj):
        from apis.cdn_utils import get_st_image_url
        return get_st_image_url(obj.image)


class InternshipSerializer(serializers.ModelSerializer):
    company = CompanySerializer(read_only=True)
    company_id = serializers.CharField(write_only=True, required=False, allow_null=True, allow_blank=True)
    company_image_url = serializers.SerializerMethodField()

    class Meta:
        model = Internship
        fields = [
            "internship_id", "name", "company", "company_id", "company_name", "company_image", "company_image_url",
            "is_paid", "type", "role_type", "eligibility", "salary_package", "skills", "description",
            "basic_qualities", "preferred_qualities", "location", "deadline", "price", "apply_link",
            "status", "created_at"
        ]
        extra_kwargs = {
            "internship_id": {"required": False},
            "location": {"required": False, "allow_blank": True},
            "deadline": {"required": False, "allow_blank": True},
            "price": {"required": False},
            "apply_link": {"required": False, "allow_null": True, "allow_blank": True},
            "company_image": {"required": False, "allow_blank": True},
            "eligibility": {"required": False, "allow_blank": True},
        }

    def get_company_image_url(self, obj):
        from apis.cdn_utils import get_st_image_url
        raw = (getattr(obj, "company_image", "") or "").strip()
        if not raw and getattr(obj, "company", None):
            raw = (getattr(obj.company, "image", "") or "").strip()
        return get_st_image_url(raw) if raw else ""


class InternshipApplicationSerializer(serializers.ModelSerializer):
    internship_title = serializers.ReadOnlyField(source="internship.name")
    company_name = serializers.ReadOnlyField(source="internship.company.name")

    class Meta:
        model = InternshipApplications
        fields = [
            "application_id", "internship", "internship_title", "company_name",
            "user", "resume", "cover_letter", "portfolio_url", "status", "applied_at"
        ]


# ==============================================================================
# 8. NOTIFICATIONS SERIALIZER
# ==============================================================================

class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notifications
        fields = ["notification_id", "user", "title", "body", "category", "icon", "read", "action_url", "created_at"]


# Serializers used by the SkilTrix API viewsets.
TestCaseSerializer = TestCasePublicSerializer
CourseSerializer = CourseDetailSerializer
VideoSerializer = VideoDetailSerializer


class UserProblemStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserProblemStatus
        fields = "__all__"


class VideoProgressSerializer(serializers.ModelSerializer):
    class Meta:
        model = VideoProgress
        fields = "__all__"


class VideoNoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = VideoNotes
        fields = "__all__"


class LanguageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Language
        fields = ["language_id", "name", "status"]
        extra_kwargs = {
            "language_id": {"required": False}
        }


class CodeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Code
        fields = "__all__"


# CommentSerializer defined above


class RatingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ratings
        fields = "__all__"


class LikeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Likes
        fields = "__all__"


class DiscussionLikeSerializer(serializers.ModelSerializer):
    class Meta:
        model = DiscussionLikes
        fields = "__all__"


class DiscussionBookmarkSerializer(serializers.ModelSerializer):
    class Meta:
        model = DiscussionBookmarks
        fields = "__all__"


class SavedInternshipSerializer(serializers.ModelSerializer):
    internship = InternshipSerializer(read_only=True)

    class Meta:
        model = SavedInternships
        fields = ["saved_id", "user", "internship", "created_at"]
