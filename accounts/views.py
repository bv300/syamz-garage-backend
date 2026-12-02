import hashlib
from datetime import timedelta

from django.core.cache import cache
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Exists, OuterRef
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import filters, generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.views import TokenObtainPairView

from accounts.permissions import IsCustomerManager, IsGarageCustomer, IsGarageOwner
from accounts.models import CustomerProfile, User
from accounts.serializers import (
    CurrentUserSerializer,
    CustomerProfileSerializer,
    CustomerRegistrationSerializer,
    StaffAwareTokenObtainPairSerializer,
    StaffCustomerSerializer,
    TokenSessionSerializer,
)
from api.pagination import DefaultPagination
from crm.models import AuditLog

REFRESH_COOKIE = "syamz_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth/"


def set_refresh_cookie(response, token):
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=int(jwt_settings.REFRESH_TOKEN_LIFETIME.total_seconds()),
        httponly=True,
        secure=not settings.DEBUG,
        samesite="Lax",
        path=REFRESH_COOKIE_PATH,
    )


@ensure_csrf_cookie
def csrf_cookie(request):
    return JsonResponse({"csrfToken": get_token(request)})


class CustomerRegistrationView(generics.CreateAPIView):
    serializer_class = CustomerRegistrationSerializer
    permission_classes = (AllowAny,)
    authentication_classes = ()
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "registration"


@method_decorator(csrf_protect, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class CookieTokenObtainPairView(TokenObtainPairView):
    serializer_class = StaffAwareTokenObtainPairSerializer
    permission_classes = (AllowAny,)
    authentication_classes = ()
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "auth_login"

    def post(self, request, *args, **kwargs):
        payload = request.data
        email = str(payload.get("email", "") if hasattr(payload, "get") else "").strip().lower()
        source_ip = ScopedRateThrottle().get_ident(request) or "unknown"
        key_digest = hashlib.sha256(f"{email}|{source_ip}".encode("utf-8")).hexdigest()
        failure_key = f"syamz:auth-fail:{key_digest}"
        if cache.get(failure_key, 0) >= 5:
            return Response(
                {"detail": "Too many sign-in attempts. Try again in 15 minutes."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        response = super().post(request, *args, **kwargs)
        if response.status_code == status.HTTP_200_OK and "refresh" in response.data:
            set_refresh_cookie(response, response.data.pop("refresh"))
            response["Cache-Control"] = "no-store"
            cache.delete(failure_key)
        elif response.status_code == status.HTTP_401_UNAUTHORIZED:
            if not cache.add(failure_key, 1, timeout=int(timedelta(minutes=15).total_seconds())):
                try:
                    cache.incr(failure_key)
                except ValueError:
                    cache.add(failure_key, 1, timeout=int(timedelta(minutes=15).total_seconds()))
        return response


@method_decorator(csrf_protect, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class CookieTokenRefreshView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "auth_login"

    def post(self, request):
        refresh = request.COOKIES.get(REFRESH_COOKIE)
        if not refresh:
            return Response({"detail": "Refresh session is unavailable."}, status=status.HTTP_401_UNAUTHORIZED)
        serializer = TokenRefreshSerializer(data={"refresh": refresh})
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        rotated_refresh = data.pop("refresh", None)
        response = Response(data, status=status.HTTP_200_OK)
        if rotated_refresh:
            set_refresh_cookie(response, rotated_refresh)
        response["Cache-Control"] = "no-store"
        return response


@method_decorator(csrf_protect, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class CookieLogoutView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "auth_login"

    def post(self, request):
        refresh = request.COOKIES.get(REFRESH_COOKIE)
        if refresh:
            try:
                RefreshToken(refresh).blacklist()
            except TokenError:
                pass
        response = Response(status=status.HTTP_204_NO_CONTENT)
        response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, samesite="Lax")
        response["Cache-Control"] = "no-store"
        return response


class CurrentUserView(APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        return Response(CurrentUserSerializer(request.user).data)


@method_decorator(never_cache, name="dispatch")
class CustomerProfileView(APIView):
    permission_classes = (IsGarageCustomer,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "profile"

    def get_profile(self, request):
        profile, _ = CustomerProfile.objects.get_or_create(user=request.user)
        return profile

    def get(self, request):
        return Response(CustomerProfileSerializer(self.get_profile(request)).data)

    def patch(self, request):
        serializer = CustomerProfileSerializer(self.get_profile(request), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            serializer.save()
            AuditLog.objects.create(
                actor=request.user,
                action="customer.profile.updated",
                resource_type="customer_profile",
                resource_id=str(request.user.pk),
                summary="Customer updated contact or communication preferences.",
                source_ip=request.META.get("REMOTE_ADDR"),
            )
        return Response(serializer.data)


class StaffCustomerListView(generics.ListAPIView):
    serializer_class = StaffCustomerSerializer
    permission_classes = (IsCustomerManager,)
    pagination_class = DefaultPagination
    filter_backends = (filters.SearchFilter, filters.OrderingFilter)
    search_fields = ("email", "first_name", "last_name", "phone_number")
    ordering_fields = ("date_joined", "email")
    ordering = ("-date_joined",)

    def get_queryset(self):
        return User.objects.filter(role=User.Role.CUSTOMER).annotate(
            vehicle_count=Count("vehicles", distinct=True),
            appointment_count=Count("appointments", distinct=True),
        )


@method_decorator(never_cache, name="dispatch")
class TokenSessionListView(generics.ListAPIView):
    serializer_class = TokenSessionSerializer
    permission_classes = (IsGarageOwner,)
    pagination_class = DefaultPagination

    def get_queryset(self):
        blacklisted = BlacklistedToken.objects.filter(token_id=OuterRef("pk"))
        queryset = OutstandingToken.objects.select_related("user").annotate(
            is_blacklisted=Exists(blacklisted)
        ).order_by("-created_at", "-id")
        state = self.request.query_params.get("state")
        if state == "blacklisted":
            queryset = queryset.filter(is_blacklisted=True)
        elif state == "outstanding":
            queryset = queryset.filter(is_blacklisted=False, expires_at__gt=timezone.now())
        return queryset


@method_decorator(never_cache, name="dispatch")
class TokenSessionRevokeView(APIView):
    permission_classes = (IsGarageOwner,)

    def post(self, request, pk):
        try:
            token = OutstandingToken.objects.select_related("user").get(pk=pk)
        except OutstandingToken.DoesNotExist:
            return Response({"detail": "Session not found."}, status=status.HTTP_404_NOT_FOUND)

        _, created = BlacklistedToken.objects.get_or_create(token=token)
        if created:
            AuditLog.objects.create(
                actor=request.user,
                action="refresh_token.blacklist",
                resource_type="OutstandingToken",
                resource_id=str(token.pk),
                summary=f"Refresh session revoked for {token.user.email if token.user_id else 'deleted user'}.",
                source_ip=request.META.get("REMOTE_ADDR"),
            )
        return Response({"state": "blacklisted"}, status=status.HTTP_200_OK)


class HealthView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()
    throttle_classes = ()

    def get(self, request):
        return Response({"status": "ok", "service": "syamz-garage-api"})
