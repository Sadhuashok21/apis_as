import os
import re
import json
import uuid
from pathlib import Path
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Q
from django.db.models.deletion import ProtectedError
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from django.utils.text import slugify
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny

from apis.cdn_utils import get_st_image_url
from .cms_models import (
    CmsBuildJob,
    CmsCourse,
    CmsCourseModule,
    CmsCourseProjectItem,
    CmsLearningPathItem,
    CmsMedia,
    CmsPage,
    CmsPageCategory,
    CmsPageTag,
    CmsPageVersion,
    StudentCmsPageProgress,
)
from .cms_generator import (
    generate_course_page_files,
    delete_course_page_files,
    update_cms_manifest,
    get_skiltrix_generated_root,
    jsx_to_html,
)


def _record_cms_page_version(page: CmsPage, change_note: str = "Updated", created_by: str = "admin") -> None:
    last_ver = CmsPageVersion.objects.filter(page=page).aggregate(m=Max("version_number")).get("m") or 0
    CmsPageVersion.objects.create(
        page=page,
        version_number=last_ver + 1,
        title=page.title,
        draft_html=page.draft_html or "",
        draft_css=page.draft_css or "",
        draft_js=page.draft_js or "",
        seo_title=page.seo_title or "",
        seo_description=page.seo_description or "",
        change_note=change_note[:300],
        created_by=created_by[:120],
    )


def _json_body(request):
    if isinstance(getattr(request, "data", None), dict):
        return request.data
    if request.body:
        try:
            return json.loads(request.body.decode("utf-8"))
        except Exception:
            return {}
    return {}


def _resolve_user(request):
    if getattr(request, "user", None) and getattr(request.user, "is_authenticated", False):
        return request.user
    from .views import _get_authenticated_user

    return _get_authenticated_user(request)


def _is_admin_user(user) -> bool:
    if not user:
        return False
    role = str(getattr(user, "user_type", "") or getattr(user, "role", "") or "").lower()
    return bool(
        getattr(user, "is_superuser", False)
        or getattr(user, "is_staff", False)
        or role in ("admin", "super_admin", "super admin", "moderator")
    )


def _require_admin(request):
    user = _resolve_user(request)
    if not user:
        return None, JsonResponse({"status": False, "message": "Authentication required"}, status=401)
    if not _is_admin_user(user):
        return None, JsonResponse({"status": False, "message": "Admin privileges required"}, status=403)
    return user, None


# ==============================================================================
# COURSE METADATA APIS
# ==============================================================================

@csrf_exempt
def _get_linked_videos_payload(linked_course_id: str) -> list:
    cid = (linked_course_id or "").strip()
    if not cid:
        return []
    from .models import Videos
    out = []
    for v in Videos.objects.filter(course__course_id=cid, status="active").order_by("id"):
        sec = getattr(v, "duration_seconds", 0) or 0
        out.append({
            "video_id": v.video_id,
            "title": v.title,
            "description": v.description or "",
            "duration_seconds": sec,
            "duration": f"{sec // 60}:{sec % 60:02d}" if sec > 0 else "Video",
            "views": v.views or 0,
            "likes": v.like or 0,
            "image_url": get_st_image_url(v.image) if v.image else "",
        })
    return out


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def cms_courses_api(request):
    """
    GET: List all courses with page counts and status.
    POST: Create a new course metadata record.
    """
    if request.method == "GET":
        from .models import Courses, Videos
        courses = list(CmsCourse.objects.all().order_by("order", "title"))
        linked_ids = [c.linked_course_id for c in courses if getattr(c, "linked_course_id", "")]
        linked_course_names = {}
        linked_video_counts = {}
        if linked_ids:
            for vc in Courses.objects.filter(course_id__in=linked_ids):
                linked_course_names[vc.course_id] = vc.name
            for vid_cid in Videos.objects.filter(course__course_id__in=linked_ids, status="active").values_list("course__course_id", flat=True):
                linked_video_counts[vid_cid] = linked_video_counts.get(vid_cid, 0) + 1

        data = []
        for c in courses:
            lcid = getattr(c, "linked_course_id", "") or ""
            data.append({
                "id": c.id,
                "course_id": c.course_id,
                "title": c.title,
                "slug": c.slug,
                "description": c.description,
                "category": c.category,
                "icon": c.icon,
                "image": c.image,
                "image_url": get_st_image_url(c.image) if c.image else "",
                "linked_course_id": lcid,
                "linked_course_name": linked_course_names.get(lcid, ""),
                "videos_count": linked_video_counts.get(lcid, 0),
                "status": c.status,
                "order": c.order,
                "pages_count": c.pages.count(),
                "published_count": c.pages.filter(status="published").count(),
                "created_at": c.created_at.isoformat(),
                "updated_at": c.updated_at.isoformat(),
            })
        return JsonResponse({"status": True, "courses": data})

    elif request.method == "POST":
        _, err = _require_admin(request)
        if err:
            return err
        body = _json_body(request)
        title = body.get("title", "").strip()
        if not title:
            return JsonResponse({"status": False, "message": "Course title is required"}, status=400)

        slug = slugify(body.get("slug") or title)
        # Ensure unique slug
        base_slug = slug
        counter = 1
        while CmsCourse.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{counter}"
            counter += 1

        course = CmsCourse.objects.create(
            course_id=body.get("course_id") or str(uuid.uuid4())[:12],
            title=title,
            slug=slug,
            description=body.get("description", "").strip(),
            category=body.get("category", "languages"),
            icon=body.get("icon", "book-open"),
            image=(body.get("image") or "").strip(),
            linked_course_id=(body.get("linked_course_id") or "").strip(),
            status=body.get("status", "published"),
            order=int(body.get("order", 0)),
        )

        return JsonResponse({
            "status": True,
            "message": "Course created successfully",
            "course": {
                "course_id": course.course_id,
                "title": course.title,
                "slug": course.slug,
                "image": course.image,
                "image_url": get_st_image_url(course.image) if course.image else "",
                "linked_course_id": course.linked_course_id,
                "status": course.status,
            }
        })

    return JsonResponse({"status": False, "message": "Method not allowed"}, status=405)


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([AllowAny])
def cms_course_detail_api(request, course_id):
    """
    GET, PUT, DELETE for a specific course.
    """
    course = CmsCourse.objects.filter(course_id=course_id).first() or CmsCourse.objects.filter(slug=course_id).first()
    if not course:
        return JsonResponse({"status": False, "message": "Course not found"}, status=404)

    if request.method == "GET":
        return JsonResponse({
            "status": True,
            "course": {
                "id": course.id,
                "course_id": course.course_id,
                "title": course.title,
                "slug": course.slug,
                "description": course.description,
                "category": course.category,
                "icon": course.icon,
                "image": course.image,
                "image_url": get_st_image_url(course.image) if course.image else "",
                "linked_course_id": getattr(course, "linked_course_id", "") or "",
                "status": course.status,
                "order": course.order,
                "created_at": course.created_at.isoformat(),
                "updated_at": course.updated_at.isoformat(),
            }
        })

    elif request.method in ["PUT", "PATCH"]:
        _, err = _require_admin(request)
        if err:
            return err
        body = _json_body(request)
        if "title" in body:
            course.title = body["title"].strip()
        if "description" in body:
            course.description = body["description"].strip()
        if "category" in body:
            course.category = body["category"]
        if "icon" in body:
            course.icon = body["icon"]
        if "image" in body:
            course.image = (body["image"] or "").strip()
        if "linked_course_id" in body:
            course.linked_course_id = (body["linked_course_id"] or "").strip()
        if "status" in body:
            course.status = body["status"]
        if "order" in body:
            course.order = int(body["order"])
        course.save()
        return JsonResponse({
            "status": True,
            "message": "Course updated successfully",
            "course": {
                "course_id": course.course_id,
                "title": course.title,
                "slug": course.slug,
                "image": course.image,
                "image_url": get_st_image_url(course.image) if course.image else "",
                "linked_course_id": getattr(course, "linked_course_id", "") or "",
                "status": course.status,
            }
        })

    elif request.method == "DELETE":
        _, err = _require_admin(request)
        if err:
            return err
        try:
            course.delete()
        except ProtectedError:
            return JsonResponse(
                {"status": False, "message": "Cannot delete course while shared CMS pages are mapped to it."},
                status=409,
            )
        update_cms_manifest()
        return JsonResponse({"status": True, "message": "Course deleted successfully"})

    return JsonResponse({"status": False, "message": "Method not allowed"}, status=405)


