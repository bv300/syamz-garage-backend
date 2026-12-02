from django.urls import include, path
from rest_framework.routers import DefaultRouter

from engagement.views import (
    CustomerFeedbackView,
    CustomerOfferViewSet,
    CustomerReferralView,
    CustomerRewardsView,
    CustomerSupportView,
    PublicOfferViewSet,
    StaffSupportTicketViewSet,
    StaffOfferViewSet,
    StaffRewardCustomerListView,
    StaffLoyaltyAdjustmentView,
)

router = DefaultRouter()
router.register("offers", PublicOfferViewSet, basename="public-offer")
router.register("me/offers", CustomerOfferViewSet, basename="customer-offer")
router.register("admin/support", StaffSupportTicketViewSet, basename="staff-support-ticket")
router.register("admin/offers", StaffOfferViewSet, basename="staff-offer")

urlpatterns = [
    path("admin/rewards/customers/", StaffRewardCustomerListView.as_view(), name="staff-reward-customers"),
    path("admin/rewards/customers/<int:customer_id>/loyalty-adjustments/", StaffLoyaltyAdjustmentView.as_view(), name="staff-loyalty-adjustment"),
    path("me/rewards/", CustomerRewardsView.as_view(), name="customer-rewards"),
    path("me/referrals/", CustomerReferralView.as_view(), name="customer-referrals"),
    path("me/support/", CustomerSupportView.as_view(), name="customer-support"),
    path("me/feedback/", CustomerFeedbackView.as_view(), name="customer-feedback"),
    path("", include(router.urls)),
]
