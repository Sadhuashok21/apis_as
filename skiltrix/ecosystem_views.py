import uuid
from django.db.models import Q
from django.utils.text import slugify
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .ecosystem_models import (
    CourseEcosystemMeta,
    LearningPath,
    LearningPathStage,
    MarketplaceProject,
    ProjectSubmission,
    Technology,
)
from .models import CourseEnrollments, Courses, CmsCourse, CmsPage
from .views import _get_authenticated_user


def _is_admin(request) -> bool:
    user = _get_authenticated_user(request)
    if not user:
        return False
    role = str(getattr(user, "user_type", "") or getattr(user, "role", "") or "").lower()
    return bool(
        getattr(user, "is_superuser", False)
        or getattr(user, "is_staff", False)
        or role in ("admin", "super_admin", "super admin", "moderator")
    )


def _unique_slug(model_cls, base_title: str, raw_slug: str = "") -> str:
    base = slugify(raw_slug or base_title) or "item"
    slug = base[:120]
    counter = 1
    while model_cls.objects.filter(slug=slug).exists():
        slug = f"{base[:110]}-{counter}"
        counter += 1
    return slug


def _serialize_technology(t: Technology, include_links: bool = False) -> dict:
    data = {
        "tech_id": t.tech_id,
        "name": t.name,
        "slug": t.slug,
        "category": t.category,
        "description": t.description,
        "icon": t.icon,
        "difficulty": t.difficulty,
        "is_published": t.is_published,
        "prerequisites": [{"tech_id": p.tech_id, "name": p.name, "slug": p.slug} for p in t.prerequisites.all()],
        "related_technologies": [{"tech_id": r.tech_id, "name": r.name, "slug": r.slug} for r in t.related_technologies.all()],
    }
    if include_links:
        data["courses_count"] = t.courses.count()
        data["paths_count"] = t.learning_paths.filter(is_published=True).count()
        data["projects_count"] = t.projects.filter(is_published=True).count()
    return data


def _serialize_project(p: MarketplaceProject, user=None) -> dict:
    sub = None
    if user:
        s_obj = ProjectSubmission.objects.filter(project=p, user=user).first()
        if s_obj:
            sub = {
                "submission_id": s_obj.submission_id,
                "github_url": s_obj.github_url,
                "live_demo_url": s_obj.live_demo_url,
                "notes": s_obj.notes,
                "status": s_obj.status,
                "submitted_at": s_obj.submitted_at.isoformat() if s_obj.submitted_at else "",
            }
    cms_courses_list = list(CmsCourse.objects.filter(status="published").values("course_id", "title", "slug", "linked_course_id"))
    cat_courses_list = list(Courses.objects.values("course_id", "name"))

    def _resolve_tech_course_url(t) -> str:
        t_slug = (t.slug or "").lower()
        t_name = (t.name or "").lower()
        for cc in cms_courses_list:
            if cc["slug"].lower() == t_slug or cc["title"].lower() == t_name:
                return f"/courses/{cc['slug']}/"
        for kc in cat_courses_list:
            if kc["name"].lower() == t_name:
                return f"/courses/{kc['course_id']}"
        return f"/courses?search={t.name}"

    def _resolve_course_url(c) -> str:
        for cc in cms_courses_list:
            if cc.get("linked_course_id") == c.course_id or cc["title"].lower() == (c.name or "").lower():
                return f"/courses/{cc['slug']}/"
        return f"/courses/{c.course_id}"

    primary_course = None
    if p.linked_cms_page and p.linked_cms_page.course:
        pc = p.linked_cms_page.course
        primary_course = {
            "course_id": pc.course_id,
            "title": pc.title,
            "slug": pc.slug,
            "url": f"/courses/{pc.slug}/",
        }

    return {
        "project_id": p.project_id,
        "title": p.title,
        "slug": p.slug,
        "category": p.category,
        "cover_image": p.cover_image,
        "short_description": p.short_description,
        "difficulty": p.difficulty,
        "estimated_hours": p.estimated_hours,
        "is_free": p.is_free,
        "price": p.price,
        "technologies": [
            {"tech_id": t.tech_id, "name": t.name, "slug": t.slug, "course_url": _resolve_tech_course_url(t)}
            for t in p.technologies.all()
        ],
        "connected_courses": [
            {"course_id": c.course_id, "name": c.name, "url": _resolve_course_url(c)}
            for c in p.connected_courses.all()
        ],
        "primary_course": primary_course,
        "connected_paths": [{"path_id": lp.path_id, "title": lp.title, "slug": lp.slug} for lp in p.connected_paths.all()],
        "skills_required": p.skills_required,
        "learning_objectives": p.learning_objectives,
        "implementation_steps": p.implementation_steps,
        "starter_code": p.starter_code,
        "starter_language": p.starter_language,
        "expected_output": p.expected_output,
        "demo_url": p.demo_url,
        "linked_cms_page_id": p.linked_cms_page_id or "",
        "cms_url_path": p.linked_cms_page.url_path if p.linked_cms_page else "",
        "content_html": p.linked_cms_page.draft_html if p.linked_cms_page else "",
        "is_published": p.is_published,
        "submission": sub,
    }


