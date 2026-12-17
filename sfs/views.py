from django.shortcuts import render
from .models import *
from django.http import JsonResponse
from django.utils import timezone
import hashlib, os
from . import utils
from django.db import connection
from .models import *
from .utils import get_client_ip, unique_id
from django.db.models import Case, Count, F, IntegerField, Q, Value, When
from django.views import View
from dotenv import load_dotenv
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import generics, status
from .pagination import StandardResultsSetPagination, BlueprintPagination, PlanetPagination, ModsPagination

from .serializers import *
from apis.cdn_utils import get_sfs_image_url

load_dotenv()

class BPSerializers(generics.ListCreateAPIView):
    """
    DRF List and Create API view for blueprints with pagination.
    Supports ?page=, ?off=, ?page_size=, and optional ?type= or ?status= filtering.
    """
    serializer_class = BpSerializers
    pagination_class = BlueprintPagination

    def get_queryset(self):
        queryset = BP.objects.filter(status="approved").order_by("-id")
        bp_type = self.request.query_params.get("type")
        if bp_type:
            queryset = queryset.filter(type=bp_type)
        return queryset

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    


# Create your views here.

def get_user_object(user_id_input):
    if not user_id_input:
        return None
    user_obj = AllUsers.objects.filter(
        Q(user_id=user_id_input) | Q(email=user_id_input) | Q(username=user_id_input)
    ).order_by('id').first()
    if not user_obj and str(user_id_input).isdigit():
        user_obj = AllUsers.objects.filter(id=int(user_id_input)).first()
    return user_obj


def like(request):
    bp_id = request.GET.get('bp_id', '').strip()
    user_id = request.GET.get('user_id', '').strip()

    if not bp_id:
        return JsonResponse({"status": False, "message": "Missing blueprint id."}, safe=False)

    # Resolve blueprint by exact bp_id or SEO compound slug
    blueprint = BP.objects.filter(bp_id=bp_id).first()
    if not blueprint and '-' in bp_id:
        candidate_id = bp_id.rsplit('-', 1)[-1]
        blueprint = BP.objects.filter(bp_id=candidate_id).first()
        if blueprint:
            bp_id = blueprint.bp_id
    if not blueprint:
        blueprint = BP.objects.filter(name__iexact=bp_id).first()
        if blueprint:
            bp_id = blueprint.bp_id

    if blueprint is None:
        return JsonResponse({"status": False, "message": "Blueprint not found."}, safe=False)

    client_ip = get_client_ip(request)
    utm_source = request.GET.get('utm_source', '') or ''
    user_obj = get_user_object(user_id) if user_id else None
    effective_user_id = user_obj.user_id if user_obj else None
    clean_ip = client_ip.replace('.', '_').replace(':', '_') if client_ip else "guest"
    anon_user_id = f"anon_{clean_ip}"

    # Determine if already liked
    favorite_filter = Q(bp_pla_id=bp_id, type="like")
    if effective_user_id:
        favorite_filter &= (Q(user_id=effective_user_id) | Q(user_id=user_id))
    else:
        favorite_filter &= (Q(user_id=anon_user_id) | Q(ip=client_ip, user_id__startswith="anon_"))

    existing_dlv = BpDlv.objects.filter(favorite_filter).first()

    if existing_dlv:
        # Unlike
        existing_dlv.delete()
        if user_obj:
            Favorites.objects.filter(
                Q(user_id=user_obj.user_id) | Q(user_id=user_id),
                bp_id=bp_id
            ).delete()

        if blueprint.flikes > 0:
            blueprint.flikes -= 1
        if blueprint.likes > 0:
            blueprint.likes -= 1
        blueprint.save()

        return JsonResponse({
            "status": True,
            "message": "Unliked successfully.",
            "liked": False,
            "flikes": blueprint.flikes
        }, safe=False)
    else:
        # Like
        if user_obj:
            Favorites.objects.get_or_create(
                user_id=user_obj.user_id,
                bp_id=bp_id,
                defaults={"status": "approved", "time": timezone.now()}
            )

        tracking_user = effective_user_id or anon_user_id
        BpDlv.objects.create(
            ip=client_ip,
            platform_name="app",
            platform="sfs",
            version="2.100",
            type="like",
            download_type="null",
            bp_pla_id=bp_id,
            user_id=tracking_user,
            dlv_id=unique_id(),
            time=timezone.now(),
            utm_source=utm_source,
        )

        blueprint.flikes += 1
        blueprint.likes += 1
        blueprint.save()

        return JsonResponse({
            "status": True,
            "message": "Liked successfully.",
            "liked": True,
            "flikes": blueprint.flikes
        }, safe=False)


