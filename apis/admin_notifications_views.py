import json
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Q
from django.utils import timezone
from accounts.models import AdminTaskNotification
from sfs.models import AllUsers
from sfs.utils import unique_id


def _serialize_task(task: AdminTaskNotification):
    return {
        "task_id": task.task_id,
        "title": task.title,
        "description": task.description,
        "target_route": task.target_route or "/",
        "priority": task.priority or "normal",
        "status": task.status or "pending",
        "is_read": bool(task.is_read),
        "assigned_by_id": task.assigned_by.user_id if task.assigned_by else None,
        "assigned_by_name": (task.assigned_by.name or task.assigned_by.username) if task.assigned_by else "Super Admin",
        "assigned_to_id": task.assigned_to.user_id if task.assigned_to else None,
        "assigned_to_name": (task.assigned_to.name or task.assigned_to.username) if task.assigned_to else "All Admins",
        "created_at": timezone.localtime(task.created_at).strftime("%Y-%m-%d %H:%M:%S") if task.created_at else "",
        "updated_at": timezone.localtime(task.updated_at).strftime("%Y-%m-%d %H:%M:%S") if task.updated_at else "",
    }


def _resolve_user_id(request, explicit_id=None):
    if explicit_id and str(explicit_id).strip():
        return str(explicit_id).strip()
    header_uid = request.META.get("HTTP_X_USER_ID", "").strip()
    if header_uid:
        return header_uid
    if getattr(request, "user", None) and hasattr(request.user, "user_id"):
        return request.user.user_id
    return None


@csrf_exempt
def admin_notifications(request, task_id=None):
    """List, create (assign work), update status/read, or delete admin task notifications."""
    if request.method == "GET":
        try:
            user_id = _resolve_user_id(request, request.GET.get("user_id"))
            qs = AdminTaskNotification.objects.select_related("assigned_by", "assigned_to").all().order_by("-created_at")

            if user_id:
                inbox_qs = qs.filter(Q(assigned_to__user_id=user_id) | Q(assigned_to__isnull=True))
                sent_qs = qs.filter(assigned_by__user_id=user_id)
            else:
                inbox_qs = qs
                sent_qs = AdminTaskNotification.objects.none()

            inbox = [_serialize_task(t) for t in inbox_qs[:100]]
            sent = [_serialize_task(t) for t in sent_qs[:100]]
            unread_count = sum(1 for item in inbox if not item["is_read"])

            return JsonResponse({
                "status": True,
                "unread_count": unread_count,
                "notifications": inbox,
                "assigned_tasks": sent,
            })
        except Exception as e:
            return JsonResponse({"status": False, "error": str(e)}, status=500)

    if request.method == "POST":
        try:
            body = json.loads(request.body.decode("utf-8")) if request.body else {}
            title = (body.get("title") or "").strip()
            description = (body.get("description") or "").strip()
            target_route = (body.get("target_route") or "/").strip() or "/"
            priority = (body.get("priority") or "normal").strip().lower()
            if priority not in ("low", "normal", "high", "urgent"):
                priority = "normal"

            if not title:
                return JsonResponse({"status": False, "error": "Task title is required"}, status=400)

            assigned_by_id = _resolve_user_id(request, body.get("assigned_by_id"))
            assigned_to_id = (body.get("assigned_to_id") or "").strip()

            assigned_by = AllUsers.objects.filter(user_id=assigned_by_id).first() if assigned_by_id else None
            assigned_to = None
            if assigned_to_id and assigned_to_id.lower() != "all":
                assigned_to = AllUsers.objects.filter(user_id=assigned_to_id).first()
                if not assigned_to:
                    return JsonResponse({"status": False, "error": "Target admin user not found"}, status=404)

            task = AdminTaskNotification.objects.create(
                task_id=f"tsk_{unique_id(12).lower()}",
                title=title[:255],
                description=description,
                target_route=target_route[:255],
                priority=priority,
                status="pending",
                is_read=False,
                assigned_by=assigned_by,
                assigned_to=assigned_to,
            )
            return JsonResponse({"status": True, "notification": _serialize_task(task)})
        except Exception as e:
            return JsonResponse({"status": False, "error": str(e)}, status=500)

    if request.method in ("PATCH", "PUT"):
        if not task_id:
            return JsonResponse({"status": False, "error": "task_id required"}, status=400)
        try:
            task = AdminTaskNotification.objects.select_related("assigned_by", "assigned_to").filter(task_id=task_id).first()
            if not task:
                return JsonResponse({"status": False, "error": "Notification not found"}, status=404)
            body = json.loads(request.body.decode("utf-8")) if request.body else {}

            if "is_read" in body:
                task.is_read = bool(body["is_read"])
            if "status" in body and body["status"] in ("pending", "in_progress", "completed"):
                task.status = body["status"]
                if task.status in ("in_progress", "completed"):
                    task.is_read = True
            task.save()
            return JsonResponse({"status": True, "notification": _serialize_task(task)})
        except Exception as e:
            return JsonResponse({"status": False, "error": str(e)}, status=500)

    if request.method == "DELETE":
        if not task_id:
            return JsonResponse({"status": False, "error": "task_id required"}, status=400)
        try:
            deleted, _ = AdminTaskNotification.objects.filter(task_id=task_id).delete()
            if not deleted:
                return JsonResponse({"status": False, "error": "Notification not found"}, status=404)
            return JsonResponse({"status": True, "message": "Deleted"})
        except Exception as e:
            return JsonResponse({"status": False, "error": str(e)}, status=500)

    return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)


@csrf_exempt
def admin_notifications_mark_all_read(request):
    """Mark all notifications assigned to the current admin as read."""
    if request.method != "POST":
        return JsonResponse({"status": False, "error": "Method not allowed"}, status=405)
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
        user_id = _resolve_user_id(request, body.get("user_id"))
        qs = AdminTaskNotification.objects.filter(is_read=False)
        if user_id:
            qs = qs.filter(Q(assigned_to__user_id=user_id) | Q(assigned_to__isnull=True))
        updated = qs.update(is_read=True)
        return JsonResponse({"status": True, "updated": updated})
    except Exception as e:
        return JsonResponse({"status": False, "error": str(e)}, status=500)