def _serialize_learning_path(lp: LearningPath, completed_course_ids: set[str] | None = None) -> dict:
    completed_set = completed_course_ids or set()
    stages_out = []
    completed_stages = 0
    for st in lp.stages.select_related("course", "cms_course", "technology").all():
        is_done = bool(st.course_id and st.course_id in completed_set)
        if is_done:
            completed_stages += 1
        stages_out.append({
            "stage_id": st.stage_id,
            "stage_order": st.stage_order,
            "title": st.title,
            "description": st.description,
            "topics": st.topics,
            "course_id": st.course_id or "",
            "course_name": st.course.name if st.course else "",
            "cms_course_slug": st.cms_course.slug if st.cms_course else "",
            "tech_id": st.technology.tech_id if st.technology else "",
            "tech_name": st.technology.name if st.technology else "",
            "is_capstone": st.is_capstone,
            "completed": is_done,
        })

    total_stages = len(stages_out)
    progress_pct = round((completed_stages / total_stages) * 100) if total_stages else 0
    return {
        "path_id": lp.path_id,
        "title": lp.title,
        "slug": lp.slug,
        "category": lp.category,
        "description": lp.description,
        "career_outcome": lp.career_outcome,
        "cover_image": lp.cover_image,
        "difficulty": lp.difficulty,
        "estimated_weeks": lp.estimated_weeks,
        "is_published": lp.is_published,
        "order": lp.order,
        "technologies": [{"tech_id": t.tech_id, "name": t.name, "slug": t.slug} for t in lp.technologies.all()],
        "prerequisite_paths": [{"path_id": p.path_id, "title": p.title, "slug": p.slug} for p in lp.prerequisite_paths.all()],
        "recommended_next_path": (
            {"path_id": lp.recommended_next_path.path_id, "title": lp.recommended_next_path.title, "slug": lp.recommended_next_path.slug}
            if lp.recommended_next_path
            else None
        ),
        "capstone_projects": [
            {"project_id": pr.project_id, "title": pr.title, "slug": pr.slug, "difficulty": pr.difficulty}
            for pr in lp.capstone_projects.filter(is_published=True)
        ],
        "stages": stages_out,
        "progress_percent": progress_pct,
    }


class TechnologyListCreateView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        qs = Technology.objects.prefetch_related("prerequisites", "related_technologies").all()
        if not _is_admin(request):
            qs = qs.filter(is_published=True)
        cat = (request.GET.get("category") or "").strip()
        if cat:
            qs = qs.filter(category__iexact=cat)
        return Response({"status": True, "technologies": [_serialize_technology(t, include_links=True) for t in qs]})

    def post(self, request):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        data = request.data if isinstance(request.data, dict) else {}
        name = (data.get("name") or "").strip()
        if not name:
            return Response({"status": False, "error": "Technology name is required."}, status=status.HTTP_400_BAD_REQUEST)
        tech = Technology.objects.create(
            name=name,
            slug=_unique_slug(Technology, name, data.get("slug", "")),
            category=(data.get("category") or "Language").strip(),
            description=(data.get("description") or "").strip(),
            icon=(data.get("icon") or "code").strip(),
            difficulty=(data.get("difficulty") or "beginner").strip(),
            is_published=bool(data.get("is_published", True)),
        )
        if isinstance(data.get("prerequisite_ids"), list):
            tech.prerequisites.set(Technology.objects.filter(tech_id__in=data["prerequisite_ids"]))
        if isinstance(data.get("related_ids"), list):
            tech.related_technologies.set(Technology.objects.filter(tech_id__in=data["related_ids"]))
        return Response({"status": True, "technology": _serialize_technology(tech, include_links=True)}, status=status.HTTP_201_CREATED)