@method_decorator(csrf_exempt, name='dispatch')
class Upload(View):
    

    def post(self, request):
        name = request.POST.get('name', '').strip()
        zipfile = request.FILES.get('zip_file', '')
        sfs_link = request.POST.get('sfs_link', '').strip()
        raw_type = request.POST.get('type', '').strip().lower()
        user_id = request.POST.get('user_id', '').strip()
        description = request.POST.get('description', '').strip()
      
        categories = request.POST.getlist('categories')

        # Support multiple image uploads
        image_files = request.FILES.getlist('images')
        if not image_files:
            image_files = request.FILES.getlist('image')
        if not image_files:
            single_img = request.FILES.get('image') or request.FILES.get('images')
            if single_img:
                image_files = [single_img]

        primary_image = image_files[0] if image_files else None

        # Normalize type: blueprint, planet, mod
        if raw_type in ('bp', 'blueprint'):
            item_type = 'blueprint'
        elif raw_type in ('planet', 'planets', 'world', 'worlds'):
            item_type = 'planet'
        elif raw_type in ('mod', 'mods'):
            item_type = 'mod'
        else:
            item_type = raw_type

        data = {
            "status": True,
            "message": "success"
        }

        if item_type in ("select", ""):
            return JsonResponse({"status": False, "message": "Please select a valid type (blueprint, planet, or mod)."}, safe=False)

        # Fallback to authenticated user if user_id was not explicitly in POST
        if not user_id and request.user.is_authenticated:
            user_id = getattr(request.user, 'user_id', '') or str(request.user.id)
        if not user_id:
            user_id = request.headers.get('X-User-Id', '')
        if not user_id:
            admin_user = AllUsers.objects.filter(status="approved").first() or AllUsers.objects.first()
            if admin_user:
                user_id = admin_user.user_id

        user_obj = get_user_object(user_id)
        effective_user_id = user_obj.user_id if user_obj and hasattr(user_obj, 'user_id') else user_id
        
        if name and primary_image and zipfile and item_type and effective_user_id:
            import boto3
            primary_ext = primary_image.name.split('.')[-1].lower() if '.' in primary_image.name else 'png'
            new_image = f"{unique_id()}.{primary_ext}"
            new_zip = unique_id() + "." + zipfile.name.split('.')[-1]

            s3 = None
            try:
                s3 = boto3.client(
                    service_name="s3",
                    endpoint_url=os.getenv("endpoint_url"),
                    aws_access_key_id=os.getenv("aws_access_key_id"),
                    aws_secret_access_key=os.getenv("aws_secret_access_key"),
                    region_name="auto",
                )
            except Exception as e:
                print("Failed to initialize S3 client:", e)

            bp_id = unique_id()
            effective_sfs_link = sfs_link if sfs_link else "none"

            bp = BP.objects.create(
                name=name,
                image=new_image,
                zipfiles=new_zip,
                sfs_link=effective_sfs_link,
                type=item_type,
                bp_id=bp_id,
                status="approved",
                description=description,
                ip=request.META.get('REMOTE_ADDR') or get_client_ip(request),
                user_id=effective_user_id,
                time=timezone.now(),
            )

            for cat_id in categories:
                cat_obj = None
                if str(cat_id).isdigit():
                    cat_obj = BpCat.objects.filter(id=int(cat_id)).first()
                if not cat_obj:
                    cat_obj = BpCat.objects.filter(category_id=str(cat_id)).first()
                if not cat_obj:
                    cat_obj = BpCat.objects.filter(bp_name__iexact=str(cat_id)).first()

                if cat_obj:
                    BPCategories.objects.create(
                        bp=bp,
                        category=cat_obj,
                        time=timezone.now(),
                        ip=request.META.get('REMOTE_ADDR') or get_client_ip(request),
                        status="approved",
                    )

            # Upload all images (primary + additional screenshots) and record in BPImages table
            gallery_urls = []
            for idx, img_item in enumerate(image_files):
                if idx == 0:
                    img_name = new_image
                    if s3:
                        try:
                            s3.put_object(
                                Bucket="sfs-blueprints",
                                Key="sfs/images/" + img_name,
                                Body=img_item,
                                ContentType=getattr(img_item, 'content_type', 'image/png'),
                            )
                        except Exception as s3_err:
                            print("S3 primary image upload error:", s3_err)
                else:
                    ext = img_item.name.split('.')[-1].lower() if '.' in img_item.name else 'png'
                    img_name = f"{unique_id()}.{ext}"
                    if s3:
                        try:
                            if hasattr(img_item, 'seek'):
                                img_item.seek(0)
                            s3.put_object(
                                Bucket="sfs-blueprints",
                                Key="sfs/images/" + img_name,
                                Body=img_item,
                                ContentType=getattr(img_item, 'content_type', 'image/png'),
                            )
                        except Exception as s3_err:
                            print(f"S3 extra screenshot upload error ({img_name}):", s3_err)

                BPImages.objects.create(
                    bp=bp,
                    image=img_name,
                    status="approved",
                    time=timezone.now(),
                )
                gallery_urls.append(f"https://cdn.ascentracoresolutions.com/sfs/images/{img_name}")

            if s3:
                try:
                    s3.put_object(
                        Bucket="sfs-blueprints",
                        Key="sfs/zipfiles/" + new_zip,
                        Body=zipfile,
                        ContentType=getattr(zipfile, 'content_type', 'application/zip'),
                    )
                except Exception as s3_err:
                    print("S3 zip upload error:", s3_err)

            data.update({
                "image_url": f"https://cdn.ascentracoresolutions.com/sfs/images/{new_image}",
                "images": gallery_urls,
                "zip_url": f"https://cdn.ascentracoresolutions.com/sfs/zipfiles/{new_zip}",
                "bp_id": bp_id,
                "type": item_type,
            })

            return JsonResponse(data, safe=False)        
        
        else:
            missing = []
            if not name: missing.append("name")
            if not primary_image: missing.append("image")
            if not zipfile: missing.append("file")
            if not item_type: missing.append("type")
            if not effective_user_id: missing.append("user_id")
            return JsonResponse({"status": False, "message": f"Missing required fields: {', '.join(missing)}"}, safe=False)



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


def favorites_2_1(request):
    user_id = request.GET.get('user_id', '')
    
    data = {
            "status": True,
            "message": "success"
        }
    if user_id:
        favorites = Favorites.objects.filter(user_id = user_id, status = 'approved').select_related('bp').values("bp__name", "bp__image", "bp__fviews", "bp__flikes", "bp__fdownloads", "bp__fshare", "bp__comments", "bp__bp_id", "bp__user__name")
        if favorites:
            fav_list = list(favorites)
            for f in fav_list:
                img = f.get("bp__image") or ""
                f["image"] = img
                f["image_url"] = get_sfs_image_url(img)
                f["name"] = f.get("bp__name", "")
                f["bp_id"] = f.get("bp__bp_id", "")
            data.update({"favorites": fav_list})
        else:
            data.update({"action": "no"})
            data.update({"favorites": "no"})
    else:
        data.update({"message": "empty"})

    return JsonResponse(data, safe= False)



def check_like(request):
    bp_id = request.GET.get('bp_id', '').strip()
    user_id = request.GET.get('user_id', '').strip()

    if not bp_id:
        return JsonResponse({"status": False, "message": "Missing blueprint id."}, safe=False)

    if '-' in bp_id and not BP.objects.filter(bp_id=bp_id).exists():
        candidate_id = bp_id.rsplit('-', 1)[-1]
        if BP.objects.filter(bp_id=candidate_id).exists():
            bp_id = candidate_id

    client_ip = get_client_ip(request)
    user_obj = get_user_object(user_id) if user_id else None
    effective_user_id = user_obj.user_id if user_obj else None
    clean_ip = client_ip.replace('.', '_').replace(':', '_') if client_ip else "guest"
    anon_user_id = f"anon_{clean_ip}"

    favorite_filter = Q(bp_pla_id=bp_id, type="like")
    if effective_user_id:
        favorite_filter &= (Q(user_id=effective_user_id) | Q(user_id=user_id))
    else:
        favorite_filter &= (Q(user_id=anon_user_id) | Q(ip=client_ip, user_id__startswith="anon_"))

    is_liked = BpDlv.objects.filter(favorite_filter).exists()
    return JsonResponse({"status": True, "liked": is_liked}, safe=False)


def like_comment(request):
    comment_id = request.GET.get('comment_id', '').strip() or request.POST.get('comment_id', '').strip()
    if not comment_id:
        return JsonResponse({"status": False, "message": "Missing comment id."}, safe=False)

    comment = Comments.objects.filter(id=comment_id).first()
    if not comment:
        return JsonResponse({"status": False, "message": "Comment not found."}, safe=False)

    return JsonResponse({"status": True, "message": "Comment liked.", "liked": True}, safe=False)

# 2_100 start 

def home_blue_2_100(request):

    data = {
        "status": True,
        "message": "success"
    }

    blueprints = BP.objects.filter(fviews__gte = 1, status="approved", type="blueprint").select_related('user').prefetch_related('bp_category_bp__category').order_by('?')[:5]
    blueprint_list = []

    for bp in blueprints:
        blueprint_list.append({
            "name": bp.name,
            "image": bp.image,
            "views": bp.fviews,
            "likes": bp.flikes,
            "downloads": bp.fdownloads,
            "share": bp.fshare,
            "comments": bp.comments,
            "bp_id": bp.bp_id,
            "user": bp.user.name,

            "categories": [
                {
                    "name": cat.category.bp_name,
                    "cat_id": cat.category.category_id,
                }
                for cat in bp.bp_category_bp.all()
            ]
        })

    data['blueprints'] = blueprint_list

    return JsonResponse(data, safe=False)


