from django.shortcuts import render, redirect
from django.http import HttpResponse, JsonResponse
from .models import Yashu
from django.views import View
from django.views.decorators.csrf import csrf_exempt

def index(request):
    return HttpResponse('index is called')
def yasaswi(request):
    return HttpResponse("yasaswi is called")

class yas(View):
    def get(self, request):
        yas=Yashu.objects.create(
        name="yasaswi",
        nick_name="yashu",
        roll_no="23",
        )
        return HttpResponse("success")
    

def yash(self,request):
    data=list(Yashu.objects.values())
    return JsonResponse(data, safe=False)


@csrf_exempt
def form(request):
    if request.method == "POST":

        name = request.POST.get('peru')

        print(name)
        
        return render(request, "ssv.html", {"name": name})
    
    elif request.method == 'GET':

        name = request.GET.get("peru")
        
        return render(request, "get.html", {"get": name})

    
    return render(request, "form.html")