# ==============================================================================
# PAGE METADATA & CONTENT APIS
# ==============================================================================

@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def cms_pages_api(request):
    """
    GET: List all pages (filterable by course_id, status, search).
    POST: Create a draft page metadata record.
    """
    if request.method == "GET":
        is_admin = _is_admin_user(_resolve_user(request))
        course_id = request.GET.get("course_id", "").strip()
        status = request.GET.get("status", "").strip()
        search = request.GET.get("search", "").strip()

        qs = CmsPage.objects.all().select_related("course", "parent", "category").annotate(usage_count=Count("course_mappings")).order_by("course__order", "page_order", "id")

        if not is_admin:
            qs = qs.filter(status="published", is_archived=False)
        elif status == "archived":
            qs = qs.filter(Q(is_archived=True) | Q(status="archived"))
        elif status:
            qs = qs.filter(status=status, is_archived=False)

        if course_id:
            qs = qs.filter(course__course_id=course_id)
        if search:
            qs = qs.filter(
                Q(title__icontains=search)
                | Q(course__title__icontains=search)
                | Q(slug__icontains=search)
            )

        data = []
        for p in qs:
            data.append({
                "id": p.id,
                "page_id": p.page_id,
                "course_id": p.course.course_id,
                "course_title": p.course.title,
                "course_slug": p.course.slug,
                "parent_id": p.parent.page_id if p.parent else None,
                "parent_title": p.parent.title if p.parent else None,
                "title": p.title,
                "slug": p.slug,
                "url_path": p.url_path,
                "file_path": p.file_path,
                "status": p.status,
                "page_type": getattr(p, "page_type", "theory"),
                "category_name": p.category.name if p.category else (p.course.category or "Programming"),
                "usage_count": getattr(p, "usage_count", 0),
                "page_order": p.page_order,
                "video_url": p.video_url,
                "created_at": p.created_at.isoformat(),
                "updated_at": p.updated_at.isoformat(),
            })

        return JsonResponse({"status": True, "pages": data, "count": len(data)})

    elif request.method == "POST":
        _, err = _require_admin(request)
        if err:
            return err
        body = _json_body(request)
        course_id = body.get("course_id", "").strip()
        title = body.get("title", "").strip()
        parent_id = body.get("parent_id")

        if not course_id or not title:
            return JsonResponse({"status": False, "message": "course_id and title are required"}, status=400)

        course = CmsCourse.objects.filter(course_id=course_id).first()
        if not course:
            return JsonResponse({"status": False, "message": "Course not found"}, status=404)

        parent_page = CmsPage.objects.filter(page_id=parent_id).first() if parent_id else None

        slug = slugify(body.get("slug") or title)
        base_slug = slug
        counter = 1
        while CmsPage.objects.filter(course=course, slug=slug).exists():
            slug = f"{base_slug}-{counter}"
            counter += 1

        # Calculate URL path
        if parent_page:
            url_path = f"{parent_page.url_path.rstrip('/')}/{slug}/"
        else:
            url_path = f"/courses/{course.slug}/{slug}/"

        page = CmsPage.objects.create(
            page_id=body.get("page_id") or str(uuid.uuid4())[:14],
            course=course,
            parent=parent_page,
            title=title,
            slug=slug,
            url_path=url_path,
            file_path="",
            css_path="",
            js_path="",
            page_order=int(body.get("page_order", course.pages.count() + 1)),
            status="draft",
            seo_title=body.get("seo_title", ""),
            seo_description=body.get("seo_description", ""),
            video_title=body.get("video_title", ""),
            video_url=body.get("video_url", ""),
            video_thumbnail=body.get("video_thumbnail", ""),
            video_target=body.get("video_target", "_blank"),
        )

        return JsonResponse({
            "status": True,
            "message": "Page draft created successfully",
            "page": {
                "page_id": page.page_id,
                "title": page.title,
                "slug": page.slug,
                "url_path": page.url_path,
                "status": page.status,
            }
        })

    return JsonResponse({"status": False, "message": "Method not allowed"}, status=405)


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([AllowAny])
def cms_page_detail_api(request, page_id):
    """
    GET: Get page metadata + read existing published content from disk (if exists).
    PUT/PATCH: Update page metadata.
    DELETE: Delete page metadata, remove generated files, and update manifest.
    """
    page = CmsPage.objects.filter(page_id=page_id).select_related("course", "parent", "prev_page", "next_page").first()
    if not page:
        return JsonResponse({"status": False, "message": "Page not found"}, status=404)

    if request.method == "GET":
        if not _is_admin_user(_resolve_user(request)) and (page.status != "published" or page.is_archived):
            return JsonResponse({"status": False, "message": "Page not found"}, status=404)
        # Prefer draft_html (always saved by Save Draft).
        # Fall back to reading from generated TSX file for published pages with no draft yet.
        existing_html = page.draft_html or ""
        existing_css = page.draft_css or ""
        existing_js = page.draft_js or ""

        if not existing_html and page.file_path:
            base_dir = Path(settings.BASE_DIR).parent
            tsx_path = base_dir / Path(page.file_path.replace("\\", "/"))
            if tsx_path.exists():
                try:
                    content = tsx_path.read_text(encoding="utf-8")
                    # Extract the inner HTML content from dangerouslySetInnerHTML={{ __html: `...` }}
                    m = re.search(
                        r'dangerouslySetInnerHTML=\{\{\s*__html:\s*`((?:\\.|[^`\\])*)`\s*\}\}',
                        content,
                        re.DOTALL,
                    )
                    if m:
                        raw_html = m.group(1).replace('\\`', '`').replace('\\$', '$').replace('\\\\', '\\')
                        existing_html = jsx_to_html(raw_html)
                except Exception as e:
                    print(f"Error reading TSX content: {e}")

        if not existing_css and page.css_path:
            base_dir = Path(settings.BASE_DIR).parent
            css_path = base_dir / Path(page.css_path.replace("\\", "/"))
            if css_path.exists():
                try:
                    existing_css = css_path.read_text(encoding="utf-8")
                except Exception:
                    pass

        linked_project = None
        try:
            from .ecosystem_models import MarketplaceProject
            mp = MarketplaceProject.objects.prefetch_related("technologies", "connected_paths").filter(linked_cms_page=page).first()
            if mp:
                linked_project = {
                    "project_id": mp.project_id,
                    "slug": mp.slug,
                    "category": mp.category,
                    "difficulty": mp.difficulty,
                    "is_published": mp.is_published,
                    "tech_ids": [t.tech_id for t in mp.technologies.all()],
                    "path_ids": [lp.path_id for lp in mp.connected_paths.all()],
                }
        except Exception:
            linked_project = None

        return JsonResponse({
            "status": True,
            "page": {
                "page_id": page.page_id,
                "course_id": page.course.course_id,
                "course_title": page.course.title,
                "course_slug": page.course.slug,
                "parent_id": page.parent.page_id if page.parent else None,
                "parent_title": page.parent.title if page.parent else None,
                "title": page.title,
                "slug": page.slug,
                "url_path": page.url_path,
                "file_path": page.file_path,
                "css_path": page.css_path,
                "js_path": page.js_path,
                "status": page.status,
                "page_type": getattr(page, "page_type", "theory"),
                "page_order": page.page_order,
                "seo_title": page.seo_title,
                "seo_description": page.seo_description,
                "video_title": page.video_title,
                "video_url": page.video_url,
                "video_thumbnail": page.video_thumbnail,
                "video_target": page.video_target,
                "prev_page_id": page.prev_page.page_id if page.prev_page else None,
                "next_page_id": page.next_page.page_id if page.next_page else None,
                "created_at": page.created_at.isoformat(),
                "updated_at": page.updated_at.isoformat(),
                "content_html": existing_html,
                "content_css": existing_css,
                "content_js": existing_js,
                "linked_project": linked_project,
            }
        })

    elif request.method in ["PUT", "PATCH"]:
        _, err = _require_admin(request)
        if err:
            return err
        body = _json_body(request)
        old_file_path = page.file_path
        old_url_path = page.url_path

        if "course_id" in body and body["course_id"]:
            new_course = CmsCourse.objects.filter(course_id=body["course_id"]).first()
            if new_course:
                page.course = new_course

        if body.get("page_type") in ("theory", "project", "both"):
            page.page_type = body["page_type"]

        if "parent_id" in body:
            pid = body["parent_id"]
            if pid:
                parent_obj = CmsPage.objects.filter(page_id=pid, course=page.course).first()
                if parent_obj and parent_obj.pk != page.pk:
                    page.parent = parent_obj
            else:
                page.parent = None

        if "title" in body:
            page.title = body["title"].strip()

        raw_slug = body.get("slug")
        if raw_slug is not None and str(raw_slug).strip():
            base_slug = slugify(str(raw_slug).strip()) or slugify(page.title) or "page"
            candidate = base_slug
            counter = 1
            while CmsPage.objects.filter(course=page.course, slug=candidate).exclude(pk=page.pk).exists():
                candidate = f"{base_slug}-{counter}"
                counter += 1
            page.slug = candidate

        if "seo_title" in body:
            page.seo_title = body["seo_title"].strip()
        if "seo_description" in body:
            page.seo_description = body["seo_description"].strip()
        if "video_title" in body:
            page.video_title = body["video_title"].strip()
        if "video_url" in body:
            page.video_url = body["video_url"].strip()
        if "video_thumbnail" in body:
            page.video_thumbnail = body["video_thumbnail"].strip()
        if "video_target" in body:
            page.video_target = body["video_target"]
        if "page_order" in body:
            page.page_order = int(body["page_order"])
        if "prev_page_id" in body:
            page.prev_page = CmsPage.objects.filter(page_id=body["prev_page_id"]).first()
        if "next_page_id" in body:
            page.next_page = CmsPage.objects.filter(page_id=body["next_page_id"]).first()

        # Persist draft content so it survives page refresh without publishing
        if "content_html" in body:
            page.draft_html = body["content_html"] or ""
        if "content_css" in body:
            page.draft_css = body["content_css"] or ""
        if "content_js" in body:
            page.draft_js = body["content_js"] or ""

        # Recompute hierarchical URL path whenever course, parent, or slug changes
        hierarchy = [page.slug]
        curr = page.parent
        while curr:
            hierarchy.insert(0, curr.slug)
            curr = curr.parent
        page.url_path = f"/courses/{page.course.slug}/{'/'.join(hierarchy)}/"

        if old_url_path != page.url_path and old_file_path:
            delete_course_page_files(old_file_path)

        page.save()
        _record_cms_page_version(page, change_note="Draft saved")
        if page.status == "published" and old_url_path != page.url_path:
            update_cms_manifest()

        return JsonResponse({
            "status": True,
            "message": "Page updated successfully",
            "page": {
                "page_id": page.page_id,
                "slug": page.slug,
                "url_path": page.url_path,
                "title": page.title,
            },
        })

    elif request.method == "DELETE":
        admin_user, err = _require_admin(request)
        if err:
            return err
        body = _json_body(request)
        if body.get("soft_archive") or request.GET.get("soft_archive") == "true":
            page.is_archived = True
            page.status = "draft"
            page.save(update_fields=["is_archived", "status"])
            _record_cms_page_version(
                page,
                change_note="Archived page",
                created_by=getattr(admin_user, "email", "") or getattr(admin_user, "username", "admin"),
            )
            return JsonResponse({"status": True, "archived": True, "message": "Page archived safely."})

        mappings = list(page.course_mappings.select_related("course", "module").all())
        if mappings:
            used_in = [
                {
                    "item_id": m.item_id,
                    "course_id": m.course.course_id,
                    "course_title": m.course.title,
                    "module_title": m.module.title if m.module else "General",
                }
                for m in mappings
            ]
            return JsonResponse({
                "status": False,
                "in_use": True,
                "used_in": used_in,
                "message": f"Page is currently mapped in {len(used_in)} course(s). Detach or archive it instead.",
            }, status=409)

        if page.file_path:
            delete_course_page_files(page.file_path)
        try:
            page.delete()
        except ProtectedError:
            return JsonResponse({"status": False, "in_use": True, "message": "Page is still referenced by course mappings."}, status=409)
        update_cms_manifest()
        return JsonResponse({"status": True, "message": "Page deleted successfully"})

    return JsonResponse({"status": False, "message": "Method not allowed"}, status=405)


