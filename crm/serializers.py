from rest_framework import serializers

from accounts.models import User
from crm.models import Campaign, Lead, Notification


class LeadSerializer(serializers.ModelSerializer):
    assigned_to_name = serializers.SerializerMethodField()

    assigned_to = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(
            is_active=True,
            role__in=("owner", "advisor", "store_manager", "marketing_manager"),
        ),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Lead
        fields = (
            "id", "name", "email", "phone", "source", "stage", "assigned_to", "assigned_to_name",
            "follow_up_at", "lost_reason", "created_at",
        )
        read_only_fields = ("id", "assigned_to_name", "created_at")

    def get_assigned_to_name(self, obj):
        if not obj.assigned_to_id:
            return None
        return obj.assigned_to.get_full_name() or obj.assigned_to.email

    def validate(self, attrs):
        email = attrs.get("email", getattr(self.instance, "email", ""))
        phone = attrs.get("phone", getattr(self.instance, "phone", ""))
        if not email and not phone:
            raise serializers.ValidationError("Add an email address or phone number so staff can contact this lead.")
        stage = attrs.get("stage", getattr(self.instance, "stage", Lead.Stage.NEW))
        lost_reason = attrs.get("lost_reason", getattr(self.instance, "lost_reason", ""))
        if stage == Lead.Stage.LOST and not lost_reason.strip():
            raise serializers.ValidationError({"lost_reason": "Add a reason when marking a lead as lost."})
        return attrs


class CampaignSerializer(serializers.ModelSerializer):
    class Meta:
        model = Campaign
        fields = ("id", "name", "channel", "segment", "starts_at", "is_active", "created_at")
        read_only_fields = ("id", "created_at")


class CustomerNotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = (
            "id",
            "event",
            "title",
            "message",
            "resource_type",
            "resource_id",
            "created_at",
            "read_at",
        )
        read_only_fields = fields


class LeadAssigneeSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "full_name", "email", "role")
        read_only_fields = fields

    def get_full_name(self, obj):
        return obj.get_full_name() or obj.email
