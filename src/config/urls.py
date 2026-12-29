from django.contrib import admin
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from portal import views

urlpatterns = [
    path("", views.dashboard, name="home"),
    path("admin/", admin.site.urls),
    path("health/", views.health, name="health"),
    path("accounts/login/", LoginView.as_view(), name="login"),
    path("accounts/logout/", LogoutView.as_view(), name="logout"),
    path("accounts/preferences/", views.preferences, name="preferences"),
    path("bets/", views.history, name="history"),
    path("bets/record/<int:pk>/", views.track, name="track"),
    path("games/<str:sport>/", views.dashboard, name="games"),
    path("games/<str:sport>/<int:pk>/", views.detail, name="game"),
    path("performance/<str:sport>/", views.performance, name="performance"),
]
