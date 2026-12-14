import json
from django.shortcuts import render, redirect
from django.http import HttpResponse, JsonResponse
from sfs import utils as insertions
from sfs import utils as random
from sfs.models import AllUsers, DeviceFCM
from sfs.utils import unique_id
from django.core.mail import send_mail
from django.db.models import Q
from django.contrib.auth.hashers import check_password
from django.contrib.auth import login as auth_login
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import ensure_csrf_cookie
from skiltrix.authentication import issue_access_token


version = "1.0"

sfs_app_version = "2.1"

def index(request):
    host = request.get_host().lower()
    if "127.0.0.1" in host or "localhost" in host:
        return redirect("http://localhost:8443/")
    return HttpResponse("You don't have access to this page. Please contact support for more information.")

def _extract_telemetry_params(request):
    """Collect telemetry fields from JSON body, POST form data, or GET query params."""
    params = {}
    if request.method == "POST":
        try:
            body_data = json.loads(request.body.decode('utf-8'))
            if isinstance(body_data, dict):
                params.update(body_data)
        except Exception:
            for k, v in request.POST.items():
                params[k] = v
    for k, v in request.GET.items():
        if k not in params:
            params[k] = v
    return params


def _resolve_telemetry_user_id(request, params):
    """Resolve user_id from explicit payload or authenticated request user."""
    user_id = params.get("user_id")
    if not user_id and getattr(request, 'user', None) and hasattr(request.user, 'user_id'):
        user_id = request.user.user_id
    return str(user_id).strip() if user_id else None


@csrf_exempt
def insert_sfs_app(request):
    params = _extract_telemetry_params(request)
    activity_id = params.get("activity_id") or params.get("action") or "page_view"
    user_id = _resolve_telemetry_user_id(request, params)
    utm_source = params.get("utm_source") or None
    utm_medium = params.get("utm_medium") or None
    utm_campaign = params.get("utm_campaign") or None
    platform = params.get("platform") or "web"
    platform_name = params.get("platform_name") or "sfs_blueprints"
    req_version = params.get("version") or sfs_app_version

    try:
        insertions.insert_activity(
            random.get_client_ip(request),
            str(req_version)[:15],
            str(activity_id)[:50],
            str(platform)[:10],
            str(platform_name)[:50],
            user_id=user_id,
            utm_source=str(utm_source)[:100] if utm_source else None,
            utm_medium=str(utm_medium)[:100] if utm_medium else None,
            utm_campaign=str(utm_campaign)[:100] if utm_campaign else None,
        )
        return JsonResponse({"status": True, "message": "success"}, safe=False)
    except Exception as e:
        print("Activity insertion error:", e)
        return JsonResponse({"status": False, "message": str(e)}, status=200, safe=False)


@csrf_exempt
def error_sfs_app(request):
    params = _extract_telemetry_params(request)
    activity = params.get("activity") or params.get("activity_id") or params.get("path") or params.get("route") or ""
    msg = params.get("error_msg") or params.get("msg") or params.get("message") or ""
    user_id = _resolve_telemetry_user_id(request, params)
    utm_source = params.get("utm_source") or None
    utm_medium = params.get("utm_medium") or None
    utm_campaign = params.get("utm_campaign") or None
    platform = params.get("platform") or "web"
    platform_name = params.get("platform_name") or "sfs_blueprints"
    req_version = params.get("version") or sfs_app_version

    try:
        error_code = int(params.get("error_code") or params.get("status_code") or 500)
    except (TypeError, ValueError):
        error_code = 500

    if activity or msg:
        try:
            insertions.insert_error(
                random.get_client_ip(request),
                str(req_version)[:15],
                str(msg or "Unknown frontend error"),
                str(activity or "unknown"),
                error_code,
                str(platform)[:10],
                str(platform_name)[:50],
                user_id=user_id,
                utm_source=str(utm_source)[:100] if utm_source else None,
                utm_medium=str(utm_medium)[:100] if utm_medium else None,
                utm_campaign=str(utm_campaign)[:100] if utm_campaign else None,
            )
            return JsonResponse({"status": True, "message": "success"}, safe=False)
        except Exception as e:
            print("Error insertion error:", e)
            return JsonResponse({"status": False, "message": str(e)}, status=200, safe=False)

    return JsonResponse({"status": False, "message": "failed"}, safe=False)


