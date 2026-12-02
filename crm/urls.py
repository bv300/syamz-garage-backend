from django.urls import include, path
from rest_framework.routers import DefaultRouter

from crm.views import CustomerNotificationViewSet, StaffCampaignViewSet, StaffLeadViewSet


router = DefaultRouter()
router.register("admin/leads", StaffLeadViewSet, basename="staff-lead")
router.register("admin/campaigns", StaffCampaignViewSet, basename="staff-campaign")
router.register("me/notifications", CustomerNotificationViewSet, basename="customer-notification")

urlpatterns = [path("", include(router.urls))]
