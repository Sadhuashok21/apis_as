from django.shortcuts import render
from django.http import JsonResponse
from .models import SuperashokItem

def index(request):
    items = SuperashokItem.objects.all()
    return JsonResponse({
        "app": "superashok",
        "count": items.count(),
        "status": "active"
    })