@api_view(["POST"])
@permission_classes([AllowAny])
def cms_publish_page_api(request, page_id):
    """
    POST: Converts editor HTML/content into physical TSX/CSS/JS files,
    updates metadata, sets status to 'published', and refreshes manifest.json.
    """
    _, err = _require_admin(request)
    if err:
        return err
    if request.method != "POST":
        return JsonResponse({"status": False, "message": "POST required"}, status=405)

    page = CmsPage.objects.filter(page_id=page_id).select_related("course", "parent").first()
    if not page:
        return JsonResponse({"status": False, "message": "Page not found"}, status=404)

    body = _json_body(request)
    html_content = body.get("html_content", "").strip()
    custom_css = body.get("custom_css", "").strip()
    custom_js = body.get("custom_js", "").strip()

    # Optional metadata updates passed with publish
    old_file_path = page.file_path
    if body.get("title"):
        page.title = body["title"].strip()
    if body.get("slug"):
        base_slug = slugify(body["slug"].strip()) or slugify(page.title) or "page"
        candidate = base_slug
        counter = 1
        while CmsPage.objects.filter(course=page.course, slug=candidate).exclude(pk=page.pk).exists():
            candidate = f"{base_slug}-{counter}"
            counter += 1
        page.slug = candidate
    if body.get("seo_title"):
        page.seo_title = body["seo_title"].strip()
    if body.get("seo_description"):
        page.seo_description = body["seo_description"].strip()
    if "video_url" in body:
        page.video_url = body.get("video_url", "").strip()
        page.video_title = body.get("video_title", "").strip()
        page.video_thumbnail = body.get("video_thumbnail", "").strip()
        page.video_target = body.get("video_target", "_blank")

    if "prev_page_id" in body:
        page.prev_page = CmsPage.objects.filter(page_id=body["prev_page_id"]).first() if body.get("prev_page_id") else None
    if "next_page_id" in body:
        page.next_page = CmsPage.objects.filter(page_id=body["next_page_id"]).first() if body.get("next_page_id") else None

    # Determine slug hierarchy for nesting
    hierarchy_slugs = []
    curr = page.parent
    while curr:
        hierarchy_slugs.insert(0, curr.slug)
        curr = curr.parent
    hierarchy_slugs.append(page.slug)
    page.url_path = f"/courses/{page.course.slug}/{'/'.join(hierarchy_slugs)}/"

    # Intermediate parent topic breadcrumbs (CoursePageShell renders Home / Courses / CourseTitle and current page title)
    breadcrumbs = []
    curr_path = f"/courses/{page.course.slug}"
    curr_crumb = page.parent
    parent_crumbs = []
    while curr_crumb:
        parent_crumbs.insert(0, curr_crumb)
        curr_crumb = curr_crumb.parent

    for pc in parent_crumbs:
        curr_path = f"{curr_path}/{pc.slug}"
        breadcrumbs.append({"label": pc.title, "to": curr_path})

    # Prepare navigation links
    prev_link = {
        "title": page.prev_page.title,
        "path": page.prev_page.url_path
    } if page.prev_page else None

    next_link = {
        "title": page.next_page.title,
        "path": page.next_page.url_path
    } if page.next_page else None

    video_data = {
        "url": page.video_url,
        "thumbnail": page.video_thumbnail,
        "title": page.video_title or "Lecture Video",
        "target": page.video_target,
    } if page.video_url else None

    # Generate physical files!
    try:
        gen_res = generate_course_page_files(
            course_slug=page.course.slug,
            page_slug_hierarchy=hierarchy_slugs,
            page_title=page.title,
            course_title=page.course.title,
            html_content=html_content,
            custom_css=custom_css,
            custom_js=custom_js,
            breadcrumbs=breadcrumbs,
            prev_page=prev_link,
            next_page=next_link,
            video_data=video_data,
        )

        if old_file_path and old_file_path != gen_res["file_path"]:
            delete_course_page_files(old_file_path)

        page.file_path = gen_res["file_path"]
        page.css_path = gen_res["css_path"]
        page.js_path = gen_res["js_path"]
        page.draft_html = html_content
        page.draft_css = custom_css
        page.draft_js = custom_js
        page.status = "published"
        page.is_archived = False
        page.save()
        _record_cms_page_version(page, change_note="Published page")

        if getattr(page, "page_type", "theory") in ("project", "both"):
            from .ecosystem_models import MarketplaceProject
            mp = MarketplaceProject.objects.filter(linked_cms_page=page).first()
            if mp:
                mp.title = page.title
                mp.demo_url = page.url_path
                mp.is_published = True
                mp.save(update_fields=["title", "demo_url", "is_published"])
            else:
                base_slug = slugify(page.slug or page.title) or "project"
                cand_slug = base_slug[:120]
                c_idx = 1
                while MarketplaceProject.objects.filter(slug=cand_slug).exists():
                    cand_slug = f"{base_slug[:110]}-{c_idx}"
                    c_idx += 1
                MarketplaceProject.objects.create(
                    title=page.title,
                    slug=cand_slug,
                    category=(page.course.category or "Web Development").strip(),
                    short_description=(page.seo_description or f"Hands-on project guide: {page.title}").strip(),
                    difficulty="intermediate",
                    is_free=True,
                    linked_cms_page=page,
                    demo_url=page.url_path,
                    is_published=True,
                )

        # Update manifest.json
        manifest = update_cms_manifest()

        return JsonResponse({
            "status": True,
            "message": "Page published and compiled successfully!",
            "slug": page.slug,
            "url_path": page.url_path,
            "file_path": page.file_path,
            "css_path": page.css_path,
            "manifest_count": len(manifest),
        })

    except Exception as e:
        return JsonResponse({
            "status": False,
            "message": f"Compilation failed: {str(e)}"
        }, status=500)