def email_i(request):
    email = request.GET.get('email', '')

    user_id = request.GET.get('user_id', '')

    data = {
        "status" : True,
        "message": "success"
    }   


    if email and user_id:
        
        return JsonResponse(data, safe=False)
    else:
        
        data.update({"message": "failed"})
        return JsonResponse(data, safe=False)

def check_signin(request):
    email = request.GET.get('email', '')

    data = {
        "status" : True,
        "message": "success"
    }   


    if email:
        user = AllUsers.objects.filter(email=email).order_by('id').first()

        if user is None:
            return JsonResponse({"status": False, "message": "User not found", "signin": "no"}, safe=False)
    
        return JsonResponse({
            "status": True,
            "message": "Login successful",
            "signin": "success",
            "user_id": user.user_id
        })


    else:
        data.update({"message": "failed"})
        return JsonResponse(data, safe=False)

@csrf_exempt
@ensure_csrf_cookie
@require_http_methods(["GET", "POST"])
def signup(request):
    if request.method == "POST":
        try:
            payload = json.loads(request.body or "{}")
        except json.JSONDecodeError:
            payload = request.POST
    else:
        payload = request.GET
    name = payload.get('name', '')
    lastname = payload.get('lastname', '')
    username = payload.get('username', '')
    password = payload.get('password', '')
    email = payload.get('email', '')
    platform = payload.get('platform', '')
    platform_name = payload.get('platform_name', '')
    type = payload.get('type', '')
    photo = payload.get('photo', '')

    data = {
        "status" : True,
        "message": "success"
    }   

    if name and lastname and platform and platform_name and username and password and email and type:

        user_exists = AllUsers.objects.filter(username=username).first()


        if user_exists:
            print(user_exists.user_id)
            return JsonResponse({"status": False, "message": "Username", "signin": user_exists.user_id}, safe=False)

        user_exists1 = AllUsers.objects.filter(email=email).order_by('id').first()  

        if user_exists1:
            return JsonResponse({
                "status": True,
                "message": "Email already exists",
                "signin": user_exists1.user_id,
                "user_id": user_exists1.user_id
            }, safe=False)

        user_id = random.unique_id()
        user = AllUsers(
            name=name,
            lastname=lastname, 
            email=email,
            user_id=user_id, 
            username=username,
            platform=platform,
            platform_name=platform_name,
            type = type,
            profile = photo if photo else None
        )


        user.set_password(password)
        
        user.save()
        auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")

        data.update({
            "message": "success",
            "signin": "new",
            "user_id": user_id,
            "access_token": issue_access_token(user),
        })

        # insertions.insert_name(random.get_client_ip(request), sfs_app_version, name)
        return JsonResponse(data, safe=False)


    else:
        data.update({"message": "failed", "signin": "no"})
        return JsonResponse(data, safe=False)


def check_username(request):
    username = request.GET.get('username', '')

    data = {
        "status" : True,
        "message": "success"
    }   


    if username:
        user_exists = AllUsers.objects.filter(username=username).exists()
        if user_exists:
            return JsonResponse({"status": True, "message": "Username already exists", "signin": "exists"}, safe=False)
        else:
            return JsonResponse({"status": True, "message": "Username available", "signin": "available"}, safe=False)
    else:
        data.update({"message": "failed"})
        return JsonResponse(data, safe=False)



def attach_user_id(request):
    email = request.GET.get('email', '') or request.POST.get('email', '')
    name = request.GET.get('name', '') or request.POST.get('name', '')
    photo = request.GET.get('photo', '') or request.POST.get('photo', '')

    data = {
        "status": True,
        "message": "success"
    }

    if email:
        exists = AllUsers.objects.filter(email=email).order_by('id').first()

        if exists:
            data.update({
                "message": "success",
                "signin": exists.user_id,
                "user_id": exists.user_id,
            })
            return JsonResponse(data, safe=False)
        else:
            user_id = unique_id()
            base_username = (email.split("@")[0] or "user").lower()
            candidate = base_username
            idx = 1
            while AllUsers.objects.filter(username=candidate).exists():
                candidate = f"{base_username}{idx}"
                idx += 1
            user = AllUsers.objects.create(
                user_id=user_id,
                username=candidate[:50],
                email=email[:50],
                name=(name or candidate)[:50],
                profile=photo[:500] if photo else "profile.webp",
                platform="web",
                platform_name="firebase_sync",
                type="user",
                status="approved",
                ip=random.get_client_ip(request)[:50] if hasattr(random, 'get_client_ip') else "127.0.0.1",
            )
            data.update({
                "message": "success",
                "signin": user.user_id,
                "user_id": user.user_id,
            })
            return JsonResponse(data, safe=False)

    else:
        data.update({"message": "no"})
        return JsonResponse(data, safe=False)

    