class TechnologyDetailView(APIView):
    permission_classes = [permissions.AllowAny]

    def patch(self, request, tech_id: str):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        tech = Technology.objects.filter(tech_id=tech_id).first()
        if not tech:
            return Response({"status": False, "error": "Technology not found."}, status=status.HTTP_404_NOT_FOUND)
        data = request.data if isinstance(request.data, dict) else {}
        for field in ("name", "category", "description", "icon", "difficulty"):
            if field in data:
                setattr(tech, field, str(data[field]).strip())
        if "is_published" in data:
            tech.is_published = bool(data["is_published"])
        tech.save()
        if isinstance(data.get("prerequisite_ids"), list):
            tech.prerequisites.set(Technology.objects.filter(tech_id__in=data["prerequisite_ids"]).exclude(tech_id=tech.tech_id))
        if isinstance(data.get("related_ids"), list):
            tech.related_technologies.set(Technology.objects.filter(tech_id__in=data["related_ids"]).exclude(tech_id=tech.tech_id))
        return Response({"status": True, "technology": _serialize_technology(tech, include_links=True)})

    def delete(self, request, tech_id: str):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        deleted, _ = Technology.objects.filter(tech_id=tech_id).delete()
        if not deleted:
            return Response({"status": False, "error": "Technology not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": True, "deleted": True})


class LearningPathListCreateView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        qs = LearningPath.objects.prefetch_related("technologies", "prerequisite_paths", "capstone_projects", "stages").all()
        if not _is_admin(request):
            qs = qs.filter(is_published=True)
        cat = (request.GET.get("category") or "").strip()
        if cat:
            qs = qs.filter(category__iexact=cat)

        user = _get_authenticated_user(request)
        completed_ids: set[str] = set()
        if user:
            completed_ids = set(
                CourseEnrollments.objects.filter(user=user, progress_percent__gte=100).values_list("course__course_id", flat=True)
            )
        return Response({"status": True, "learning_paths": [_serialize_learning_path(lp, completed_ids) for lp in qs]})

    def post(self, request):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        data = request.data if isinstance(request.data, dict) else {}
        title = (data.get("title") or "").strip()
        if not title:
            return Response({"status": False, "error": "Learning path title is required."}, status=status.HTTP_400_BAD_REQUEST)
        lp = LearningPath.objects.create(
            title=title,
            slug=_unique_slug(LearningPath, title, data.get("slug", "")),
            category=(data.get("category") or "Software Engineering").strip(),
            description=(data.get("description") or "").strip(),
            career_outcome=(data.get("career_outcome") or "").strip(),
            cover_image=(data.get("cover_image") or "").strip(),
            difficulty=(data.get("difficulty") or "beginner").strip(),
            estimated_weeks=int(data.get("estimated_weeks") or 8),
            is_published=bool(data.get("is_published", True)),
            order=int(data.get("order") or 0),
        )
        if isinstance(data.get("tech_ids"), list):
            lp.technologies.set(Technology.objects.filter(tech_id__in=data["tech_ids"]))
        if isinstance(data.get("stages"), list):
            for idx, st in enumerate(data["stages"], start=1):
                if not isinstance(st, dict) or not (st.get("title") or "").strip():
                    continue
                LearningPathStage.objects.create(
                    learning_path=lp,
                    stage_order=int(st.get("stage_order") or idx),
                    title=st["title"].strip(),
                    description=(st.get("description") or "").strip(),
                    topics=st.get("topics") if isinstance(st.get("topics"), list) else [],
                    course=Courses.objects.filter(course_id=st.get("course_id")).first() if st.get("course_id") else None,
                    cms_course=CmsCourse.objects.filter(slug=st.get("cms_course_slug")).first() if st.get("cms_course_slug") else None,
                    technology=Technology.objects.filter(tech_id=st.get("tech_id")).first() if st.get("tech_id") else None,
                    is_capstone=bool(st.get("is_capstone", False)),
                )
        return Response({"status": True, "learning_path": _serialize_learning_path(lp)}, status=status.HTTP_201_CREATED)