# ==============================================================================
# HIERARCHY & NAVIGATION REORDER APIS
# ==============================================================================

@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def cms_navigation_tree_api(request, course_id):
    """
    GET: Returns nested hierarchical tree of all pages for a given course.
    POST: Batch updates page orders and parent relationships.
    """
    course = CmsCourse.objects.filter(course_id=course_id).first() or CmsCourse.objects.filter(slug=course_id).first()
    if not course:
        return JsonResponse({"status": False, "message": "Course not found"}, status=404)

    if request.method == "GET":
        is_admin = _is_admin_user(_resolve_user(request))
        qs = CmsPage.objects.select_related("parent").filter(course=course, is_archived=False)
        if not is_admin:
            qs = qs.filter(status="published")
        if request.GET.get("include_projects", "").lower() not in ("true", "1"):
            qs = qs.exclude(page_type="project")
        pages = list(qs.order_by("page_order", "id"))
        page_by_pid = {p.page_id: p for p in pages}

        # Build recursive hierarchy
        by_parent = {}
        for p in pages:
            pid = p.parent_id
            if pid not in by_parent:
                by_parent[pid] = []
            by_parent[pid].append({
                "page_id": p.page_id,
                "title": p.title,
                "slug": p.slug,
                "url_path": p.url_path,
                "status": p.status,
                "order": p.page_order,
                "parent_id": p.parent.page_id if p.parent else None,
            })

        def build_tree(parent_db_id):
            items = by_parent.get(parent_db_id, [])
            tree = []
            for it in items:
                db_item = page_by_pid.get(it["page_id"])
                children = build_tree(db_item.id) if db_item else []
                it["children"] = children
                tree.append(it)
            return tree

        tree = build_tree(None)
        linked_videos = _get_linked_videos_payload(getattr(course, "linked_course_id", "") or "")

        # Centralized Multi-Course Modules + Mapped Learning Path Items (single query, no N+1)
        items_qs = (
            CmsLearningPathItem.objects.select_related("cms_page", "cms_page__course", "module")
            .prefetch_related("prerequisites")
            .filter(course=course, cms_page__is_archived=False)
            .order_by("sequence_number", "id")
        )
        if not is_admin:
            items_qs = items_qs.filter(cms_page__status="published")

        items_by_mod = {}
        for item in items_qs:
            p = item.cms_page
            key = item.module.module_id if item.module else "__general__"
            items_by_mod.setdefault(key, []).append({
                "item_id": item.item_id,
                "page_id": p.page_id,
                "title": item.display_title_override or p.title,
                "original_title": p.title,
                "custom_description": item.custom_description,
                "slug": p.slug,
                "url_path": p.url_path,
                "status": p.status,
                "sequence_number": item.sequence_number,
                "is_required": item.is_required,
                "estimated_minutes": item.estimated_minutes or p.estimated_minutes,
                "source_course_title": p.course.title,
                "is_shared": p.course_id != course.course_id,
                "prerequisite_item_ids": [pr.item_id for pr in item.prerequisites.all()],
            })

        proj_items_qs = (
            CmsCourseProjectItem.objects.select_related("project", "module")
            .filter(course=course)
            .order_by("sequence_number", "id")
        )
        if not is_admin:
            proj_items_qs = proj_items_qs.filter(project__is_published=True)
        proj_by_mod = {}
        mapped_projects_list = []
        for pi in proj_items_qs:
            pr = pi.project
            pkey = pi.module.module_id if pi.module else "__general__"
            p_dict = {
                "item_id": pi.item_id,
                "project_id": pr.project_id,
                "title": pr.title,
                "slug": pr.slug,
                "category": pr.category,
                "difficulty": pr.difficulty,
                "short_description": pr.short_description,
                "cover_image": pr.cover_image,
                "is_free": pr.is_free,
                "price": pr.price,
                "is_published": pr.is_published,
                "sequence_number": pi.sequence_number,
            }
            proj_by_mod.setdefault(pkey, []).append(p_dict)
            mapped_projects_list.append(p_dict)

        modules_payload = []
        for mod in CmsCourseModule.objects.filter(course=course).order_by("sequence_number", "id"):
            modules_payload.append({
                "module_id": mod.module_id,
                "title": mod.title,
                "description": mod.description,
                "sequence_number": mod.sequence_number,
                "items": items_by_mod.get(mod.module_id, []),
                "projects": proj_by_mod.get(mod.module_id, []),
            })
        if "__general__" in items_by_mod or "__general__" in proj_by_mod:
            modules_payload.append({
                "module_id": "__general__",
                "title": "General",
                "description": "",
                "sequence_number": len(modules_payload) + 1,
                "items": items_by_mod.get("__general__", []),
                "projects": proj_by_mod.get("__general__", []),
            })

        from .ecosystem_models import MarketplaceProject
        proj_q = Q(linked_cms_page__course=course) | Q(linked_cms_page__course_mappings__course=course) | Q(course_folder_mappings__course=course)
        linked_cid = (getattr(course, "linked_course_id", "") or "").strip()
        if linked_cid:
            proj_q = proj_q | Q(connected_courses__course_id=linked_cid)
        proj_qs = MarketplaceProject.objects.filter(proj_q, is_published=True).distinct().order_by("id")
        seen_proj_ids = set()
        projects_payload = []
        for pr in proj_qs:
            if pr.project_id in seen_proj_ids:
                continue
            seen_proj_ids.add(pr.project_id)
            projects_payload.append({
                "project_id": pr.project_id,
                "title": pr.title,
                "slug": pr.slug,
                "category": pr.category,
                "difficulty": pr.difficulty,
                "short_description": pr.short_description,
                "cover_image": pr.cover_image,
                "is_free": pr.is_free,
                "price": pr.price,
            })

        return JsonResponse({
            "status": True,
            "tree": tree,
            "modules": modules_payload,
            "videos": linked_videos,
            "projects": projects_payload,
            "course": {
                "title": course.title,
                "slug": course.slug,
                "description": course.description,
                "category": course.category,
                "image": course.image,
                "image_url": get_st_image_url(course.image) if course.image else "",
                "linked_course_id": getattr(course, "linked_course_id", "") or "",
                "videos_count": len(linked_videos),
            },
        })

    elif request.method == "POST":
        _, err = _require_admin(request)
        if err:
            return err
        body = _json_body(request)
        reorder_list = body.get("pages", [])  # list of { page_id, order, parent_id }

        for item in reorder_list:
            p_id = item.get("page_id")
            order = item.get("order", 1)
            parent_id = item.get("parent_id")

            parent_obj = CmsPage.objects.filter(page_id=parent_id).first() if parent_id else None

            p = CmsPage.objects.filter(page_id=p_id, course=course).first()
            if p:
                p.page_order = int(order)
                p.parent = parent_obj
                p.save()

        update_cms_manifest()
        return JsonResponse({"status": True, "message": "Navigation hierarchy updated successfully"})

    return JsonResponse({"status": False, "message": "Method not allowed"}, status=405)