@csrf_exempt
@ensure_csrf_cookie
@require_http_methods(["GET", "POST"])
def signin(request):
    if request.method == "POST":
        try:
            payload = json.loads(request.body or "{}")
        except json.JSONDecodeError:
            payload = request.POST
    else:
        payload = request.GET
    username = payload.get('username', '')
    password = payload.get('password', '')

    data = {
        "status" : True,
        "message": "success"
    }   

    if username and password:
        user = AllUsers.objects.filter(Q(username=username) | Q(email=username)).first()

        if user is None:
            return JsonResponse({"status": False, "message": "User not found", "signin": "no"}, safe=False)
    
        if check_password(password, user.password):
            auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")

            return JsonResponse({
                "status": True,
                "message": "Login successful",
                "signin": "success",
                "user_id": user.user_id,
                "access_token": issue_access_token(user),
            })

        return JsonResponse({
            "status": False,
            "message": "Invalid password",
            "signin": "no"
        })

    else:
        data.update({"message": "failed"})
        return JsonResponse(data, safe=False)



def forgot_password_i(request):
    email = request.GET.get('email', '')
    user_id = request.GET.get('user_id', '')

    data = {
        "status" : True,
        "message": "success"
    }   


    if email and user_id:
        return JsonResponse(data, safe=False)

    else:
        data.update({"message": "failed"})
        return JsonResponse(data, safe=False)


def check_mail(request):
    email = request.GET.get('email', '')
    data = {
        "status" : True,
        "message": "success"
    }   

    if email:
        user_exists = AllUsers.objects.filter(email=email).exists()
        if user_exists:
            return JsonResponse({"status": True, "message": "Email exists", "signin": "exists"}, safe=False)
        
        otp = random.generate_otp()

        from django.core.mail import EmailMultiAlternatives

        # Your generated OTP
        subject = "Your OTP for Ascentracore Solutions"
        from_email = "noreply@ascentracoresolutions.com"
        to = [email]

        html_content = f"""
        <!DOCTYPE html>
        <html>
        <head>
        <meta charset="UTF-8">
        <title>OTP Verification</title>
        </head>

        <body style="margin:0;padding:0;background:#f4f7fb;font-family:Arial,Helvetica,sans-serif;">

        <table width="100%" cellpadding="0" cellspacing="0" style="background:#f4f7fb;padding:30px 0;">
        <tr>
        <td align="center">

        <table width="600" cellpadding="0" cellspacing="0" style="background:#ffffff;border-radius:15px;overflow:hidden;box-shadow:0 8px 25px rgba(0,0,0,.1);">

        <tr>
        <td align="center" style="background:#1565C0;padding:30px;">
            <h1 style="color:white;margin:0;font-size:30px;">
                Ascentracore Solutions
            </h1>

            <p style="color:#dfefff;margin-top:8px;font-size:16px;">
                Secure Email Verification
            </p>
        </td>
        </tr>

        <tr>
        <td style="padding:40px;">

        <h2 style="margin-top:0;color:#333;">
        Hello,
        </h2>

        <p style="font-size:16px;color:#555;line-height:28px;">
        Thank you for using <strong>Ascentracore Solutions</strong>.
        Use the One-Time Password (OTP) below to verify your email address.
        </p>

        <div style="margin:35px 0;text-align:center;">

        <div style="
        display:inline-block;
        background:#1565C0;
        color:white;
        font-size:36px;
        font-weight:bold;
        letter-spacing:8px;
        padding:18px 45px;
        border-radius:12px;
        ">
        {otp}
        </div>

        </div>

        <p style="font-size:15px;color:#666;line-height:26px;">
        This OTP is valid for
        <b>5 minutes</b>.
        Please do not share this code with anyone.
        </p>

        <div style="margin-top:35px;padding:18px;background:#FFF8E1;border-left:5px solid #FFC107;border-radius:8px;">

        <strong>Security Tip</strong><br>
        If you didn't request this verification code, you can safely ignore this email.

        </div>

        </td>
        </tr>

        <tr>
        <td align="center" style="padding:25px;background:#f7f7f7;">

        <p style="margin:0;color:#666;font-size:14px;">
        © 2026 Ascentracore Solutions. All Rights Reserved.
        </p>

        <p style="margin-top:8px;font-size:13px;">
        <a href="https://www.ascentracoresolutions.com" style="color:#1565C0;text-decoration:none;">
        www.ascentracoresolutions.com
        </a>
        </p>

        </td>
        </tr>

        </table>

        </td>
        </tr>
        </table>

        </body>
        </html>
        """
        text_content = f"Your OTP is {otp}"

        msg = EmailMultiAlternatives(
            subject,
            text_content,
            from_email,
            to
        )

        msg.attach_alternative(html_content, "text/html")
        msg.send()


        data.update({"otp": otp, "signin": "otp_sent"})
        return JsonResponse(data, safe=False)

    else:
        data.update({"message": "failed"})
        return JsonResponse(data, safe=False)