def home_pla_2_100(request):

    data = {
        "status": True,
        "message": "success"
    }

    bp = BP.objects.filter(views__gte = 0, status="approved", type="planet").order_by('?').values("views", "name", "image", "fviews", "flikes", "fdownloads", "comments", "fshare", "bp_id", "user__name")[:5]
    
    data['planets'] = list(bp)

    return JsonResponse(data, safe=False)


def home_cat_2_100(request):
        
    data = {
        "status": True,
        "message": "success"
    }

    bp = BpCat.objects.filter(status="approved").annotate(
    blueprint_count=Count('bp_categories__bp', distinct=True)).order_by('?').values("bp_name", "bp_img", "bp_para", "category_id", "blueprint_count")[:5]
    
    data['categories'] = list(bp)

    return JsonResponse(data, safe=False)

# 2_100 end 


def home_blueprints(request):
    blueprints = BP.objects.filter(status = "approved", fviews__gte= 1000)[:10]
    data = {
        "status": True,
        "message": "success",
        "blueprints": list(blueprints.values("name", "image"))

    }
    return JsonResponse(data, safe=False)

def feature(request):
    blueprint = BP.objects.filter(feature=1, status="approved").order_by('?')[:1]
    data = {
        "status": True,
        "message": "success",
    }

    if blueprint:
        data.update({"blueprint": blueprint.values("name", "fviews", "fdownloads", "fshare", "comments", "bp_id")})
    else:
        data.update({"action": "no"})
    return JsonResponse(data, safe=False)


def home_pla(request):
    pla = BP.objects.filter(status="approved", type="planet")

    data = {
        "status": True,
        "message": "success",
        "blueprints": list(pla.values()),
    }

    return JsonResponse(data, safe=False)


class BlueprintsListView(generics.ListAPIView):
    """
    DRF List view for blueprints with PageNumberPagination.
    """
    queryset = BP.objects.filter(status="approved", type="blueprint").order_by("-id")
    serializer_class = BlueprintSummarySerializer
    pagination_class = BlueprintPagination


class PlaworListView(generics.ListAPIView):
    """
    DRF List view for planet worlds with PageNumberPagination.
    """
    queryset = BP.objects.filter(status="approved", type="planet").order_by("-id")
    serializer_class = BlueprintSummarySerializer
    pagination_class = PlanetPagination


class ModsListView(generics.ListAPIView):
    """
    DRF List view for mods with PageNumberPagination.
    """
    queryset = BP.objects.filter(status="approved", type="mod").order_by("-id")
    serializer_class = BlueprintSummarySerializer
    pagination_class = ModsPagination


blueprints = BlueprintsListView.as_view()
plawor = PlaworListView.as_view()
mods = ModsListView.as_view()


# account and signin

def create_account(request):
    fullname = request.GET.get('fullname', '')
    lastname = request.GET.get('lastname', '')
    email = request.GET.get('email', '')
  
    
    data = {
        "status": True,
        "message": "success",
    }

    if fullname and lastname and email:

        user = AllUsers.objects.filter(email=email).order_by('id').first()

        if user:
            data.update({
                "data": "Email already exists",
                "user_id": user.user_id,
                "signin": user.user_id
            })
            return JsonResponse(data)
        
        create_user = AllUsers.objects.create(email=email,)

        data.update({"data": "User Created"})

    else:
        data.update({"data": "All are mandatory fields"})
    return JsonResponse(data, safe=False)

def create_account_pass(request):
    password = request.GET.get('password', '')
    user_id = request.GET.get('user_id', '')

    data = {
        "status": True,
        "message": "success",
    }

    if password and user_id:

        passw = AllUsers.objects.filter(user_id=user_id).first()

        if passw:
            passw.password = password
            passw.status="approved"
            passw.save()

            
            data.update({"signin": passw.user_id})
        else:
            data.update({"signin": "no"})
    else:
        data.update({"signin": "missing fields"})
    return JsonResponse(data, safe=False)


def change_password(request):
    password = request.GET.get('password', '')
    email = request.GET.get('email', '')
    
    data = {
        "status": True,
        "message": "success",
    }

    if password and email:
        ex = AllUsers.objects.filter(email=email).first()
        if ex:
            ex.password = password
            ex.save()
            data.update({"signin": "updated"})
        else:
            data.update({"signin": "exists"})
    else:
        data.update({"signin": "empty"})
    return JsonResponse(data, safe=False)


def signin(request):
    email = request.GET.get('email', '')
    password = request.GET.get('password', '')
    
    data = {
        "status": True,
        "message": "success",
    }

    if email and password:
        password = hashlib.md5(password.encode()).hexdigest()

        user = AllUsers.objects.filter(status="approved", email=email, password=password).first()
        if user:

            data.update({"data": user.user_id})
        else:
            data.update({"data": "Invalid details"})
        
    else:
        data.update({"data": "email and password mandatory fields"})
    return JsonResponse(data, safe=False)


def profile(request):
    user_id = request.GET.get('user_id', '')
    
    data = {
            "status": True,
            "message": "success"
        }
    if user_id:
        profile = AllUsers.objects.filter(user_id = user_id, status = 'approved').first()

        if profile:

            data.update({"name": profile.name, "email": profile.email})
        else:
            data.update({"action": "no user"})
    else:
        data.update({"message": "empty"})

    return JsonResponse(data, safe= False)

# account and signin end


def home_cat(request):
    cat = BpCat.objects.filter(status="approved")

    data = {
        "status": True,
        "message": "success",
        "blueprints": cat,
    }

    return JsonResponse(data, safe=False)


def page(request):
    off = request.GET.get('off')

    if off is not None and off.isnumeric():
        off = int(off)

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM sfs_bp WHERE status = 'approved' and type='blueprint'")
            rows = cursor.fetchone()[0]

        total_pages = rows // 10 

        if off < 1:
            off = 1

        if off >= total_pages:
            next_page = off
            back_page = off - 1
        else:
            next_page = off + 1
            back_page = off - 1

        # Page dictionary
        if off <= 1:
            pages = {
                "first": 0,
                "empty": 0,
                "back": 0,
                "current": off,
                "next": next_page,
                "empty1": 0,
                "last": total_pages
            }
        else:
            pages = {
                "first": 1,
                "empty": 0,
                "back": back_page,
                "current": off,
                "next": next_page,
                "empty1": 0,
                "last": total_pages
            }

        return JsonResponse({
            "status": True,
            "message": "success",
            "pages": pages
        })

    else:
        return JsonResponse({
            "status": False,
            "message": "empty"
        })


