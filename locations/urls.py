from django.urls import path
from . import views

urlpatterns = [
    path('states/', views.states),
    path('districts/', views.districts),
    path('mandals/', views.mandals),
    path('villages/', views.villages),
    # Admin management
    path('admin/states/', views.admin_states),
    path('admin/districts/', views.admin_districts),
    path('admin/mandals/', views.admin_mandals),
    path('admin/villages/', views.admin_villages),
]