def otp_i(request):
    data = {
        "status" : True,
        "message": "success"
    }   

    email = request.GET.get('email', '')
    if email:
        otp = random.generate_otp()

        from django.core.mail import EmailMultiAlternatives

        # Your generated OTP
        subject = "Your OTP for Ascentracore Solutions"
        from_email = "noreply@ascentracoresolutions.com"
        to = [email]

        html_content = f"""
        <!DOCTYPE html>
        <html>
        <head>
        <meta charset="UTF-8">
        <title>OTP Verification</title>
        </head>

        <body style="margin:0;padding:0;background:#f4f7fb;font-family:Arial,Helvetica,sans-serif;">

        <table width="100%" cellpadding="0" cellspacing="0" style="background:#f4f7fb;padding:30px 0;">
        <tr>
        <td align="center">

        <table width="600" cellpadding="0" cellspacing="0" style="background:#ffffff;border-radius:15px;overflow:hidden;box-shadow:0 8px 25px rgba(0,0,0,.1);">

        <tr>
        <td align="center" style="background:#1565C0;padding:30px;">
            <h1 style="color:white;margin:0;font-size:30px;">
                Ascentracore Solutions
            </h1>

            <p style="color:#dfefff;margin-top:8px;font-size:16px;">
                Secure Email Verification
            </p>
        </td>
        </tr>

        <tr>
        <td style="padding:40px;">

        <h2 style="margin-top:0;color:#333;">
        Hello,
        </h2>

        <p style="font-size:16px;color:#555;line-height:28px;">
        Thank you for using <strong>Ascentracore Solutions</strong>.
        Use the One-Time Password (OTP) below to verify your email address.
        </p>

        <div style="margin:35px 0;text-align:center;">

        <div style="
        display:inline-block;
        background:#1565C0;
        color:white;
        font-size:36px;
        font-weight:bold;
        letter-spacing:8px;
        padding:18px 45px;
        border-radius:12px;
        ">
        {otp}
        </div>

        </div>

        <p style="font-size:15px;color:#666;line-height:26px;">
        This OTP is valid for
        <b>5 minutes</b>.
        Please do not share this code with anyone.
        </p>

        <div style="margin-top:35px;padding:18px;background:#FFF8E1;border-left:5px solid #FFC107;border-radius:8px;">

        <strong>Security Tip</strong><br>
        If you didn't request this verification code, you can safely ignore this email.

        </div>

        </td>
        </tr>

        <tr>
        <td align="center" style="padding:25px;background:#f7f7f7;">

        <p style="margin:0;color:#666;font-size:14px;">
        © 2026 Ascentracore Solutions. All Rights Reserved.
        </p>

        <p style="margin-top:8px;font-size:13px;">
        <a href="https://www.ascentracoresolutions.com" style="color:#1565C0;text-decoration:none;">
        www.ascentracoresolutions.com
        </a>
        </p>

        </td>
        </tr>

        </table>

        </td>
        </tr>
        </table>

        </body>
        </html>
        """
        text_content = f"Your OTP is {otp}"

        msg = EmailMultiAlternatives(
            subject,
            text_content,
            from_email,
            to
        )

        msg.attach_alternative(html_content, "text/html")
        msg.send()


        data.update({"otp": otp, "signin": "otp_sent"})
        return JsonResponse(data, safe=False)

    else:
        data.update({"message": "failed"})
        return JsonResponse(data, safe=False)