# ==============================================================================
# MEDIA LIBRARY APIS
# ==============================================================================

@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def cms_media_api(request):
    """
    GET: List media items with pagination.
    POST: Upload media item (image/thumbnail) and store on disk/S3.
    """
    _, err = _require_admin(request)
    if err:
        return err
    if request.method == "GET":
        search = request.GET.get("search", "").strip()
        qs = CmsMedia.objects.all().order_by("-created_at")
        if search:
            qs = qs.filter(
                Q(title__icontains=search)
                | Q(course__title__icontains=search)
                | Q(slug__icontains=search)
            )

        data = []
        for m in qs:
            data.append({
                "media_id": m.media_id,
                "title": m.title,
                "file_name": m.file_name,
                "file_url": m.file_url,
                "file_type": m.file_type,
                "file_size_kb": m.file_size_kb,
                "alt_text": m.alt_text,
                "created_at": m.created_at.isoformat(),
            })
        return JsonResponse({"status": True, "media": data, "count": len(data)})

    elif request.method == "POST":
        if "file" not in request.FILES:
            return JsonResponse({"status": False, "message": "No file uploaded"}, status=400)

        uploaded_file = request.FILES["file"]
        title = request.POST.get("title", uploaded_file.name).strip()
        alt_text = request.POST.get("alt_text", "").strip()

        ext = os.path.splitext(uploaded_file.name)[1] or ".png"
        unique_name = f"{uuid.uuid4().hex[:12]}{ext}"
        file_size_kb = int(uploaded_file.size / 1024)

        # Upload to Cloudflare R2 (with local media backup inside upload_st_image)
        from apis.cdn_utils import upload_st_image
        _, file_url = upload_st_image(
            uploaded_file,
            filename=unique_name,
            content_type=uploaded_file.content_type or "image/png",
        )

        media_item = CmsMedia.objects.create(
            media_id=str(uuid.uuid4())[:12],
            title=title,
            file_name=unique_name,
            file_url=file_url,
            file_type=uploaded_file.content_type or "image/png",
            file_size_kb=file_size_kb,
            alt_text=alt_text,
        )

        return JsonResponse({
            "status": True,
            "message": "Media uploaded successfully",
            "media": {
                "media_id": media_item.media_id,
                "title": media_item.title,
                "file_url": media_item.file_url,
                "alt_text": media_item.alt_text,
            }
        })

    return JsonResponse({"status": False, "message": "Method not allowed"}, status=405)