class LearningPathDetailView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request, path_key: str):
        lp = (
            LearningPath.objects.prefetch_related("technologies", "prerequisite_paths", "capstone_projects", "stages")
            .filter(Q(slug=path_key) | Q(path_id=path_key))
            .first()
        )
        if not lp or (not lp.is_published and not _is_admin(request)):
            return Response({"status": False, "error": "Learning path not found."}, status=status.HTTP_404_NOT_FOUND)
        user = _get_authenticated_user(request)
        completed_ids: set[str] = set()
        if user:
            completed_ids = set(
                CourseEnrollments.objects.filter(user=user, progress_percent__gte=100).values_list("course__course_id", flat=True)
            )
        return Response({"status": True, "learning_path": _serialize_learning_path(lp, completed_ids)})

    def patch(self, request, path_key: str):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        lp = LearningPath.objects.filter(Q(slug=path_key) | Q(path_id=path_key)).first()
        if not lp:
            return Response({"status": False, "error": "Learning path not found."}, status=status.HTTP_404_NOT_FOUND)
        data = request.data if isinstance(request.data, dict) else {}
        for field in ("title", "category", "description", "career_outcome", "cover_image", "difficulty"):
            if field in data:
                setattr(lp, field, str(data[field]).strip())
        if "estimated_weeks" in data:
            lp.estimated_weeks = int(data["estimated_weeks"] or 8)
        if "is_published" in data:
            lp.is_published = bool(data["is_published"])
        lp.save()
        if isinstance(data.get("tech_ids"), list):
            lp.technologies.set(Technology.objects.filter(tech_id__in=data["tech_ids"]))
        if isinstance(data.get("stages"), list):
            lp.stages.all().delete()
            for idx, st in enumerate(data["stages"], start=1):
                if not isinstance(st, dict) or not (st.get("title") or "").strip():
                    continue
                LearningPathStage.objects.create(
                    learning_path=lp,
                    stage_order=int(st.get("stage_order") or idx),
                    title=st["title"].strip(),
                    description=(st.get("description") or "").strip(),
                    topics=st.get("topics") if isinstance(st.get("topics"), list) else [],
                    course=Courses.objects.filter(course_id=st.get("course_id")).first() if st.get("course_id") else None,
                    cms_course=CmsCourse.objects.filter(slug=st.get("cms_course_slug")).first() if st.get("cms_course_slug") else None,
                    technology=Technology.objects.filter(tech_id=st.get("tech_id")).first() if st.get("tech_id") else None,
                    is_capstone=bool(st.get("is_capstone", False)),
                )
        return Response({"status": True, "learning_path": _serialize_learning_path(lp)})

    def delete(self, request, path_key: str):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        deleted, _ = LearningPath.objects.filter(Q(slug=path_key) | Q(path_id=path_key)).delete()
        if not deleted:
            return Response({"status": False, "error": "Learning path not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": True, "deleted": True})


