import uuid

from django.db import IntegrityError, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.permissions import IsInventoryManager
from api.pagination import DefaultPagination
from crm.models import AuditLog
from workshop.models import InventoryAdjustment, Part, PurchaseOrder, Supplier
from workshop.serializers import (
    InventoryAdjustmentCreateSerializer,
    InventoryAdjustmentSerializer,
    PartSerializer,
    PurchaseOrderCreateSerializer,
    PurchaseOrderSerializer,
    SupplierSerializer,
)


class InventoryConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "This idempotency key was already used for a different stock change."
    default_code = "idempotency_conflict"


def write_audit(request, action_name, resource_type, resource_id, summary):
    AuditLog.objects.create(
        actor=request.user,
        action=action_name,
        resource_type=resource_type,
        resource_id=str(resource_id),
        summary=summary,
        source_ip=request.META.get("REMOTE_ADDR"),
    )


def stock_adjustment_response(adjustment, response_status=status.HTTP_200_OK):
    return Response(
        {
            "adjustment": InventoryAdjustmentSerializer(adjustment).data,
            "stock_quantity": adjustment.stock_quantity_after,
        },
        status=response_status,
    )


@method_decorator(never_cache, name="dispatch")
class InventoryPartViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = PartSerializer
    permission_classes = (IsInventoryManager,)
    pagination_class = DefaultPagination
    filter_backends = (SearchFilter, OrderingFilter)
    search_fields = ("sku", "name", "compatible_vehicles")
    ordering_fields = ("name", "sku", "stock_quantity", "updated_at")
    ordering = ("name", "id")
    http_method_names = ("get", "post", "patch", "head", "options")
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "inventory"

    def get_queryset(self):
        queryset = Part.objects.all()
        active = self.request.query_params.get("active")
        if active in {"true", "false"}:
            queryset = queryset.filter(is_active=(active == "true"))
        if self.request.query_params.get("low_stock") == "true":
            queryset = queryset.filter(stock_quantity__lte=F("reorder_level"))
        return queryset


@method_decorator(never_cache, name="dispatch")
class SupplierViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = SupplierSerializer
    permission_classes = (IsInventoryManager,)
    pagination_class = DefaultPagination
    filter_backends = (SearchFilter, OrderingFilter)
    search_fields = ("name", "contact_email", "contact_phone")
    ordering_fields = ("name", "created_at")
    ordering = ("name", "id")
    http_method_names = ("get", "post", "patch", "head", "options")
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "inventory"

    def get_queryset(self):
        queryset = Supplier.objects.all()
        active = self.request.query_params.get("active")
        if active in {"true", "false"}:
            queryset = queryset.filter(is_active=(active == "true"))
        return queryset


@method_decorator(never_cache, name="dispatch")
class InventoryAdjustmentViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = InventoryAdjustmentSerializer
    permission_classes = (IsInventoryManager,)
    pagination_class = DefaultPagination
    filter_backends = (OrderingFilter,)
    ordering_fields = ("created_at", "part__sku")
    ordering = ("-created_at", "-id")
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "inventory"

    def get_queryset(self):
        queryset = InventoryAdjustment.objects.select_related("part", "purchase_order", "created_by")
        part_id = self.request.query_params.get("part")
        if part_id:
            if not part_id.isdecimal() or int(part_id) < 1:
                raise ValidationError({"part": "Use a positive inventory part ID."})
            queryset = queryset.filter(part_id=part_id)
        return queryset