@api_view(["DELETE"])
@permission_classes([AllowAny])
def cms_media_delete_api(request, media_id):
    """
    DELETE: Delete media item.
    """
    _, err = _require_admin(request)
    if err:
        return err
    if request.method != "DELETE":
        return JsonResponse({"status": False, "message": "DELETE required"}, status=405)

    media = CmsMedia.objects.filter(media_id=media_id).first()
    if not media:
        return JsonResponse({"status": False, "message": "Media not found"}, status=404)

    # Remove physical file if on disk
    try:
        file_path = Path(settings.MEDIA_ROOT) / "cms" / media.file_name
        if file_path.exists():
            file_path.unlink()
    except Exception:
        pass

    media.delete()
    return JsonResponse({"status": True, "message": "Media deleted"})


@api_view(["GET"])
@permission_classes([AllowAny])
def cms_page_usage_api(request, page_id):
    """GET: Where This Page Is Used across courses & modules."""
    _, err = _require_admin(request)
    if err:
        return err
    page = CmsPage.objects.select_related("course").filter(page_id=page_id).first()
    if not page:
        return JsonResponse({"status": False, "message": "Page not found"}, status=404)

    mappings = CmsLearningPathItem.objects.select_related("course", "module").filter(cms_page=page).order_by("course__title", "sequence_number")
    usage = [
        {
            "item_id": m.item_id,
            "course_id": m.course.course_id,
            "course_title": m.course.title,
            "course_slug": m.course.slug,
            "module_id": m.module.module_id if m.module else "",
            "module_title": m.module.title if m.module else "General",
            "display_title_override": m.display_title_override,
            "sequence_number": m.sequence_number,
            "is_required": m.is_required,
            "estimated_minutes": m.estimated_minutes,
        }
        for m in mappings
    ]
    return JsonResponse({
        "status": True,
        "page": {"page_id": page.page_id, "title": page.title, "primary_course_id": page.course.course_id, "primary_course_title": page.course.title},
        "usage": usage,
    })


@api_view(["POST"])
@permission_classes([AllowAny])
def cms_page_attach_api(request, page_id):
    """POST: Attach an existing reusable CmsPage to any Course + Module without duplicating content."""
    _, err = _require_admin(request)
    if err:
        return err

    page = CmsPage.objects.filter(page_id=page_id).first()
    if not page:
        return JsonResponse({"status": False, "message": "Page not found"}, status=404)

    body = _json_body(request)
    course_id = (body.get("course_id") or "").strip()
    module_id = (body.get("module_id") or "").strip()
    course = CmsCourse.objects.filter(course_id=course_id).first()
    if not course:
        return JsonResponse({"status": False, "message": "Target course not found"}, status=404)

    module = CmsCourseModule.objects.filter(module_id=module_id, course=course).first() if module_id else None
    with transaction.atomic():
        if CmsLearningPathItem.objects.filter(course=course, module=module, cms_page=page).exists():
            return JsonResponse({"status": False, "message": "This page is already attached to that course module."}, status=409)
        next_seq = int(body.get("sequence_number") or (CmsLearningPathItem.objects.filter(course=course, module=module).count() + 1))
        item = CmsLearningPathItem.objects.create(
            course=course,
            module=module,
            cms_page=page,
            display_title_override=(body.get("display_title_override") or "").strip(),
            custom_description=(body.get("custom_description") or "").strip(),
            sequence_number=next_seq,
            is_required=bool(body.get("is_required", True)),
            estimated_minutes=int(body.get("estimated_minutes") or page.estimated_minutes or 15),
        )
        prereq_ids = body.get("prerequisite_item_ids") or []
        if isinstance(prereq_ids, list) and prereq_ids:
            prereqs = CmsLearningPathItem.objects.filter(course=course, item_id__in=prereq_ids)
            item.prerequisites.set(prereqs)
    return JsonResponse({
        "status": True,
        "item": {
            "item_id": item.item_id,
            "course_id": course.course_id,
            "course_title": course.title,
            "module_id": module.module_id if module else "",
            "module_title": module.title if module else "General",
            "sequence_number": item.sequence_number,
        },
    })