class MarketplaceProjectListCreateView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        # Auto-sync any published project CmsPages that don't yet have a MarketplaceProject row
        missing_pages = (
            CmsPage.objects.select_related("course")
            .filter(page_type__in=("project", "both"), status="published", is_archived=False)
            .exclude(marketplace_projects__isnull=False)
        )
        for cp in missing_pages:
            MarketplaceProject.objects.create(
                title=cp.title,
                slug=_unique_slug(MarketplaceProject, cp.title, cp.slug),
                category=(cp.course.category or "Web Development").strip(),
                short_description=(cp.seo_description or f"Hands-on project guide: {cp.title}").strip(),
                difficulty="intermediate",
                is_free=True,
                linked_cms_page=cp,
                demo_url=cp.url_path,
                is_published=True,
            )

        qs = MarketplaceProject.objects.prefetch_related("technologies", "connected_courses", "connected_paths").all()
        if not _is_admin(request):
            qs = qs.filter(is_published=True)

        category = (request.GET.get("category") or "").strip()
        difficulty = (request.GET.get("difficulty") or "").strip()
        tech = (request.GET.get("technology") or "").strip()
        free_param = (request.GET.get("free") or "").strip().lower()
        q = (request.GET.get("q") or "").strip()

        if category and category.lower() != "all":
            qs = qs.filter(category__iexact=category)
        if difficulty and difficulty.lower() != "all":
            qs = qs.filter(difficulty__iexact=difficulty)
        if tech:
            qs = qs.filter(Q(technologies__slug__iexact=tech) | Q(technologies__name__iexact=tech) | Q(technologies__tech_id=tech)).distinct()
        if free_param in ("true", "1", "free"):
            qs = qs.filter(is_free=True)
        elif free_param in ("false", "0", "premium", "paid"):
            qs = qs.filter(is_free=False)
        if q:
            qs = qs.filter(Q(title__icontains=q) | Q(short_description__icontains=q) | Q(category__icontains=q))

        user = _get_authenticated_user(request)
        page = max(1, int(request.GET.get("page", 1) or 1))
        page_size = min(50, max(1, int(request.GET.get("page_size", 24) or 24)))
        total = qs.count()
        items = qs[(page - 1) * page_size : page * page_size]

        cat_qs = MarketplaceProject.objects.all()
        if not _is_admin(request):
            cat_qs = cat_qs.filter(is_published=True)
        raw_cats = cat_qs.values_list("category", flat=True).distinct()
        categories = sorted({str(c).strip() for c in raw_cats if str(c or "").strip()}, key=str.lower)

        return Response({
            "status": True,
            "total": total,
            "page": page,
            "categories": categories,
            "projects": [_serialize_project(p, user=user) for p in items],
        })

    def post(self, request):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        data = request.data if isinstance(request.data, dict) else {}
        title = (data.get("title") or "").strip()
        if not title:
            return Response({"status": False, "error": "Project title is required."}, status=status.HTTP_400_BAD_REQUEST)
        proj = MarketplaceProject.objects.create(
            title=title,
            slug=_unique_slug(MarketplaceProject, title, data.get("slug", "")),
            category=(data.get("category") or "Web Development").strip(),
            cover_image=(data.get("cover_image") or "").strip(),
            short_description=(data.get("short_description") or "").strip(),
            difficulty=(data.get("difficulty") or "beginner").strip(),
            estimated_hours=int(data.get("estimated_hours") or 6),
            is_free=bool(data.get("is_free", True)),
            price=float(data.get("price") or 0.0),
            skills_required=data.get("skills_required") if isinstance(data.get("skills_required"), list) else [],
            learning_objectives=data.get("learning_objectives") if isinstance(data.get("learning_objectives"), list) else [],
            implementation_steps=data.get("implementation_steps") if isinstance(data.get("implementation_steps"), list) else [],
            starter_code=data.get("starter_code") or "",
            starter_language=(data.get("starter_language") or "python").strip(),
            expected_output=data.get("expected_output") or "",
            demo_url=(data.get("demo_url") or "").strip(),
            is_published=bool(data.get("is_published", True)),
        )
        if isinstance(data.get("tech_ids"), list):
            proj.technologies.set(Technology.objects.filter(tech_id__in=data["tech_ids"]))
        if isinstance(data.get("course_ids"), list):
            proj.connected_courses.set(Courses.objects.filter(course_id__in=data["course_ids"]))
        if isinstance(data.get("path_ids"), list):
            proj.connected_paths.set(LearningPath.objects.filter(path_id__in=data["path_ids"]))
        return Response({"status": True, "project": _serialize_project(proj)}, status=status.HTTP_201_CREATED)