@method_decorator(never_cache, name="dispatch")
class PartStockAdjustmentView(APIView):
    permission_classes = (IsInventoryManager,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "inventory"

    def post(self, request, part_id):
        serializer = InventoryAdjustmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        key = values["idempotency_key"]

        existing = InventoryAdjustment.objects.filter(idempotency_key=key).first()
        if existing:
            if (existing.part_id, existing.quantity_delta, existing.reason) != (
                part_id, values["quantity_delta"], values["reason"]
            ):
                raise InventoryConflict()
            return stock_adjustment_response(existing)

        try:
            with transaction.atomic():
                part = get_object_or_404(Part.objects.select_for_update(), pk=part_id)
                next_quantity = part.stock_quantity + values["quantity_delta"]
                if next_quantity < 0:
                    raise ValidationError({"quantity_delta": "Stock cannot fall below zero."})
                part.stock_quantity = next_quantity
                part.save(update_fields=("stock_quantity", "updated_at"))
                adjustment = InventoryAdjustment.objects.create(
                    part=part,
                    quantity_delta=values["quantity_delta"],
                    stock_quantity_after=next_quantity,
                    reason=values["reason"],
                    idempotency_key=key,
                    created_by=request.user,
                )
                write_audit(
                    request,
                    "inventory.stock.adjusted",
                    "part",
                    part.pk,
                    f"Stock changed by {values['quantity_delta']} for SKU {part.sku}.",
                )
        except IntegrityError:
            existing = InventoryAdjustment.objects.filter(idempotency_key=key).first()
            if not existing:
                raise
            if (existing.part_id, existing.quantity_delta, existing.reason) != (
                part_id, values["quantity_delta"], values["reason"]
            ):
                raise InventoryConflict()
            return stock_adjustment_response(existing)

        return stock_adjustment_response(adjustment, status.HTTP_201_CREATED)


@method_decorator(never_cache, name="dispatch")
class PurchaseOrderViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = (IsInventoryManager,)
    pagination_class = DefaultPagination
    filter_backends = (OrderingFilter,)
    ordering_fields = ("created_at", "expected_at", "ordered_at", "status")
    ordering = ("-created_at", "-id")
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "inventory"

    def get_queryset(self):
        queryset = PurchaseOrder.objects.select_related("supplier", "created_by").prefetch_related("items__part")
        order_status = self.request.query_params.get("status")
        if order_status:
            queryset = queryset.filter(status=order_status)
        return queryset

    def get_serializer_class(self):
        if self.action == "create":
            return PurchaseOrderCreateSerializer
        return PurchaseOrderSerializer

    def perform_create(self, serializer):
        with transaction.atomic():
            order = serializer.save()
            write_audit(self.request, "inventory.purchase_order.created", "purchase_order", order.pk, "Draft purchase order created.")

    def create(self, request, *args, **kwargs):
        input_serializer = self.get_serializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        self.perform_create(input_serializer)
        order = self.get_queryset().get(pk=input_serializer.instance.pk)
        return Response(PurchaseOrderSerializer(order).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=("post",))
    def order(self, request, pk=None):
        with transaction.atomic():
            order = get_object_or_404(PurchaseOrder.objects.select_for_update(), pk=pk)
            if order.status == PurchaseOrder.Status.ORDERED:
                return Response(PurchaseOrderSerializer(self.get_queryset().get(pk=order.pk)).data)
            if order.status != PurchaseOrder.Status.DRAFT or not order.items.exists():
                raise ValidationError({"status": "Only a non-empty draft purchase order can be ordered."})
            order.status = PurchaseOrder.Status.ORDERED
            order.ordered_at = timezone.now()
            order.save(update_fields=("status", "ordered_at"))
            write_audit(request, "inventory.purchase_order.ordered", "purchase_order", order.pk, "Purchase order marked as ordered.")
        return Response(PurchaseOrderSerializer(self.get_queryset().get(pk=order.pk)).data)

    @action(detail=True, methods=("post",))
    def receive(self, request, pk=None):
        with transaction.atomic():
            order = get_object_or_404(PurchaseOrder.objects.select_for_update(), pk=pk)
            if order.status == PurchaseOrder.Status.RECEIVED:
                return Response(PurchaseOrderSerializer(self.get_queryset().get(pk=order.pk)).data)
            if order.status != PurchaseOrder.Status.ORDERED:
                raise ValidationError({"status": "Only an ordered purchase order can be received."})

            lines = list(order.items.order_by("part_id", "id"))
            parts = {
                part.pk: part
                for part in Part.objects.select_for_update().filter(pk__in=[line.part_id for line in lines]).order_by("pk")
            }
            for line in lines:
                part = parts[line.part_id]
                part.stock_quantity += line.quantity
                part.save(update_fields=("stock_quantity", "updated_at"))
                InventoryAdjustment.objects.create(
                    part=part,
                    purchase_order=order,
                    quantity_delta=line.quantity,
                    stock_quantity_after=part.stock_quantity,
                    reason=f"Received purchase order {order.pk}.",
                    idempotency_key=uuid.uuid5(uuid.NAMESPACE_URL, f"syamz:purchase-order:{order.pk}:line:{line.pk}"),
                    created_by=request.user,
                )
            order.status = PurchaseOrder.Status.RECEIVED
            order.save(update_fields=("status",))
            write_audit(request, "inventory.purchase_order.received", "purchase_order", order.pk, "Purchase order received and stock increased.")
        return Response(PurchaseOrderSerializer(self.get_queryset().get(pk=order.pk)).data)

    @action(detail=True, methods=("post",))
    def cancel(self, request, pk=None):
        with transaction.atomic():
            order = get_object_or_404(PurchaseOrder.objects.select_for_update(), pk=pk)
            if order.status == PurchaseOrder.Status.CANCELLED:
                return Response(PurchaseOrderSerializer(self.get_queryset().get(pk=order.pk)).data)
            if order.status not in {PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.ORDERED}:
                raise ValidationError({"status": "Received stock cannot be cancelled; record a separate stock adjustment."})
            order.status = PurchaseOrder.Status.CANCELLED
            order.save(update_fields=("status",))
            write_audit(request, "inventory.purchase_order.cancelled", "purchase_order", order.pk, "Purchase order cancelled.")
        return Response(PurchaseOrderSerializer(self.get_queryset().get(pk=order.pk)).data)