def pla_page(request):
    off = request.GET.get('off')

    if off and off.isnumeric():
        off = int(off)

        rows = BP.objects.filter(status='approved', type='planet').count()

        total_pages = rows // 10

        if off < 1:
            off = 1

        if off >= total_pages:
            next_page = off
            back_page = off - 1
        else:
            next_page = off + 1
            back_page = off - 1

        if off <= 1:
            pages = {
                "first": 0,
                "empty": 0,
                "back": 0,
                "current": off,
                "next": next_page,
                "empty1": 0,
                "last": total_pages
            }
        else:
            pages = {
                "first": 1,
                "empty": 0,
                "back": back_page,
                "current": off,
                "next": next_page,
                "empty1": 0,
                "last": total_pages
            }

        # JSON Response (like echo json_encode)
        return JsonResponse({
            "status": True,
            "message": "success",
            "pages": pages
        })
    
    return JsonResponse({
        "status": True,
        "message": "empty"
    })





def inner_bp(request):
    blueprint_id = request.GET.get('bp_id', '').strip()

    if blueprint_id:
        # 1. Direct match on bp_id
        blueprint = BP.objects.filter(bp_id=blueprint_id).first()

        # 2. Extract candidate bp_id if compound SEO slug (e.g., 'mars-rover-with-rocket-E3VH5X3U1CMB39DRLAQR')
        if not blueprint and '-' in blueprint_id:
            candidate = blueprint_id.rsplit('-', 1)[-1].strip()
            if candidate:
                blueprint = BP.objects.filter(bp_id=candidate).first()

        if not blueprint and '_' in blueprint_id:
            candidate = blueprint_id.rsplit('_', 1)[-1].strip()
            if candidate:
                blueprint = BP.objects.filter(bp_id=candidate).first()

        if blueprint:
            cats = []
            try:
                for c in BPCategories.objects.filter(bp=blueprint).select_related('category'):
                    if c.category:
                        cats.append({
                            "name": c.category.bp_name,
                            "cat_id": c.category.category_id,
                        })
            except Exception:
                pass

            gallery = []
            if blueprint.image:
                gallery.append(get_sfs_image_url(blueprint.image))
            try:
                for extra in BPImages.objects.filter(bp=blueprint):
                    url = get_sfs_image_url(extra.image)
                    if url and url not in gallery:
                        gallery.append(url)
            except Exception:
                pass

            user_name = "Spaceflight Simulator"
            try:
                if blueprint.user and hasattr(blueprint.user, 'name') and blueprint.user.name:
                    user_name = blueprint.user.name
            except Exception:
                pass

            bp_dict = {
                "bp_id": blueprint.bp_id,
                "name": blueprint.name,
                "image": blueprint.image,
                "image_url": get_sfs_image_url(blueprint.image),
                "images": gallery,
                "description": blueprint.description or "",
                "sfs_link": blueprint.sfs_link or "",
                "zipfiles": blueprint.zipfiles or "",
                "type": blueprint.type or "blueprint",
                "status": blueprint.status or "approved",
                "views": blueprint.views,
                "downloads": blueprint.downloads,
                "likes": blueprint.likes,
                "share": blueprint.share,
                "fviews": blueprint.fviews,
                "fdownloads": blueprint.fdownloads,
                "flikes": blueprint.flikes,
                "fshare": blueprint.fshare,
                "comments": blueprint.comments,
                "user": user_name,
                "user__name": user_name,
                "categories": cats,
            }

            return JsonResponse({
                "status": True,
                "message": "success",
                "blueprints": bp_dict
            }, safe=False)
        else:
            return JsonResponse({"status": False, "action": "no blueprint", "message": "Blueprint not found"}, safe=False)
    else:
        return JsonResponse({"status": False, "message": "empty"}, safe=False)



# insertions 


def error_insert(request):
    error_id = request.GET.get('error_id', '')
    error_msg = request.GET.get('error_msg', '')
    platform = request.GET.get('platform', '')
    platform_name = request.GET.get('platform_name', '')
    user_id = request.GET.get('user_id', '')
    version = request.GET.get('version', '')

    data = {
        "status": True,
        "message": "success",
    }

    if error_id and error_msg and platform and platform_name and version:
        
        if user_id:
            insert_error = AllErrors.objects.create(
                error_id=error_id,
                error_msg=error_msg,
                user_id=user_id,
                ip=request.META.get('REMOTE_ADDR'),
                platform=platform,
                platform_name=platform_name,
                time=timezone.now(),
            )
            data.update({"data": "Inserted"})
        else:
            insert_error = AllErrors.objects.create(
                    error_id=error_id,
                    error_msg=error_msg,
                    user_id='null',
                    ip=request.META.get('REMOTE_ADDR'),
                    platform=platform,
                    platform_name=platform_name,
                    time=timezone.now(),
                )
            data.update({"data": "Inserted"})

    else:
        data.update({"data": "All are mandatory fields"})
    return JsonResponse(data, safe=False)


def all_insert(request):
    user_id = request.GET.get('user_id', '')
    activity_id = request.GET.get('activity_id', '')
    platform = request.GET.get('platform', '')
    platform_name = request.GET.get('platform_name', '')
    version = request.GET.get('version', '')
    
    data = {
        "status": True,
        "message": "success"
    }

    if activity_id and platform and platform_name and version:
        ip = request.META.get('REMOTE_ADDR')

        if user_id:

            insert = TotalActivity.objects.create(
                    ip = ip, 
                    user_id = user_id,
                    activity_id = activity_id,
                    platform = platform, 
                    platform_name = platform_name,
                    time=timezone.now(),
                )
        else:
            insert = TotalActivity.objects.create(
                    ip = ip, 
                    user_id = 'null',
                    activity_id = activity_id,
                    platform = platform, 
                    platform_name = platform_name,
                    time=timezone.now(),
                )

            
    else:
        data.update({"status": False})
    return JsonResponse(data, safe=False)


def insert_id(request):
    bp_pla_id = request.GET.get('bp_pla_id', '')
    user_id = request.GET.get('user_id', '')
    type = request.GET.get('type', '')
    download_type = request.GET.get('download_type', '')
    platform = request.GET.get('platform', '')
    platform_name = request.GET.get('platform_name', '')
    version = request.GET.get('version', '')

    data = {
        "status": True,
        "message": "success"
    }
    

    if not bp_pla_id or not user_id or not type or not download_type or not version:

        data.update({"user": "missing fields"})
        return JsonResponse(data, safe=False)

    else:
        ip = request.META.get('REMOTE_ADDR')
   
        if type == 'downloads':

            insert = BpDlv.objects.create(
                user_id = user_id, 
                platform=platform, 
                platform_name=platform_name, 
                type=type, 
                download_type=download_type, 
                ip=ip,
                bp_pla_id=bp_pla_id,
                time=timezone.now())
        else:

            insert = BpDlv.objects.create(
            user_id = user_id, 
            platform=platform, 
            platform_name=platform_name, 
            type=type, 
            download_type="null", 
            ip=ip, 
            bp_pla_id=bp_pla_id,
            time=timezone.now())

    return JsonResponse(data, safe=False)



# 2.1 version start