@api_view(["DELETE"])
@permission_classes([AllowAny])
def cms_learning_item_delete_api(request, item_id):
    """DELETE: Detach a CmsPage from a course module without deleting the underlying CmsPage."""
    _, err = _require_admin(request)
    if err:
        return err
    deleted, _ = CmsLearningPathItem.objects.filter(item_id=item_id).delete()
    if not deleted:
        return JsonResponse({"status": False, "message": "Mapping not found"}, status=404)
    return JsonResponse({"status": True, "detached": True})


@api_view(["GET"])
@permission_classes([AllowAny])
def cms_page_versions_api(request, page_id):
    """GET: List CmsPageVersion snapshots for rollback."""
    _, err = _require_admin(request)
    if err:
        return err
    page = CmsPage.objects.filter(page_id=page_id).first()
    if not page:
        return JsonResponse({"status": False, "message": "Page not found"}, status=404)
    versions = [
        {
            "version_id": v.version_id,
            "version_number": v.version_number,
            "title": v.title,
            "change_note": v.change_note,
            "created_by": v.created_by,
            "created_at": v.created_at.isoformat(),
        }
        for v in page.versions.all()[:30]
    ]
    return JsonResponse({"status": True, "versions": versions})


@api_view(["POST"])
@permission_classes([AllowAny])
def cms_page_rollback_api(request, page_id):
    """POST: Restore a CmsPage to a previous CmsPageVersion."""
    admin_user, err = _require_admin(request)
    if err:
        return err
    page = CmsPage.objects.filter(page_id=page_id).first()
    if not page:
        return JsonResponse({"status": False, "message": "Page not found"}, status=404)
    body = _json_body(request)
    ver = CmsPageVersion.objects.filter(page=page, version_id=body.get("version_id", "")).first()
    if not ver:
        return JsonResponse({"status": False, "message": "Version not found"}, status=404)
    page.title = ver.title
    page.draft_html = ver.draft_html
    page.draft_css = ver.draft_css
    page.draft_js = ver.draft_js
    page.seo_title = ver.seo_title
    page.seo_description = ver.seo_description
    page.save()
    _record_cms_page_version(page, change_note=f"Rolled back to v{ver.version_number}")
    return JsonResponse({"status": True, "message": f"Restored version v{ver.version_number}."})


@api_view(["POST"])
@permission_classes([AllowAny])
def cms_page_duplicate_api(request, page_id):
    """POST: Explicitly duplicate a CmsPage into a new independent draft page."""
    admin_user, err = _require_admin(request)
    if err:
        return err
    src = CmsPage.objects.select_related("course").filter(page_id=page_id).first()
    if not src:
        return JsonResponse({"status": False, "message": "Source page not found"}, status=404)
    new_title = f"{src.title} (Copy)"
    base_slug = slugify(f"{src.slug}-copy") or "page-copy"
    new_slug = base_slug
    idx = 1
    while CmsPage.objects.filter(course=src.course, slug=new_slug).exists():
        new_slug = f"{base_slug}-{idx}"
        idx += 1
    new_url = f"/courses/{src.course.slug}/{new_slug}/"
    copy_page = CmsPage.objects.create(
        course=src.course,
        parent=src.parent,
        title=new_title,
        slug=new_slug,
        url_path=new_url,
        file_path="",
        css_path="",
        page_order=src.page_order + 1,
        page_type=src.page_type,
        status="draft",
        seo_title=src.seo_title,
        seo_description=src.seo_description,
        draft_html=src.draft_html,
        draft_css=src.draft_css,
        draft_js=src.draft_js,
        estimated_minutes=src.estimated_minutes,
        learning_outcomes=src.learning_outcomes,
        category=src.category,
    )
    copy_page.tags.set(src.tags.all())
    _record_cms_page_version(
        copy_page,
        change_note=f"Duplicated from {src.title}",
        created_by=getattr(admin_user, "email", "") or getattr(admin_user, "username", "admin"),
    )
    return JsonResponse({"status": True, "page": {"page_id": copy_page.page_id, "title": copy_page.title, "slug": copy_page.slug}})


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def cms_course_modules_api(request, course_id):
    """GET/POST: Manage CmsCourseModule sections for a course."""
    course = CmsCourse.objects.filter(Q(course_id=course_id) | Q(slug=course_id)).first()
    if not course:
        return JsonResponse({"status": False, "message": "Course not found"}, status=404)
    if request.method == "GET":
        mods = [
            {
                "module_id": m.module_id,
                "title": m.title,
                "description": m.description,
                "sequence_number": m.sequence_number,
                "items_count": m.items_count,
            }
            for m in CmsCourseModule.objects.filter(course=course).annotate(items_count=Count("items")).order_by("sequence_number", "id")
        ]
        return JsonResponse({"status": True, "modules": mods})
    if request.method == "POST":
        _, err = _require_admin(request)
        if err:
            return err
        body = _json_body(request)
        title = (body.get("title") or "").strip()
        if not title:
            return JsonResponse({"status": False, "message": "Module title is required"}, status=400)
        seq = int(body.get("sequence_number") or (CmsCourseModule.objects.filter(course=course).count() + 1))
        mod = CmsCourseModule.objects.create(
            course=course,
            title=title,
            description=(body.get("description") or "").strip(),
            sequence_number=seq,
        )
        return JsonResponse({"status": True, "module": {"module_id": mod.module_id, "title": mod.title, "sequence_number": mod.sequence_number}})
    return JsonResponse({"status": False, "message": "Method not allowed"}, status=405)


@api_view(["DELETE"])
@permission_classes([AllowAny])
def cms_module_detail_api(request, module_id):
    _, err = _require_admin(request)
    if err:
        return err
    if request.method == "DELETE":
        deleted, _ = CmsCourseModule.objects.filter(module_id=module_id).delete()
        return JsonResponse({"status": bool(deleted), "deleted": bool(deleted)})
    return JsonResponse({"status": False, "message": "Method not allowed"}, status=405)


@api_view(["POST"])
@permission_classes([AllowAny])
def cms_student_progress_toggle_api(request):
    """POST: Track independent completion of a CmsPage within a specific Course enrollment."""
    from .views import _get_authenticated_user

    user = request.user if getattr(request.user, "is_authenticated", False) else _get_authenticated_user(request)
    if not user:
        return JsonResponse({"status": False, "message": "Sign in required"}, status=401)
    body = request.data if isinstance(getattr(request, "data", None), dict) else _json_body(request)
    course = CmsCourse.objects.filter(Q(course_id=body.get("course_id", "")) | Q(slug=body.get("course_slug", ""))).first()
    page = CmsPage.objects.filter(page_id=body.get("page_id", "")).first()
    if not course or not page:
        return JsonResponse({"status": False, "message": "Course or page not found"}, status=404)
    prog, created = StudentCmsPageProgress.objects.get_or_create(user=user, course=course, cms_page=page)
    if not created:
        prog.is_completed = not prog.is_completed
        prog.save(update_fields=["is_completed", "updated_at"])
    return JsonResponse({"status": True, "is_completed": prog.is_completed})


