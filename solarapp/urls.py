from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, re_path

from solar import views

admin.site.site_header = "Solar Panel App - Setup"
admin.site.site_title = "Solar Panel App"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    re_path(r"^media/(?P<path>.+)$", views.protected_media, name="media"),
    path("", include("solar.urls")),
]