class Blueprints21ListView(generics.ListAPIView):
    """
    DRF List view for 2.1 blueprints with PageNumberPagination.
    Supports ?page=, ?off=, ?page_size=, and optional ?type= / ?category_id= / ?search= filtering.
    """
    serializer_class = Blueprint21Serializer
    pagination_class = BlueprintPagination

    def get_queryset(self):
        bp_type = self.request.query_params.get("type", "blueprint")
        category_id = self.request.query_params.get("category_id")
        search = self.request.query_params.get("search")

        qs = BP.objects.filter(status="approved").select_related('user').prefetch_related('bp_category_bp__category').order_by("-id")
        if bp_type and bp_type != "all":
            qs = qs.filter(type=bp_type)
        if category_id and category_id not in ("all", "All"):
            qs = qs.filter(bp_category_bp__category__category_id=category_id)
        if search and search.strip():
            qs = qs.filter(name__icontains=search.strip())
        return qs


blueprints_2_1 = Blueprints21ListView.as_view()


def random_blueprints_2_1(request):
    off_str = request.GET.get('off', '').strip()
    off_value = int(off_str) if off_str.isdigit() and int(off_str) > 0 else 1

    start = (off_value - 1) * 10
    end = off_value * 10
    data = {
        "status": True,
        "message": "success",
    }


    blueprints = BP.objects.filter(
    status="approved",
    type="blueprint"
    ).select_related('user').prefetch_related('bp_category_bp__category').order_by("?")[start:end]

    blueprint_list = []

    for bp in blueprints:
        blueprint_list.append({
            "name": bp.name,
            "image": bp.image,
            "views": bp.fviews,
            "likes": bp.flikes,
            "downloads": bp.fdownloads,
            "share": bp.fshare,
            "comments": bp.comments,
            "bp_id": bp.bp_id,
            "user": bp.user.name,

            "categories": [
                {
                    "name": cat.category.bp_name,
                    "cat_id": cat.category.category_id,
                }
                for cat in bp.bp_category_bp.all()
            ]
        })

    data.update({
        "off": off_value,
        "blueprints": blueprint_list
    })
    return JsonResponse(data, safe=False)



def profile_2_1(request):
    user_id = request.GET.get('user_id', '')
    
    data = {
            "status": True,
            "message": "success"
        }
    if user_id:
        profile = AllUsers.objects.filter(user_id = user_id, status = 'approved').first()

        if profile:

            data.update({"name": profile.name, "email": profile.email})
        else:
            data.update({"action": "no user"})
    else:
        data.update({"message": "empty"})

    return JsonResponse(data, safe= False)


class Planets21ListView(generics.ListAPIView):
    """
    DRF List view for 2.1 planets with PlanetPagination.
    Supports ?page=, ?off=, ?page_size=, and optional ?search= filtering.
    """
    serializer_class = Blueprint21Serializer
    pagination_class = PlanetPagination

    def get_queryset(self):
        search = self.request.query_params.get("search")
        qs = BP.objects.filter(status="approved", type="planet").select_related('user').prefetch_related('bp_category_bp__category').order_by("-id")
        if search and search.strip():
            qs = qs.filter(name__icontains=search.strip())
        return qs


planets_2_1 = Planets21ListView.as_view()


class Mods21ListView(generics.ListAPIView):
    """
    DRF List view for 2.1 mods with ModsPagination.
    Supports ?page=, ?off=, ?page_size=, and optional ?search= filtering.
    """
    serializer_class = Blueprint21Serializer
    pagination_class = ModsPagination

    def get_queryset(self):
        search = self.request.query_params.get("search")
        qs = BP.objects.filter(status="approved", type="mod").select_related('user').prefetch_related('bp_category_bp__category').order_by("-id")
        if search and search.strip():
            qs = qs.filter(name__icontains=search.strip())
        return qs


mods_2_1 = Mods21ListView.as_view()