@api_view(["POST"])
@permission_classes([AllowAny])
def cms_course_attach_pages_api(request, course_id):
    """
    POST: ADD EXISTING CMS PAGES to a course/folder.
    Creates ONLY CmsLearningPathItem relationships; NEVER creates or duplicates CmsPage records.
    """
    _, err = _require_admin(request)
    if err:
        return err
    course = CmsCourse.objects.filter(Q(course_id=course_id) | Q(slug=course_id)).first()
    if not course:
        return JsonResponse({"status": False, "message": "Course not found"}, status=404)
    body = _json_body(request)
    page_ids = body.get("page_ids") or []
    if not isinstance(page_ids, list) or not page_ids:
        return JsonResponse({"status": False, "message": "page_ids list is required"}, status=400)

    module_id = (body.get("module_id") or "").strip()
    module = CmsCourseModule.objects.filter(module_id=module_id, course=course).first() if module_id else None

    added = []
    skipped = 0
    with transaction.atomic():
        seq_base = CmsLearningPathItem.objects.filter(course=course, module=module).count()
        for pid in page_ids:
            page = CmsPage.objects.filter(page_id=str(pid).strip()).first()
            if not page:
                continue
            if CmsLearningPathItem.objects.filter(course=course, module=module, cms_page=page).exists():
                skipped += 1
                continue
            seq_base += 1
            item = CmsLearningPathItem.objects.create(
                course=course,
                module=module,
                cms_page=page,
                sequence_number=seq_base,
                is_required=True,
                estimated_minutes=page.estimated_minutes or 15,
            )
            added.append({"item_id": item.item_id, "page_id": page.page_id, "title": page.title})

    return JsonResponse({"status": True, "added_count": len(added), "skipped_count": skipped, "items": added})


@api_view(["POST"])
@permission_classes([AllowAny])
def cms_course_attach_projects_api(request, course_id):
    """
    POST: ADD EXISTING MARKETPLACE PROJECTS to a course/folder.
    Creates ONLY CmsCourseProjectItem relationships; NEVER creates or duplicates MarketplaceProject records.
    """
    _, err = _require_admin(request)
    if err:
        return err
    course = CmsCourse.objects.filter(Q(course_id=course_id) | Q(slug=course_id)).first()
    if not course:
        return JsonResponse({"status": False, "message": "Course not found"}, status=404)
    body = _json_body(request)
    project_ids = body.get("project_ids") or []
    if not isinstance(project_ids, list) or not project_ids:
        return JsonResponse({"status": False, "message": "project_ids list is required"}, status=400)

    module_id = (body.get("module_id") or "").strip()
    module = CmsCourseModule.objects.filter(module_id=module_id, course=course).first() if module_id else None

    from .ecosystem_models import MarketplaceProject
    added = []
    skipped = 0
    with transaction.atomic():
        seq_base = CmsCourseProjectItem.objects.filter(course=course, module=module).count()
        for prid in project_ids:
            proj = MarketplaceProject.objects.filter(project_id=str(prid).strip()).first()
            if not proj:
                continue
            if CmsCourseProjectItem.objects.filter(course=course, module=module, project=proj).exists():
                skipped += 1
                continue
            seq_base += 1
            item = CmsCourseProjectItem.objects.create(
                course=course,
                module=module,
                project=proj,
                sequence_number=seq_base,
            )
            added.append({"item_id": item.item_id, "project_id": proj.project_id, "title": proj.title})

    return JsonResponse({"status": True, "added_count": len(added), "skipped_count": skipped, "items": added})


@api_view(["POST"])
@permission_classes([AllowAny])
def cms_learning_item_move_api(request, item_id):
    """POST: Move an existing CmsLearningPathItem into another folder (module) or General (module=None)."""
    _, err = _require_admin(request)
    if err:
        return err
    item = CmsLearningPathItem.objects.select_related("course", "cms_page").filter(item_id=item_id).first()
    if not item:
        return JsonResponse({"status": False, "message": "Learning item not found"}, status=404)
    body = _json_body(request)
    target_mod_id = (body.get("module_id") or "").strip()
    target_mod = CmsCourseModule.objects.filter(module_id=target_mod_id, course=item.course).first() if target_mod_id else None
    if CmsLearningPathItem.objects.filter(course=item.course, module=target_mod, cms_page=item.cms_page).exclude(pk=item.pk).exists():
        return JsonResponse({"status": False, "message": "Page is already in that folder."}, status=409)
    item.module = target_mod
    item.save(update_fields=["module"])
    return JsonResponse({"status": True, "item_id": item.item_id, "module_id": target_mod.module_id if target_mod else ""})


@api_view(["POST"])
@permission_classes([AllowAny])
def cms_project_item_move_api(request, item_id):
    """POST: Move an existing CmsCourseProjectItem into another folder (module) or General (module=None)."""
    _, err = _require_admin(request)
    if err:
        return err
    item = CmsCourseProjectItem.objects.select_related("course", "project").filter(item_id=item_id).first()
    if not item:
        return JsonResponse({"status": False, "message": "Project item not found"}, status=404)
    body = _json_body(request)
    target_mod_id = (body.get("module_id") or "").strip()
    target_mod = CmsCourseModule.objects.filter(module_id=target_mod_id, course=item.course).first() if target_mod_id else None
    if CmsCourseProjectItem.objects.filter(course=item.course, module=target_mod, project=item.project).exclude(pk=item.pk).exists():
        return JsonResponse({"status": False, "message": "Project is already in that folder."}, status=409)
    item.module = target_mod
    item.save(update_fields=["module"])
    return JsonResponse({"status": True, "item_id": item.item_id, "module_id": target_mod.module_id if target_mod else ""})


@api_view(["DELETE"])
@permission_classes([AllowAny])
def cms_project_item_delete_api(request, item_id):
    """DELETE: Remove a MarketplaceProject relationship from a course/folder without deleting the original project."""
    _, err = _require_admin(request)
    if err:
        return err
    deleted, _ = CmsCourseProjectItem.objects.filter(item_id=item_id).delete()
    if not deleted:
        return JsonResponse({"status": False, "message": "Project mapping not found"}, status=404)
    return JsonResponse({"status": True, "removed": True})