class MarketplaceProjectDetailView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request, project_key: str):
        proj = (
            MarketplaceProject.objects.prefetch_related("technologies", "connected_courses", "connected_paths")
            .filter(Q(slug=project_key) | Q(project_id=project_key))
            .first()
        )
        if not proj or (not proj.is_published and not _is_admin(request)):
            return Response({"status": False, "error": "Project not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": True, "project": _serialize_project(proj, user=_get_authenticated_user(request))})

    def patch(self, request, project_key: str):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        proj = MarketplaceProject.objects.filter(Q(slug=project_key) | Q(project_id=project_key)).first()
        if not proj:
            return Response({"status": False, "error": "Project not found."}, status=status.HTTP_404_NOT_FOUND)
        data = request.data if isinstance(request.data, dict) else {}
        for field in (
            "title", "category", "cover_image", "short_description", "difficulty",
            "starter_code", "starter_language", "expected_output", "demo_url"
        ):
            if field in data:
                setattr(proj, field, str(data[field]))
        for json_field in ("skills_required", "learning_objectives", "implementation_steps"):
            if json_field in data and isinstance(data[json_field], list):
                setattr(proj, json_field, data[json_field])
        if "estimated_hours" in data:
            proj.estimated_hours = int(data["estimated_hours"] or 6)
        if "is_free" in data:
            proj.is_free = bool(data["is_free"])
        if "price" in data:
            proj.price = float(data["price"] or 0.0)
        if "is_published" in data:
            proj.is_published = bool(data["is_published"])
        proj.save()
        if isinstance(data.get("tech_ids"), list):
            proj.technologies.set(Technology.objects.filter(tech_id__in=data["tech_ids"]))
        if isinstance(data.get("course_ids"), list):
            proj.connected_courses.set(Courses.objects.filter(course_id__in=data["course_ids"]))
        if isinstance(data.get("path_ids"), list):
            proj.connected_paths.set(LearningPath.objects.filter(path_id__in=data["path_ids"]))
        return Response({"status": True, "project": _serialize_project(proj)})

    def delete(self, request, project_key: str):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        proj = MarketplaceProject.objects.select_related("linked_cms_page").filter(Q(slug=project_key) | Q(project_id=project_key)).first()
        if not proj:
            return Response({"status": False, "error": "Project not found."}, status=status.HTTP_404_NOT_FOUND)
        linked_page = proj.linked_cms_page
        proj.delete()
        if linked_page:
            if linked_page.page_type == "both":
                linked_page.page_type = "theory"
                linked_page.save(update_fields=["page_type"])
            elif linked_page.page_type == "project":
                linked_page.is_archived = True
                linked_page.status = "draft"
                linked_page.save(update_fields=["is_archived", "status"])
        return Response({"status": True, "deleted": True})


class ProjectSubmitView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, project_key: str):
        user = _get_authenticated_user(request)
        if not user:
            return Response({"status": False, "error": "Sign in required to submit a project."}, status=status.HTTP_401_UNAUTHORIZED)
        proj = MarketplaceProject.objects.filter(Q(slug=project_key) | Q(project_id=project_key)).first()
        if not proj:
            return Response({"status": False, "error": "Project not found."}, status=status.HTTP_404_NOT_FOUND)
        data = request.data if isinstance(request.data, dict) else {}
        github_url = (data.get("github_url") or "").strip()
        if not github_url:
            return Response({"status": False, "error": "GitHub repository URL is required."}, status=status.HTTP_400_BAD_REQUEST)

        sub, _ = ProjectSubmission.objects.update_or_create(
            project=proj,
            user=user,
            defaults={
                "github_url": github_url[:500],
                "live_demo_url": (data.get("live_demo_url") or "").strip()[:500],
                "notes": (data.get("notes") or "").strip(),
                "status": "completed" if data.get("mark_completed") else "submitted",
            },
        )
        return Response({
            "status": True,
            "submission": {
                "submission_id": sub.submission_id,
                "github_url": sub.github_url,
                "live_demo_url": sub.live_demo_url,
                "notes": sub.notes,
                "status": sub.status,
            },
        })


