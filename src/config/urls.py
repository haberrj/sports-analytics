from django.contrib import admin
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path
from django.views.generic import TemplateView

from portal import accounts as a
from portal import billing as b
from portal import operations as ops
from portal import sports as s
from portal import views as v

admin.site.login_form = a.StaffLogin
urlpatterns = [
    path("", v.dashboard, name="home"),
    path("admin/login/", LoginView.as_view(authentication_form=a.StaffLogin), name="staff-login"),
    path("admin/", admin.site.urls),
    path("health/", v.health, name="health"),
    path("status/", ops.public, name="status"),
    path("operations/", ops.operations, name="operations"),
    path("api/v1/status/", ops.api_status),
    path("api/v1/games/<str:sport>/", ops.api_games),
    path("api/v1/admin/metrics/", ops.operations, {"api": True}),
    path("join/", a.join, name="join"),
    path("recover/", a.request_link, name="recover"),
    path("confirm/<str:kind>/<str:proof>/", a.confirm),
    path("unsubscribe/<str:proof>/", a.unsubscribe),
    path("accounts/login/", LoginView.as_view(authentication_form=a.Login), name="login"),
    path("accounts/logout/", LogoutView.as_view(), name="logout"),
    path("accounts/preferences/", v.preferences, name="preferences"),
    path("accounts/profile/", a.profile, name="profile"),
    path("accounts/security/", a.security, name="security"),
    path("accounts/export/", a.export, name="export"),
    path("welcome/", a.welcome, name="welcome"),
    path("theme/", a.theme, name="theme"),
    path("safety/", a.safety, name="safety"),
    path("cookies/", a.consent, name="cookies"),
    path("support/", a.support, name="support"),
    path("plans/", b.pricing, name="pricing"),
    path("billing/checkout/", b.checkout, name="checkout"),
    path("billing/portal/", b.manage, name="manage"),
    path("billing/hook/", b.hook, name="hook"),
    path("legal/", TemplateView.as_view(template_name="legal.html"), name="legal"),
    path("faq/", TemplateView.as_view(template_name="faq.html"), name="faq"),
    path("bets/", v.history, name="history"),
    path("bets/record/<int:pk>/", v.track, name="track"),
    path("games/<str:sport>/", v.dashboard, name="games"),
    path("games/<str:sport>/<int:pk>/", v.detail, name="game"),
    path("performance/<str:sport>/", s.explore, name="performance"),
    path("teams/<str:sport>/", s.standings, name="standings"),
    path("teams/<str:sport>/<slug:slug>/", s.team, name="team"),
    path("players/<str:sport>/<str:source>/<int:pk>/", s.player, name="player"),
    path("news/<str:sport>/", s.news, name="news"),
    path("following/", s.following, name="following"),
]
