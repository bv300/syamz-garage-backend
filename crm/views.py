from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from accounts.models import User
from accounts.permissions import IsEngagementManager, IsGarageCustomer, IsLeadManager
from api.pagination import DefaultPagination
from crm.models import AuditLog, Campaign, Lead, Notification
from crm.serializers import CampaignSerializer, CustomerNotificationSerializer, LeadAssigneeSerializer, LeadSerializer


@method_decorator(never_cache, name="dispatch")
class StaffLeadViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = LeadSerializer
    permission_classes = (IsLeadManager,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "crm_write"
    http_method_names = ("get", "post", "patch", "head", "options")

    def get_queryset(self):
        queryset = Lead.objects.select_related("assigned_to").order_by("-created_at", "-id")
        stage = self.request.query_params.get("stage")
        search = self.request.query_params.get("search", "").strip()
        if len(search) > 100:
            raise ValidationError({"search": "Search text must be 100 characters or fewer."})
        if stage:
            queryset = queryset.filter(stage=stage)
        if search:
            queryset = queryset.filter(Q(name__icontains=search) | Q(email__icontains=search) | Q(phone__icontains=search))
        return queryset

    @action(detail=False, methods=("get",), url_path="assignees")
    def assignees(self, request):
        staff = User.objects.filter(
            is_active=True,
            role__in=("owner", "advisor", "store_manager", "marketing_manager"),
        ).order_by("first_name", "last_name", "email")
        return Response(LeadAssigneeSerializer(staff, many=True).data)

    def perform_create(self, serializer):
        with transaction.atomic():
            lead = serializer.save()
            AuditLog.objects.create(
                actor=self.request.user,
                action="crm.lead.created",
                resource_type="lead",
                resource_id=str(lead.pk),
                summary="Lead created.",
                source_ip=self.request.META.get("REMOTE_ADDR"),
            )

    def perform_update(self, serializer):
        previous = serializer.instance
        fields = ("name", "email", "phone", "source", "stage", "assigned_to_id", "follow_up_at", "lost_reason")
        before = {field: getattr(previous, field) for field in fields}
        with transaction.atomic():
            lead = serializer.save()
            changed = [field for field in fields if getattr(lead, field) != before[field]]
            if changed:
                AuditLog.objects.create(
                    actor=self.request.user,
                    action="crm.lead.updated",
                    resource_type="lead",
                    resource_id=str(lead.pk),
                    summary="Lead updated: " + ", ".join(changed) + ".",
                    source_ip=self.request.META.get("REMOTE_ADDR"),
                )


@method_decorator(never_cache, name="dispatch")
class StaffCampaignViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = CampaignSerializer
    permission_classes = (IsEngagementManager,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "crm_write"
    http_method_names = ("get", "post", "patch", "head", "options")

    def get_queryset(self):
        return Campaign.objects.select_related("created_by").order_by("-created_at", "-id")

    def perform_create(self, serializer):
        with transaction.atomic():
            campaign = serializer.save(created_by=self.request.user)
            AuditLog.objects.create(
                actor=self.request.user,
                action="crm.campaign.created",
                resource_type="campaign",
                resource_id=str(campaign.pk),
                summary="Campaign plan created. Delivery is not configured.",
                source_ip=self.request.META.get("REMOTE_ADDR"),
            )

    def perform_update(self, serializer):
        old = serializer.instance
        fields = ("name", "channel", "segment", "starts_at", "is_active")
        before = {field: getattr(old, field) for field in fields}
        with transaction.atomic():
            campaign = serializer.save()
            changed = [field for field in fields if getattr(campaign, field) != before[field]]
            if changed:
                AuditLog.objects.create(
                    actor=self.request.user,
                    action="crm.campaign.updated",
                    resource_type="campaign",
                    resource_id=str(campaign.pk),
                    summary="Campaign plan updated: " + ", ".join(changed) + ".",
                    source_ip=self.request.META.get("REMOTE_ADDR"),
                )


@method_decorator(never_cache, name="dispatch")
class CustomerNotificationViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = CustomerNotificationSerializer
    permission_classes = (IsGarageCustomer,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "notifications"
    http_method_names = ("get", "post", "head", "options")

    def get_queryset(self):
        return Notification.objects.filter(
            recipient_id=self.request.user.pk,
            channel=Notification.Channel.IN_APP,
        ).order_by("-created_at", "-id")

    @action(detail=True, methods=("post",), url_path="read")
    def mark_read(self, request, pk=None):
        with transaction.atomic():
            notification = self.get_queryset().select_for_update().filter(pk=pk).first()
            if notification is None:
                raise NotFound("Notification not found.")
            if notification.read_at is None:
                notification.read_at = timezone.now()
                notification.save(update_fields=("read_at",))
        return Response(CustomerNotificationSerializer(notification).data)

    @action(detail=False, methods=("post",), url_path="read-all")
    def mark_all_read(self, request):
        now = timezone.now()
        updated = self.get_queryset().filter(read_at__isnull=True).update(read_at=now)
        return Response({"updated": updated}, status=status.HTTP_200_OK)
