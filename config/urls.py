from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from two_factor import urls as two_factor_urls
from two_factor.admin import AdminSiteOTPRequired

admin.site.__class__ = AdminSiteOTPRequired

urlpatterns = [
    path("admin/", admin.site.urls),
    path(
        "",
        include((two_factor_urls.urlpatterns[0], "two_factor"), namespace="two_factor"),
    ),
    path("api/v1/", include("accounts.urls")),
    path("api/v1/", include("workshop.urls")),
    path("api/v1/", include("engagement.urls")),
    path("api/v1/", include("crm.urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("healthz/", lambda request: JsonResponse({"status": "ok"}), name="healthz"),
]