def device_fcm(request):
    fcm = request.GET.get('fcm', '')
    user_id = request.GET.get('user_id', '')

    platform = request.GET.get('platform', '')
    platform_name = request.GET.get('platform_name', '')

    data = {
        "status": True,
        "message": "success",
    }

    if fcm:
        check = DeviceFCM.objects.filter(device=fcm).first()
        if check:
            data.update({"message": "exists"})
            return JsonResponse(data, safe=False)
        
    if fcm and platform and platform_name:

        DeviceFCM.objects.create(
                user_id= user_id if user_id else None,
                platform=platform,
                platform_name=platform_name,
                device_id=unique_id(),
                device = fcm
            )

        return JsonResponse(data, safe=False)
    else:
        data.update({"message": "no"})
        return JsonResponse(data, safe=False)






def er_400(request, exception):
    try:
        error_msg = f"400 at {request.path}"

        if request.user.is_authenticated:
            
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 400, "website", "sfs", request.user.user_id)
        else:
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 400, "website", "sfs" )     


    except Exception as e:
        # Log to console or ignore — don’t break the 404 page
        print("Failed to log 404:", e)

    return render(request, "400.html", status=400)



def er_401(request, exception):
    try:
        error_msg = f"401 at {request.path}"

        if request.user.is_authenticated:
            
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 401, "website", "sfs", request.user.user_id)
        else:
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 401, "website", "sfs" )     
        
    except Exception as e:
        # Log to console or ignore — don’t break the 404 page
        print("Failed to log 404:", e)

    return render(request, "401.html", status=401)


def er_403(request, exception):
    try:
        error_msg = f"403 at {request.path}"

        if request.user.is_authenticated:
            
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 403, "website", "sfs", request.user.user_id)
        else:
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 403, "website", "sfs" )     

    except Exception as e:
        # Log to console or ignore — don’t break the 404 page
        print("Failed to log 404:", e)

    return render(request, "403.html", status=403)


def er_404(request, exception):

    try:
        error_msg = f"404 at {request.path}"

        if request.user.is_authenticated:
            
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 404, "website", "sfs", request.user.user_id)
        else:
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 404, "website", "sfs" )     

    except Exception as e:
        # Log to console or ignore — don’t break the 404 page
        print("Failed to log 404:", e)

    return render(request, "404.html", {"path": request.path}, status=404)



def er_408(request, exception):
    try:
        error_msg = f"408 at {request.path}"

        if request.user.is_authenticated:
            
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 408, "website", "sfs", request.user.user_id)
        else:
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 408, "website", "sfs" )     

    except Exception as e:
        # Log to console or ignore — don’t break the 404 page
        print("Failed to log 404:", e)

    return render(request, "408.html", status=408)


def er_500(request):
    try:
        error_msg = f"500 at {request.path}"

        if request.user.is_authenticated:
                
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 500, "website", "sfs", request.user.user_id)
        else:
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 500, "website", "sfs" )     
    
    except Exception as e:
        # Log to console or ignore — don’t break the 404 page
        print("Failed to log 404:", e)

    return render(request, "500.html", {"path": request.path}, status=500)


def er_502(request, exception):
    try:
        error_msg = f"502 at {request.path}"

        if request.user.is_authenticated:
            
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 502, "website", "sfs", request.user.user_id)
        else:
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 502, "website", "sfs" )     


    except Exception as e:
        # Log to console or ignore — don’t break the 404 page
        print("Failed to log 404:", e)

    return render(request, "502.html", status=502)


def er_503(request, exception):
    try:
        error_msg = f"503 at {request.path}"


        if request.user.is_authenticated:
            
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 503, "website", "sfs", request.user.user_id)
        else:
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 503, "website", "sfs" )     

    except Exception as e:
        # Log to console or ignore — don’t break the 404 page
        print("Failed to log 404:", e)

    return render(request, "503.html", status=503)


def er_504(request, exception):
    try:
        error_msg = f"504 at {request.path}"

        if request.user.is_authenticated:
            
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 504, "website", "sfs", request.user.user_id)
        else:
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 504, "website", "sfs" )     

    except Exception as e:
        # Log to console or ignore — don’t break the 404 page
        print("Failed to log 404:", e)

    return render(request, "504.html", status=504)


def er_505(request, exception):
    try:
        error_msg = f"505 at {request.path}"

        if request.user.is_authenticated:
            
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 505, "website", "sfs", request.user.user_id)
        else:
            insertions.insert_error(random.get_client_ip(request), version, error_msg, request.build_absolute_uri(), 505, "website", "sfs" )     

    except Exception as e:
        # Log to console or ignore — don’t break the 404 page
        print("Failed to log 404:", e)

    return render(request, "505.html", status=505)







