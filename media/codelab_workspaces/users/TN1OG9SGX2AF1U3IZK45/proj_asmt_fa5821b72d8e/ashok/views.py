from django.shortcuts import render,redirect
from django.http import HttpResponse
from django.views import View
def ashok(request):
    return HttpResponse("ashok called")
class ashok1(View):
    def get(self,request):
        return redirect("ashok")
def dummy(request):
    return HttpResponse("dummy called")
def dummy1(request):
    return redirect("dummy")
