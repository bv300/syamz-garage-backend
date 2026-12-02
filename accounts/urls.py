from django.urls import path

from accounts.privacy import CustomerDataExportView, CustomerDeletionRequestListCreateView
from accounts.views import (
    CookieLogoutView,
    CookieTokenObtainPairView,
    CookieTokenRefreshView,
    CurrentUserView,
    CustomerProfileView,
    CustomerRegistrationView,
    HealthView,
    StaffCustomerListView,
    TokenSessionListView,
    TokenSessionRevokeView,
    csrf_cookie,
)

urlpatterns = [
    path("health/", HealthView.as_view(), name="api-health"),
    path("auth/csrf/", csrf_cookie, name="auth-csrf"),
    path("auth/register/", CustomerRegistrationView.as_view(), name="auth-register"),
    path("auth/token/", CookieTokenObtainPairView.as_view(), name="auth-token"),
    path("auth/refresh/", CookieTokenRefreshView.as_view(), name="auth-refresh"),
    path("auth/logout/", CookieLogoutView.as_view(), name="auth-logout"),
    path("auth/me/", CurrentUserView.as_view(), name="auth-me"),
    path("me/profile/", CustomerProfileView.as_view(), name="customer-profile"),
    path("me/data-export/", CustomerDataExportView.as_view(), name="customer-data-export"),
    path(
        "me/deletion-requests/",
        CustomerDeletionRequestListCreateView.as_view(),
        name="customer-data-deletion-requests",
    ),
    path("admin/customers/", StaffCustomerListView.as_view(), name="staff-customer-list"),
    path("admin/security/tokens/", TokenSessionListView.as_view(), name="security-token-list"),
    path(
        "admin/security/tokens/<int:pk>/revoke/",
        TokenSessionRevokeView.as_view(),
        name="security-token-revoke",
    ),
]
