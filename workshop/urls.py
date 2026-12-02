from django.urls import include, path
from rest_framework.routers import DefaultRouter

from workshop.views import (
    AppointmentViewSet,
    CustomerEstimateViewSet,
    CustomerInvoiceViewSet,
    JobCardViewSet,
    JobEstimateSendView,
    JobEstimateView,
    JobInvoiceIssueView,
    JobInvoiceView,
    ServiceCategoryViewSet,
    ServiceViewSet,
    StaffDashboardView,
    StaffReportsView,
    VehicleViewSet,
)
from workshop.inventory_views import (
    InventoryAdjustmentViewSet,
    InventoryPartViewSet,
    PartStockAdjustmentView,
    PurchaseOrderViewSet,
    SupplierViewSet,
)

router = DefaultRouter()
router.register("service-categories", ServiceCategoryViewSet, basename="service-category")
router.register("services", ServiceViewSet, basename="service")
router.register("me/vehicles", VehicleViewSet, basename="vehicle")
router.register("me/appointments", AppointmentViewSet, basename="appointment")
router.register("me/estimates", CustomerEstimateViewSet, basename="customer-estimate")
router.register("me/invoices", CustomerInvoiceViewSet, basename="customer-invoice")
router.register("jobs", JobCardViewSet, basename="job")
router.register("admin/inventory/parts", InventoryPartViewSet, basename="inventory-part")
router.register("admin/inventory/suppliers", SupplierViewSet, basename="inventory-supplier")
router.register("admin/inventory/adjustments", InventoryAdjustmentViewSet, basename="inventory-adjustment")
router.register("admin/inventory/purchase-orders", PurchaseOrderViewSet, basename="purchase-order")

urlpatterns = [
    path("jobs/<int:job_card_id>/estimate/send/", JobEstimateSendView.as_view(), name="job-estimate-send"),
    path("jobs/<int:job_card_id>/estimate/", JobEstimateView.as_view(), name="job-estimate"),
    path("jobs/<int:job_card_id>/invoice/issue/", JobInvoiceIssueView.as_view(), name="job-invoice-issue"),
    path("jobs/<int:job_card_id>/invoice/", JobInvoiceView.as_view(), name="job-invoice"),
    path("jobs/<int:job_card_id>/invoice/payments/", JobInvoiceView.as_view(), name="job-invoice-payment"),
    path("", include(router.urls)),
    path("admin/dashboard/", StaffDashboardView.as_view(), name="staff-dashboard"),
    path("admin/reports/", StaffReportsView.as_view(), name="staff-reports"),
    path("admin/inventory/parts/<int:part_id>/adjustments/", PartStockAdjustmentView.as_view(), name="inventory-stock-adjustment"),
]