class CourseEcosystemMetaView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request, course_id: str):
        course = Courses.objects.filter(course_id=course_id).first()
        if not course:
            return Response({"status": False, "error": "Course not found."}, status=status.HTTP_404_NOT_FOUND)
        meta, _ = CourseEcosystemMeta.objects.get_or_create(course=course)
        related_paths = LearningPath.objects.filter(stages__course=course, is_published=True).distinct()
        related_projects = MarketplaceProject.objects.filter(connected_courses=course, is_published=True).distinct()
        return Response({
            "status": True,
            "meta": {
                "course_id": course.course_id,
                "course_name": course.name,
                "is_project_course": meta.is_project_course,
                "estimated_hours": meta.estimated_hours,
                "learning_objectives": meta.learning_objectives,
                "technologies": [{"tech_id": t.tech_id, "name": t.name, "slug": t.slug} for t in meta.technologies.all()],
                "prerequisites": [{"course_id": c.course_id, "name": c.name} for c in meta.prerequisites.all()],
                "recommended_next_courses": [{"course_id": c.course_id, "name": c.name} for c in meta.recommended_next_courses.all()],
                "learning_paths": [{"path_id": p.path_id, "title": p.title, "slug": p.slug} for p in related_paths],
                "projects": [{"project_id": pr.project_id, "title": pr.title, "slug": pr.slug, "difficulty": pr.difficulty} for pr in related_projects],
            },
        })

    def patch(self, request, course_id: str):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        course = Courses.objects.filter(course_id=course_id).first()
        if not course:
            return Response({"status": False, "error": "Course not found."}, status=status.HTTP_404_NOT_FOUND)
        meta, _ = CourseEcosystemMeta.objects.get_or_create(course=course)
        data = request.data if isinstance(request.data, dict) else {}
        if "is_project_course" in data:
            meta.is_project_course = bool(data["is_project_course"])
        if "estimated_hours" in data:
            meta.estimated_hours = int(data["estimated_hours"] or 10)
        if isinstance(data.get("learning_objectives"), list):
            meta.learning_objectives = data["learning_objectives"]
        meta.save()
        if isinstance(data.get("tech_ids"), list):
            meta.technologies.set(Technology.objects.filter(tech_id__in=data["tech_ids"]))
        if isinstance(data.get("prerequisite_ids"), list):
            meta.prerequisites.set(Courses.objects.filter(course_id__in=data["prerequisite_ids"]).exclude(course_id=course.course_id))
        if isinstance(data.get("next_course_ids"), list):
            meta.recommended_next_courses.set(Courses.objects.filter(course_id__in=data["next_course_ids"]).exclude(course_id=course.course_id))
        return self.get(request, course_id)


class SmartRecommendationView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        user = _get_authenticated_user(request)
        completed_course_ids: set[str] = set()
        learned_tech_ids: set[int] = set()
        completed_courses: list[Courses] = []

        if user:
            enrollments = CourseEnrollments.objects.select_related("course").filter(user=user)
            for e in enrollments:
                if e.progress_percent >= 100:
                    completed_course_ids.add(e.course.course_id)
                    completed_courses.append(e.course)

        celebrations = []
        recommended_courses = []
        seen_next_ids: set[str] = set()

        for c in completed_courses:
            meta = CourseEcosystemMeta.objects.prefetch_related("recommended_next_courses", "technologies").filter(course=c).first()
            if meta:
                for t in meta.technologies.all():
                    learned_tech_ids.add(t.id)
                for nxt in meta.recommended_next_courses.all():
                    if nxt.course_id in completed_course_ids or nxt.course_id in seen_next_ids:
                        continue
                    seen_next_ids.add(nxt.course_id)
                    nxt_meta = CourseEcosystemMeta.objects.prefetch_related("prerequisites").filter(course=nxt).first()
                    missing_prereqs = [
                        p.name for p in (nxt_meta.prerequisites.all() if nxt_meta else [])
                        if p.course_id not in completed_course_ids
                    ]
                    celebrations.append({
                        "completed_course_id": c.course_id,
                        "completed_course_name": c.name,
                        "headline": f"Congratulations! You completed {c.name}.",
                        "next_step_text": f"Ready for the next step? Start {nxt.name}.",
                        "recommended_course_id": nxt.course_id,
                        "recommended_course_name": nxt.name,
                        "missing_prerequisites": missing_prereqs,
                    })
                    recommended_courses.append({
                        "course_id": nxt.course_id,
                        "name": nxt.name,
                        "type": nxt.type,
                        "is_paid": nxt.is_paid,
                        "price": nxt.price,
                        "missing_prerequisites": missing_prereqs,
                        "reason": f"Recommended after completing {c.name}",
                    })

        # Recommend Learning Paths & Projects based on learned technologies or active paths
        paths_qs = LearningPath.objects.prefetch_related("technologies", "stages", "capstone_projects").filter(is_published=True)
        if learned_tech_ids:
            paths_qs = paths_qs.filter(technologies__id__in=learned_tech_ids).distinct()
        recommended_paths = [_serialize_learning_path(lp, completed_course_ids) for lp in paths_qs[:4]]

        proj_qs = MarketplaceProject.objects.prefetch_related("technologies", "connected_courses", "connected_paths").filter(is_published=True)
        if completed_course_ids or learned_tech_ids:
            proj_qs = proj_qs.filter(
                Q(connected_courses__course_id__in=completed_course_ids) | Q(technologies__id__in=learned_tech_ids)
            ).distinct()
        recommended_projects = [_serialize_project(p, user=user) for p in proj_qs[:6]]

        return Response({
            "status": True,
            "celebrations": celebrations,
            "recommended_courses": recommended_courses,
            "recommended_paths": recommended_paths,
            "recommended_projects": recommended_projects,
        })


