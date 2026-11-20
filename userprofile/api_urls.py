from django.urls import path
from . import api_views

app_name = "userprofile_api"

urlpatterns = [
    path("register/", api_views.api_register, name="register"),
    path("login/", api_views.api_login, name="login"),
    path("logout/", api_views.api_logout, name="logout"),
    path("status/", api_views.api_status, name="status"),
]