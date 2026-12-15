from rest_framework import serializers

from apps.employees.models import Employee
from apps.performance.models import DevelopmentRecommendation
from apps.training.models import (
    TrainingApprovalEvent, TrainingCertificate, TrainingCourse, TrainingEnrollment,
    TrainingNotification, TrainingReminderPolicy,
)


class TenantSerializer(serializers.ModelSerializer):
    class Meta:
        fields = "__all__"
        read_only_fields = ("id", "organization", "created_at", "updated_at")

    def validate(self, attrs):
        request = self.context.get("request")
        organization = getattr(request, "organization", None)
        for value in attrs.values():
            if hasattr(value, "organization_id") and organization and value.organization_id != organization.pk:
                raise serializers.ValidationError("Related records must belong to this organization.")
        return attrs


class TrainingCourseSerializer(TenantSerializer):
    class Meta(TenantSerializer.Meta):
        model = TrainingCourse
        fields = "__all__"
        read_only_fields = TenantSerializer.Meta.read_only_fields

    def validate(self, attrs):
        attrs = super().validate(attrs)
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        duration = attrs.get("duration_hours", getattr(self.instance, "duration_hours", 0))
        status = attrs.get("status", getattr(self.instance, "status", TrainingCourse.Status.DRAFT))
        prior_status = getattr(self.instance, "status", None)
        transitions = {
            TrainingCourse.Status.DRAFT: {TrainingCourse.Status.DRAFT, TrainingCourse.Status.PUBLISHED, TrainingCourse.Status.ARCHIVED},
            TrainingCourse.Status.PUBLISHED: {TrainingCourse.Status.PUBLISHED, TrainingCourse.Status.ARCHIVED},
            TrainingCourse.Status.ARCHIVED: {TrainingCourse.Status.ARCHIVED},
        }
        if prior_status and status not in transitions[prior_status]:
            raise serializers.ValidationError({"status": "Course status cannot move backwards."})
        if start and end and end < start:
            raise serializers.ValidationError({"end_date": "End date must be on or after start date."})
        if duration < 0:
            raise serializers.ValidationError({"duration_hours": "Duration cannot be negative."})
        return attrs


class TrainingEnrollmentSerializer(TenantSerializer):
    employee_name = serializers.SerializerMethodField()
    course_title = serializers.CharField(source="course.title", read_only=True)
    is_self = serializers.SerializerMethodField()

    class Meta(TenantSerializer.Meta):
        model = TrainingEnrollment
        fields = "__all__"
        read_only_fields = TenantSerializer.Meta.read_only_fields + (
            "requested_by", "approved_by", "requested_at", "approved_at", "completed_at",
            "status", "progress",
        )

    def get_employee_name(self, obj):
        return str(obj.employee)

    def get_is_self(self, obj):
        request = self.context.get("request")
        return bool(request and obj.employee.user_id == request.user.pk)

    def validate_employee(self, value):
        request = self.context.get("request")
        if request and value.organization_id != request.organization.pk:
            raise serializers.ValidationError("Employee must belong to this organization.")
        return value

    def validate_recommended_source(self, value):
        if value and value.status != DevelopmentRecommendation.Status.APPROVED:
            raise serializers.ValidationError("Only approved development recommendations can create enrollments.")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        employee = attrs.get("employee")
        source = attrs.get("recommended_source")
        if source and employee and source.employee_id != employee.pk:
            raise serializers.ValidationError({"recommended_source": "Recommendation must belong to the enrolled employee."})
        if self.instance is not None:
            for field in ("course", "employee", "recommended_source"):
                if field in attrs and getattr(self.instance, f"{field}_id") != getattr(attrs[field], "pk", None):
                    raise serializers.ValidationError({field: "Enrollment associations cannot be changed after creation."})
        return attrs


class TrainingCertificateSerializer(TenantSerializer):
    course_title = serializers.CharField(source="enrollment.course.title", read_only=True)

    class Meta(TenantSerializer.Meta):
        model = TrainingCertificate
        fields = "__all__"
        read_only_fields = TenantSerializer.Meta.read_only_fields + ("id",)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        enrollment = attrs.get("enrollment")
        if enrollment and (
            enrollment.status != TrainingEnrollment.Status.COMPLETED or enrollment.progress != 100
        ):
            raise serializers.ValidationError({"enrollment": "Certificates require 100% completion."})
        issued = attrs.get("issued_on")
        expires = attrs.get("expires_on")
        if issued and expires and expires < issued:
            raise serializers.ValidationError({"expires_on": "Expiry date cannot precede the issue date."})
        return attrs


class TrainingApprovalEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrainingApprovalEvent
        fields = "__all__"
        read_only_fields = ("id", "organization", "created_at", "updated_at", "enrollment", "actor", "decision", "comment", "acted_at")


class TrainingNotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrainingNotification
        fields = "__all__"
        read_only_fields = ("id", "organization", "created_at", "updated_at", "recipient", "enrollment", "kind", "message", "dedupe_key", "read_at")


class TrainingReminderPolicySerializer(serializers.ModelSerializer):
    class Meta:
        model = TrainingReminderPolicy
        fields = "__all__"
        read_only_fields = ("id", "organization", "created_at", "updated_at")

    def validate_reminder_days(self, values):
        if not isinstance(values, list) or any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > 365
            for value in values
        ) or len(values) != len(set(values)):
            raise serializers.ValidationError("Use unique integer day offsets from 0 to 365.")
        return sorted(values, reverse=True)