class ProjectFromCmsPageView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        if not _is_admin(request):
            return Response({"status": False, "error": "Admin privileges required."}, status=status.HTTP_403_FORBIDDEN)
        data = request.data if isinstance(request.data, dict) else {}
        page_id = (data.get("page_id") or "").strip()
        if not page_id:
            return Response({"status": False, "error": "page_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        cms_page = CmsPage.objects.select_related("course").filter(page_id=page_id).first()
        if not cms_page:
            return Response({"status": False, "error": "CMS page not found."}, status=status.HTTP_404_NOT_FOUND)

        req_type = str(data.get("page_type") or "both").strip().lower()
        if req_type not in ("theory", "project", "both"):
            req_type = "both"
        cms_page.page_type = req_type
        cms_page.save(update_fields=["page_type"])

        if req_type == "theory":
            return Response({"status": True, "page_type": "theory", "project": None}, status=status.HTTP_200_OK)

        target_proj_id = (data.get("project_id") or "").strip()
        proj = None
        if target_proj_id:
            proj = MarketplaceProject.objects.filter(project_id=target_proj_id).first()
            if proj:
                proj.linked_cms_page = cms_page
                proj.demo_url = cms_page.url_path
        if not proj:
            proj = MarketplaceProject.objects.filter(linked_cms_page=cms_page).first()
        if not proj:
            proj = MarketplaceProject.objects.create(
                title=cms_page.title,
                slug=_unique_slug(MarketplaceProject, cms_page.title, cms_page.slug),
                category=(data.get("category") or cms_page.course.category or "Web Development").strip(),
                short_description=(cms_page.seo_description or f"Hands-on project guide: {cms_page.title}").strip(),
                difficulty=(data.get("difficulty") or "intermediate").strip(),
                is_free=bool(data.get("is_free", True)),
                linked_cms_page=cms_page,
                demo_url=cms_page.url_path,
                is_published=(cms_page.status == "published"),
            )
        else:
            if not target_proj_id:
                proj.title = cms_page.title
            if data.get("category"):
                proj.category = str(data["category"]).strip()
            if data.get("difficulty"):
                proj.difficulty = str(data["difficulty"]).strip()
            proj.is_published = cms_page.status == "published"
            proj.save()

        if isinstance(data.get("tech_ids"), list):
            proj.technologies.set(Technology.objects.filter(tech_id__in=data["tech_ids"]))
        if isinstance(data.get("path_ids"), list):
            proj.connected_paths.set(LearningPath.objects.filter(path_id__in=data["path_ids"]))

        return Response({"status": True, "page_type": req_type, "project": _serialize_project(proj)}, status=status.HTTP_200_OK)