def _order_by_position(qs):
    """Order blueprints with explicit position > 0 first (ascending), then newest."""
    return qs.annotate(
        _pos_unset=Case(
            When(position__gt=0, then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        )
    ).order_by("_pos_unset", "position", "-id")


class Blueprints22ListView(generics.ListAPIView):
    """
    DRF List view for 2.2 blueprints ordered by position value (ascending > 0 first, then -id).
    Supports ?page=, ?off=, ?page_size=, ?type=, ?category_id=, ?search=, and ?user_id=.
    """
    serializer_class = Blueprint22Serializer
    pagination_class = BlueprintPagination

    def get_queryset(self):
        bp_type = self.request.query_params.get("type", "blueprint")
        category_id = self.request.query_params.get("category_id")
        search = self.request.query_params.get("search")
        user_id = self.request.query_params.get("user_id", "").strip()

        qs = BP.objects.filter(status="approved").select_related("user").prefetch_related("bp_category_bp__category")
        if bp_type and bp_type != "all":
            qs = qs.filter(type=bp_type)
        if category_id and category_id not in ("all", "All"):
            qs = qs.filter(bp_category_bp__category__category_id=category_id)
        if search and search.strip():
            qs = qs.filter(name__icontains=search.strip())
        if user_id:
            user_obj = get_user_object(user_id)
            if user_obj:
                qs = qs.filter(user=user_obj)
            else:
                qs = qs.none()
        return _order_by_position(qs)


blueprints_2_2 = Blueprints22ListView.as_view()


class Planets22ListView(generics.ListAPIView):
    """DRF List view for 2.2 planets ordered by position value."""
    serializer_class = Blueprint22Serializer
    pagination_class = PlanetPagination

    def get_queryset(self):
        search = self.request.query_params.get("search")
        qs = BP.objects.filter(status="approved", type="planet").select_related("user").prefetch_related("bp_category_bp__category")
        if search and search.strip():
            qs = qs.filter(name__icontains=search.strip())
        return _order_by_position(qs)


planets_2_2 = Planets22ListView.as_view()


class Mods22ListView(generics.ListAPIView):
    """DRF List view for 2.2 mods ordered by position value."""
    serializer_class = Blueprint22Serializer
    pagination_class = ModsPagination

    def get_queryset(self):
        search = self.request.query_params.get("search")
        qs = BP.objects.filter(status="approved", type="mod").select_related("user").prefetch_related("bp_category_bp__category")
        if search and search.strip():
            qs = qs.filter(name__icontains=search.strip())
        return _order_by_position(qs)


mods_2_2 = Mods22ListView.as_view()


def user_blueprints_2_2(request):
    """
    Return all blueprints/planets/mods uploaded by a specific user along with aggregate views & engagement totals.
    Supports ?user_id= (or authenticated user / X-User-Id), optional ?type=, optional ?status=.
    """
    raw_uid = (
        request.GET.get("user_id", "").strip()
        or request.headers.get("X-User-Id", "").strip()
    )
    if not raw_uid and getattr(request, "user", None) and request.user.is_authenticated:
        raw_uid = getattr(request.user, "user_id", "") or str(request.user.id)

    if not raw_uid:
        return JsonResponse({"status": False, "message": "user_id is required", "blueprints": []}, status=400)

    user_obj = get_user_object(raw_uid)
    if not user_obj:
        return JsonResponse({"status": False, "message": "User not found", "blueprints": []}, status=404)

    qs = BP.objects.filter(user=user_obj).select_related("user").prefetch_related("bp_category_bp__category")
    bp_type = request.GET.get("type", "").strip()
    if bp_type and bp_type != "all":
        qs = qs.filter(type=bp_type)
    status_filter = request.GET.get("status", "").strip()
    if status_filter and status_filter != "all":
        qs = qs.filter(status=status_filter)

    qs = _order_by_position(qs)
    serialized = Blueprint22Serializer(qs, many=True).data

    total_views = sum((b.views or 0) for b in qs)
    total_fviews = sum((b.fviews or 0) for b in qs)
    total_downloads = sum((b.downloads or 0) for b in qs)
    total_likes = sum((b.likes or 0) for b in qs)

    return JsonResponse({
        "status": True,
        "user_id": user_obj.user_id,
        "user_name": user_obj.name or user_obj.username,
        "total_uploads": len(serialized),
        "total_views": total_views,
        "total_fviews": total_fviews,
        "total_downloads": total_downloads,
        "total_likes": total_likes,
        "blueprints": serialized,
    }, safe=False)


def _parse_ad_bool(val, default=False):
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("yes", "true", "1", "y"):
        return True
    if s in ("no", "false", "0", "n", ""):
        return False
    return default


def _parse_ad_revenue(val):
    from decimal import Decimal, InvalidOperation
    import re as _re
    if val is None:
        return Decimal("0")
    s = str(val).strip()
    m = _re.search(r"[-+]?\d+(?:\.\d+)?", s)
    if not m:
        return Decimal("0")
    try:
        return Decimal(m.group(0))
    except InvalidOperation:
        return Decimal("0")


def _parse_ad_int(val, default=None):
    import re as _re
    if val is None or val == "":
        return default
    m = _re.search(r"-?\d+", str(val))
    if not m:
        return default
    try:
        return int(m.group(0))
    except ValueError:
        return default


@csrf_exempt
def store_ad_serving_report(request):
    """
    Store or update mobile Ad Serving / Mediation Reports (IMPRESSION, PAID_EVENT, REWARD_EARNED, AD_LOADED, etc.).
    Accepts JSON POST, form POST, or GET query params.
    """
    import json as _json
    from datetime import timedelta as _td
    from django.db.models import Sum as _Sum

    params = {}
    if request.method == "POST":
        try:
            body_data = _json.loads(request.body.decode("utf-8"))
            if isinstance(body_data, dict):
                params.update(body_data)
        except Exception:
            for k, v in request.POST.items():
                params[k] = v
    for k, v in request.GET.items():
        if k not in params:
            params[k] = v

    record_id = str(params.get("record_id") or params.get("recordId") or params.get("id") or "").strip()
    event_type = str(params.get("event_type") or params.get("eventType") or params.get("event") or "IMPRESSION").strip().upper()
    placement = str(params.get("placement") or "").strip()
    ad_format = str(params.get("ad_format") or params.get("format") or "").strip()
    request_sdk = str(params.get("request_sdk") or params.get("requestSdk") or "").strip()
    serving_network = str(params.get("serving_network") or params.get("servingNetwork") or params.get("winner") or "").strip()
    mediation = str(params.get("mediation") or "").strip()
    adapter_class = str(params.get("adapter_class") or params.get("adapterClass") or params.get("adapter") or "").strip()
    ad_source_name = str(params.get("ad_source_name") or params.get("adSourceName") or "").strip()

    ad_loaded = _parse_ad_bool(params.get("ad_loaded") if "ad_loaded" in params else params.get("adLoaded"), default=(event_type in ("AD_LOADED", "IMPRESSION", "PAID_EVENT")))
    impression = _parse_ad_bool(params.get("impression"), default=(event_type in ("IMPRESSION", "PAID_EVENT")))
    paid_event = _parse_ad_bool(params.get("paid_event") if "paid_event" in params else params.get("paidEvent"), default=(event_type == "PAID_EVENT"))
    reward_earned = _parse_ad_bool(params.get("reward_earned") if "reward_earned" in params else params.get("rewardEarned"), default=(event_type == "REWARD_EARNED"))

    revenue = _parse_ad_revenue(params.get("revenue"))
    currency = str(params.get("currency") or "USD").strip().upper()[:10] or "USD"
    latency_ms = _parse_ad_int(params.get("latency_ms") if "latency_ms" in params else params.get("latency"), default=None)
    attempts = _parse_ad_int(params.get("attempts"), default=1) or 1
    ad_status = str(params.get("status") or "").strip()
    bp_id = str(params.get("bp_id") or "").strip()
    app_version = str(params.get("app_version") or params.get("version") or "2.2").strip()[:20]
    raw_report = str(params.get("raw_report") or "").strip()

    raw_uid = str(params.get("user_id") or request.headers.get("X-User-Id", "") or "").strip()
    if not raw_uid and getattr(request, "user", None) and request.user.is_authenticated:
        raw_uid = getattr(request.user, "user_id", "") or str(request.user.id)
    user_obj = get_user_object(raw_uid) if raw_uid else None
    client_ip = get_client_ip(request)

    try:
        # Enrich recent record with same record_id + placement + ip when PAID_EVENT or REWARD_EARNED arrives
        existing = None
        if record_id and event_type in ("PAID_EVENT", "REWARD_EARNED"):
            cutoff = timezone.now() - _td(minutes=15)
            existing = (
                AdServingReport.objects.filter(
                    record_id=record_id,
                    placement=placement,
                    ip=client_ip,
                    created_at__gte=cutoff,
                )
                .order_by("-created_at")
                .first()
            )

        if existing:
            existing.event_type = event_type
            existing.ad_loaded = existing.ad_loaded or ad_loaded
            existing.impression = existing.impression or impression
            existing.paid_event = existing.paid_event or paid_event
            existing.reward_earned = existing.reward_earned or reward_earned
            if revenue > 0:
                existing.revenue = revenue
            if currency:
                existing.currency = currency
            if serving_network:
                existing.serving_network = serving_network
            if mediation:
                existing.mediation = mediation
            if adapter_class:
                existing.adapter_class = adapter_class
            if ad_source_name:
                existing.ad_source_name = ad_source_name
            if latency_ms is not None:
                existing.latency_ms = latency_ms
            if ad_status:
                existing.status = ad_status
            if raw_report:
                existing.raw_report = (existing.raw_report + "\n" + raw_report).strip()
            existing.save()
            report = existing
            created = False
        else:
            report = AdServingReport.objects.create(
                report_id=f"ad_{unique_id(14).lower()}",
                record_id=record_id[:50],
                event_type=event_type[:40],
                placement=placement[:80],
                ad_format=ad_format[:40],
                request_sdk=request_sdk[:80],
                serving_network=serving_network[:80],
                mediation=mediation[:120],
                adapter_class=adapter_class[:255],
                ad_source_name=ad_source_name[:120],
                ad_loaded=ad_loaded,
                impression=impression,
                paid_event=paid_event,
                reward_earned=reward_earned,
                revenue=revenue,
                currency=currency,
                latency_ms=latency_ms,
                attempts=attempts,
                status=ad_status[:50],
                bp_id=bp_id[:50],
                user=user_obj,
                ip=client_ip[:50],
                app_version=app_version,
                raw_report=raw_report,
            )
            created = True

        return JsonResponse({
            "status": True,
            "created": created,
            "report_id": report.report_id,
            "record_id": report.record_id,
            "event_type": report.event_type,
            "placement": report.placement,
            "revenue": str(report.revenue),
            "currency": report.currency,
            "paid_event": report.paid_event,
            "reward_earned": report.reward_earned,
        })
    except Exception as e:
        return JsonResponse({"status": False, "error": str(e)}, status=500)


def list_ad_serving_reports(request):
    """Retrieve stored Ad Serving Reports (paginated across all logs) and aggregate totals."""
    from django.db.models import Q as _Q, Sum as _Sum

    try:
        placement = request.GET.get("placement", "").strip()
        event_type = request.GET.get("event_type", "").strip().upper()
        search = request.GET.get("search", "").strip()
        page_param = request.GET.get("page")
        page_size_param = request.GET.get("page_size")
        limit_param = request.GET.get("limit")

        qs = AdServingReport.objects.select_related("user").all().order_by("-created_at")
        if placement:
            qs = qs.filter(placement=placement)
        if event_type:
            qs = qs.filter(event_type=event_type)
        if search:
            qs = qs.filter(
                _Q(record_id__icontains=search)
                | _Q(report_id__icontains=search)
                | _Q(placement__icontains=search)
                | _Q(serving_network__icontains=search)
                | _Q(ad_source_name__icontains=search)
                | _Q(adapter_class__icontains=search)
                | _Q(bp_id__icontains=search)
                | _Q(ip__icontains=search)
                | _Q(status__icontains=search)
            )

        total_records = qs.count()
        agg = qs.aggregate(total_revenue=_Sum("revenue"))

        if page_param is not None or page_size_param is not None:
            page = max(1, int(page_param or 1))
            page_size = min(200, max(1, int(page_size_param or 25)))
            offset = (page - 1) * page_size
            page_qs = qs[offset : offset + page_size]
            total_pages = max(1, (total_records + page_size - 1) // page_size)
        else:
            limit = min(5000, max(1, int(limit_param or 200)))
            page = 1
            page_size = limit
            page_qs = qs[:limit]
            total_pages = 1

        reports = [
            {
                "report_id": r.report_id,
                "record_id": r.record_id,
                "event_type": r.event_type,
                "placement": r.placement,
                "ad_format": r.ad_format,
                "request_sdk": r.request_sdk,
                "serving_network": r.serving_network,
                "mediation": r.mediation,
                "adapter_class": r.adapter_class,
                "ad_source_name": r.ad_source_name,
                "ad_loaded": r.ad_loaded,
                "impression": r.impression,
                "paid_event": r.paid_event,
                "reward_earned": r.reward_earned,
                "revenue": str(r.revenue),
                "currency": r.currency,
                "latency_ms": r.latency_ms,
                "attempts": r.attempts,
                "status": r.status,
                "bp_id": r.bp_id,
                "user_id": r.user.user_id if r.user else None,
                "ip": r.ip,
                "app_version": r.app_version,
                "created_at": timezone.localtime(r.created_at).strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            }
            for r in page_qs
        ]

        distinct_placements = sorted(
            p for p in AdServingReport.objects.values_list("placement", flat=True).distinct() if p
        )

        return JsonResponse({
            "status": True,
            "summary": {
                "total_records": total_records,
                "total_impressions": qs.filter(impression=True).count(),
                "total_paid_events": qs.filter(paid_event=True).count(),
                "total_rewards": qs.filter(reward_earned=True).count(),
                "total_revenue": str(agg["total_revenue"] or 0),
                "currency": "USD",
            },
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total_records": total_records,
                "total_pages": total_pages,
            },
            "placements": distinct_placements,
            "reports": reports,
        })
    except Exception as e:
        return JsonResponse({"status": False, "error": str(e)}, status=500)



# legacy duplicate inner_bp removed
def add_favorite(request):
    user_id = request.GET.get('user_id', '')
    bp_pla_id = request.GET.get('bp_pla_id', '')
    type = request.GET.get('type', '')

    data = {
        "status": True,
        "message": "success"
    }

    if user_id and bp_pla_id and type:
        created = Favorites.objects.get_or_create(user_id=user_id, bp_pla_id=bp_pla_id, type=type)
        if created:
            data.update({"data": "Added to favorites"})
        else:
            data.update({"data": "Already in favorites"})
    else:
        data.update({"data": "All fields are mandatory"})
    
    return JsonResponse(data, safe=False)



def remove_favorite(request):
    user_id = request.GET.get('user_id', '')
    bp_pla_id = request.GET.get('bp_pla_id', '')
    type = request.GET.get('type', '')

    data = {
        "status": True,
        "message": "success"
    }


    if user_id and bp_pla_id and type:
        favorite = Favorites.objects.filter(user_id=user_id, bp_pla_id=bp_pla_id, type=type).first()
        if favorite:
            favorite.delete()
            data.update({"data": "Removed from favorites"})
        else:
            data.update({"data": "Not found in favorites"})
    else:
        data.update({"data": "All fields are mandatory"})
    
    return JsonResponse(data, safe=False)



def search_2_1(request):
    query = request.GET.get('query', '').strip()

    data = {
        "status": True,
        "message": "success",
    }

    if query:
        blueprints = BP.objects.filter(name__icontains=query, status="approved")

        if blueprints.count() == 0:
            blueprints = BP.objects.filter(status="approved").order_by('?')[:20]


        blueprint_list = []

        for bp in blueprints:
            blueprint_list.append({
                "name": bp.name,
                "image": bp.image,
                "image_url": get_sfs_image_url(bp.image),
                "views": bp.fviews,
                "likes": bp.flikes,
                "downloads": bp.fdownloads,
                "share": bp.fshare,
                "comments": bp.comments,
                "bp_id": bp.bp_id,
                "user": bp.user.name,

                "categories": [
                    {
                        "name": cat.category.bp_name,
                        "cat_id": cat.category.category_id,
                    }
                    for cat in bp.bp_category_bp.all()
                ]
            })



            data.update({
                "blueprints": blueprint_list,
            })
    else:
        data.update({"message": "empty"})

    return JsonResponse(data, safe=False)


def categories_2_1(request):

    from django.db.models import Count
    
    categories = BpCat.objects.filter(status="approved").annotate(
    blueprint_count=Count('bp_categories__bp', distinct=True))


    cats_data = list(categories.values(
        "category_id",
        "bp_name",
        "bp_img",
        "bp_para",
        "blueprint_count"
    ))
    for c in cats_data:
        c["image_url"] = get_sfs_image_url(c.get("bp_img", ""))

    data = {
        "status": True,
        "message": "success",
        "categories": cats_data
    }


    return JsonResponse(data, safe=False)

data = {
    "status": True,
    "message": "success",
}


def insert_dlv(request):
    bp_id = request.GET.get('bp_id', '')
    type = request.GET.get('type', '')
    download_type = request.GET.get('download_type', '')
    utm_source = request.GET.get('utm_source', None)

    if bp_id and type and download_type:

        utils.insert_dlv(get_client_ip(request), bp_id, type, request.GET.get('user_id', 'anonymous'), download_type, "2.1", utm_source=utm_source)

        return JsonResponse(data, safe=False)
    else:
    
        data.update({"message": "empty"})
        return JsonResponse(data, safe=False)


def inner_cat_2_1(request):
    category_id = request.GET.get('category_id', '')
    data = {
        "status": True,
        "message": "success",
    }


    if category_id:
        categories = BPCategories.objects.filter(category_id = category_id, status="approved")


        if categories:

            data.update({"current": category_id, "c_name": categories.first().category.bp_name, "c_para": categories.first().category.bp_para})


            blueprint_list = []

            for bp in categories:
                blueprint_list.append({
                    "name": bp.bp.name,
                    "image": bp.bp.image,
                    "image_url": get_sfs_image_url(bp.bp.image),
                    "views": bp.bp.fviews,
                    "likes": bp.bp.flikes,
                    "downloads": bp.bp.fdownloads,
                    "share": bp.bp.fshare,
                    "comments": bp.bp.comments,
                    "bp_id": bp.bp.bp_id,
                    "user": bp.bp.user.name,

                    "categories": [
                        {
                            "name": cat.category.bp_name,
                            "cat_id": cat.category.category_id,
                        }
                        for cat in bp.bp.bp_category_bp.all()
                    ]
                })
            data.update({"categories": 
                        #list(categories.values("category_id", "bp__name", "bp__image", "bp__fviews", "bp__flikes", "bp__fdownloads", "bp__fshare", "bp__comments", "bp__bp_id", "bp__user__name"))

                        blueprint_list
                        })
        else:
            data.update({"message": "no"})

        return JsonResponse(data, safe=False)

    else:
    
        data.update({"message": "empty"})
        return JsonResponse(data, safe=False)


# 2.1 version end


# ==============================================================================
# DYNAMIC COMMENTS APIS
# ==============================================================================

def get_comments(request):
    bp_id = request.GET.get('bp_id', '')
    user_id = request.GET.get('user_id', '')

    if not bp_id:
        return JsonResponse({"status": False, "message": "bp_id required", "comments": []})

    comments_qs = Comments.objects.filter(bp_id=bp_id).select_related('user').order_by('time')

    comments_list = []
    for c in comments_qs:
        author_name = "Space Pilot"
        if c.user:
            author_name = c.user.name or c.user.username or "Space Pilot"

        time_str = "Recently"
        if c.time:
            time_str = c.time.strftime("%d %b %Y, %H:%M")

        is_owner = False
        if user_id and c.user and str(c.user.user_id) == str(user_id):
            is_owner = True

        raw_text = c.comment or ""
        parent_id = None
        if raw_text.startswith("[reply:") and "]" in raw_text:
            idx = raw_text.find("]")
            parent_id = raw_text[7:idx].strip()
            raw_text = raw_text[idx + 1:].strip()

        comments_list.append({
            "id": str(c.id),
            "user_id": str(c.user.user_id) if c.user else "",
            "author": author_name,
            "text": raw_text,
            "parent_id": parent_id,
            "time": time_str,
            "is_owner": is_owner
        })

    return JsonResponse({
        "status": True,
        "count": len(comments_list),
        "comments": comments_list
    }, safe=False)


@csrf_exempt
def add_comment(request):
    bp_id = request.GET.get('bp_id', '') or request.POST.get('bp_id', '')
    user_id = request.GET.get('user_id', '') or request.POST.get('user_id', '')
    text = request.GET.get('comment_text', '') or request.POST.get('comment_text', '')
    parent_id = request.GET.get('parent_id', '') or request.POST.get('parent_id', '')

    if not (bp_id and user_id and text):
        return JsonResponse({"status": False, "message": "bp_id, user_id, and comment_text required"})

    bp_obj = BP.objects.filter(bp_id=bp_id).first()
    if not bp_obj:
        return JsonResponse({"status": False, "message": "Blueprint not found"})

    user_obj = get_user_object(user_id)
    if not user_obj:
        clean_username = str(user_id).replace("@", "_").replace(".", "_")
        user_obj = AllUsers.objects.create(
            user_id=user_id,
            username=clean_username[:50],
            name="Space Pilot",
            email=user_id if "@" in user_id else f"{user_id}@sfs.app",
            platform="sfs",
            platform_name="sfs_blueprints",
            type="user",
            ip=get_client_ip(request)
        )

    final_comment_text = f"[reply:{parent_id}] {text.strip()}" if parent_id else text.strip()

    new_comment = Comments.objects.create(
        ip=get_client_ip(request),
        user=user_obj,
        bp=bp_obj,
        comment=final_comment_text,
        status="approved",
        time=timezone.now()
    )

    bp_obj.comments = Comments.objects.filter(bp_id=bp_id).count()
    bp_obj.save()

    return JsonResponse({
        "status": True,
        "message": "Comment posted successfully",
        "comment": {
            "id": str(new_comment.id),
            "user_id": str(user_id),
            "author": user_obj.name or "You",
            "text": text.strip(),
            "parent_id": str(parent_id) if parent_id else None,
            "time": "Just now",
            "is_owner": True
        },
        "count": bp_obj.comments
    }, safe=False)


@csrf_exempt
def edit_comment(request):
    comment_id = request.GET.get('comment_id', '') or request.POST.get('comment_id', '')
    user_id = request.GET.get('user_id', '') or request.POST.get('user_id', '')
    text = request.GET.get('comment_text', '') or request.POST.get('comment_text', '')

    if not (comment_id and user_id and text):
        return JsonResponse({"status": False, "message": "comment_id, user_id, and comment_text required"})

    comment_obj = Comments.objects.filter(id=comment_id, user__user_id=user_id).first()
    if not comment_obj:
        return JsonResponse({"status": False, "message": "Comment not found or unauthorized"})

    comment_obj.comment = text
    comment_obj.save()

    return JsonResponse({"status": True, "message": "Comment updated successfully"}, safe=False)


@csrf_exempt
def delete_comment(request):
    comment_id = request.GET.get('comment_id', '') or request.POST.get('comment_id', '')
    user_id = request.GET.get('user_id', '') or request.POST.get('user_id', '')

    if not (comment_id and user_id):
        return JsonResponse({"status": False, "message": "comment_id and user_id required"})

    comment_obj = Comments.objects.filter(id=comment_id, user__user_id=user_id).first()
    if not comment_obj:
        return JsonResponse({"status": False, "message": "Comment not found or unauthorized"})

    bp_id = comment_obj.bp_id
    comment_obj.delete()

    bp_obj = BP.objects.filter(bp_id=bp_id).first()
    count = 0
    if bp_obj:
        bp_obj.comments = Comments.objects.filter(bp_id=bp_id).count()
        bp_obj.save()
        count = bp_obj.comments

    return JsonResponse({
        "status": True,
        "message": "Comment deleted successfully",
        "count": count
    }, safe=False)