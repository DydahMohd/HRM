from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.utils import timezone
from rest_framework import filters
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet

from apps.accounts.models import Membership
from apps.audit.services import record_audit_event
from apps.core.permissions import IsOrganizationMember, has_organization_permission
from apps.employees.models import Employee
from apps.performance.models import DevelopmentRecommendation
from apps.training.models import (
    TrainingApprovalEvent, TrainingCertificate, TrainingCourse, TrainingEnrollment,
    TrainingNotification, TrainingReminderPolicy,
)
from apps.training.serializers import (
    TrainingApprovalEventSerializer, TrainingCertificateSerializer, TrainingCourseSerializer,
    TrainingEnrollmentSerializer, TrainingNotificationSerializer, TrainingReminderPolicySerializer,
)
from apps.training.services import notify


def allowed(request, *codes):
    return any(has_organization_permission(request.membership, code) for code in codes)


def caller_employee(request):
    return Employee.objects.filter(organization=request.organization, user=request.user).first()


class TrainingAccess:
    def check_read(self, request):
        if not allowed(request, "training.read", "training.read.all", "training.manage"):
            raise PermissionDenied("Training read permission is required.")

    def check_manage(self, request):
        if not allowed(request, "training.manage"):
            raise PermissionDenied("Training management permission is required.")

    def employee_scope(self, request, queryset, relation="employee"):
        if allowed(request, "training.read.all", "training.manage"):
            scoped = queryset
        else:
            employee = caller_employee(request)
            if not employee:
                return queryset.none()
            scoped = queryset.filter(
                Q(**{relation: employee})
                | Q(**{f"{relation}__manager": employee})
            ).distinct()
        for parameter, lookup in (
            ("department", f"{relation}__department_id"),
            ("employee", f"{relation}_id"),
            ("manager", f"{relation}__manager_id"),
        ):
            value = request.query_params.get(parameter)
            if value:
                try:
                    value = UUID(value)
                except (ValueError, TypeError, AttributeError):
                    raise ValidationError({parameter: "Provide a valid UUID."})
                scoped = scoped.filter(**{lookup: value})
        return scoped


class TrainingViewSet(TrainingAccess, ModelViewSet):
    permission_classes = [IsAuthenticated, IsOrganizationMember]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = []
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        self.check_read(self.request)
        queryset = self.queryset.filter(organization=self.request.organization)
        if self.queryset.model is TrainingCourse and not allowed(self.request, "training.manage", "training.read.all"):
            queryset = queryset.filter(status=TrainingCourse.Status.PUBLISHED)
        elif self.queryset.model is TrainingEnrollment:
            queryset = self.employee_scope(self.request, queryset)
        elif self.queryset.model is TrainingCertificate:
            queryset = self.employee_scope(self.request, queryset, "enrollment__employee")
        return queryset

    def perform_update(self, serializer):
        self.check_manage(self.request)
        previous_status = getattr(serializer.instance, "status", None)
        instance = serializer.save()
        record_audit_event(
            request=self.request, action="update", entity_type=instance._meta.label,
            object_id=instance.pk, metadata={"previous_status": previous_status, "status": instance.status},
        )


class TrainingCourseViewSet(TrainingViewSet):
    queryset = TrainingCourse.objects.order_by("title")
    serializer_class = TrainingCourseSerializer
    search_fields = ["title", "code", "category", "provider"]

    def perform_create(self, serializer):
        self.check_manage(self.request)
        instance = serializer.save(organization=self.request.organization)
        record_audit_event(
            request=self.request, action="create", entity_type=instance._meta.label,
            object_id=instance.pk, metadata={"code": instance.code, "status": instance.status},
        )

    def create(self, request, *args, **kwargs):
        self.check_manage(request)
        try:
            with transaction.atomic():
                return super().create(request, *args, **kwargs)
        except IntegrityError:
            raise ValidationError({"code": "A course with this code already exists in this organization."})

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        self.check_manage(request)
        course = self.get_object()
        if course.status == TrainingCourse.Status.ARCHIVED:
            raise ValidationError({"status": "Course is already archived."})
        course.status = TrainingCourse.Status.ARCHIVED
        course.save(update_fields=["status", "updated_at"])
        record_audit_event(
            request=request, action="archive", entity_type=course._meta.label,
            object_id=course.pk, metadata={"status": course.status},
        )
        return Response(self.get_serializer(course).data)


class TrainingEnrollmentViewSet(TrainingViewSet):
    queryset = TrainingEnrollment.objects.select_related("course", "employee", "recommended_source").order_by("-requested_at")
    serializer_class = TrainingEnrollmentSerializer
    search_fields = ["course__title", "employee__first_name", "employee__last_name"]
    http_method_names = ["get", "post", "head", "options"]

    @action(detail=False, methods=["post"], url_path="create-self")
    def create_self(self, request):
        self.check_read(request)
        employee = caller_employee(request)
        if employee is None:
            raise ValidationError({"employee": "No employee profile is linked to this account."})
        payload = request.data.copy()
        payload["employee"] = str(employee.pk)
        serializer = self.get_serializer(data=payload)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                self.perform_create(serializer)
        except IntegrityError:
            raise ValidationError({"enrollment": "This employee already has an enrollment for that course."})
        return Response(serializer.data, status=201)

    @action(detail=False, methods=["get"], url_path="integration-feed")
    def integration_feed(self, request):
        self.check_read(request)
        rows = self.get_queryset().filter(
            recommended_source__isnull=False,
            recommended_source__status=DevelopmentRecommendation.Status.APPROVED,
        ).select_related(
            "recommended_source", "employee", "course",
        ).prefetch_related("recommended_source__competency_gaps")
        results = [{
            "enrollment_id": str(enrollment.pk),
            "employee_id": str(enrollment.employee_id),
            "course_id": str(enrollment.course_id),
            "course_code": enrollment.course.code,
            "status": enrollment.status,
            "progress": enrollment.progress,
            "due_date": enrollment.due_date.isoformat() if enrollment.due_date else None,
            "development_recommendation": {
                "id": str(enrollment.recommended_source_id),
                "title": enrollment.recommended_source.title,
                "category": enrollment.recommended_source.category,
                "required_skills": enrollment.recommended_source.required_skills,
                "recommended_subjects": enrollment.recommended_source.recommended_subjects,
                "competency_gaps": [item.name for item in enrollment.recommended_source.competency_gaps.all()],
            },
        } for enrollment in rows]
        return Response({"count": len(results), "results": results, "lms_enrollment_created": False})

    def create(self, request, *args, **kwargs):
        self.check_read(request)
        try:
            with transaction.atomic():
                return super(TrainingViewSet, self).create(request, *args, **kwargs)
        except IntegrityError:
            raise ValidationError({"enrollment": "This employee already has an enrollment for that course."})

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        me = caller_employee(self.request)
        if not allowed(self.request, "training.manage") and not (
            me and (employee.pk == me.pk or employee.manager_id == me.pk)
        ):
            raise PermissionDenied("You may only request training for yourself or a direct report.")
        try:
            course = TrainingCourse.objects.select_for_update().get(
                pk=serializer.validated_data["course"].pk,
                organization=self.request.organization,
            )
        except TrainingCourse.DoesNotExist:
            raise ValidationError({"course": "Course does not exist in this organization."})
        if course.status != TrainingCourse.Status.PUBLISHED:
            raise ValidationError({"course": "Only published courses accept enrollments."})
        occupied = course.enrollments.filter(status__in=[
            TrainingEnrollment.Status.REQUESTED, TrainingEnrollment.Status.APPROVED,
            TrainingEnrollment.Status.IN_PROGRESS,
        ]).count()
        if course.capacity is not None and occupied >= course.capacity:
            raise ValidationError({"course": "This course has reached capacity."})
        instance = serializer.save(organization=self.request.organization, requested_by=self.request.user)
        record_audit_event(request=self.request, action="create", entity_type=instance._meta.label, object_id=instance.pk)
        recipients = {self.request.user.pk}
        if employee.user_id:
            recipients.add(employee.user_id)
        for recipient in recipients:
            notify(instance.organization, recipient, "request_received", f"Enrollment requested for {course.title}.", f"enrollment:{instance.pk}:request:{recipient}", instance)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._decision(request, TrainingApprovalEvent.Decision.APPROVED)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._decision(request, TrainingApprovalEvent.Decision.REJECTED)

    @action(detail=True, methods=["post"], url_path="mark-failed")
    def mark_failed(self, request, pk=None):
        self.check_manage(request)
        reason = request.data.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError({"reason": "A reason is required to mark an enrollment failed."})
        with transaction.atomic():
            enrollment = TrainingEnrollment.objects.select_for_update().get(
                pk=self.get_object().pk, organization=request.organization,
            )
            if enrollment.status not in {TrainingEnrollment.Status.APPROVED, TrainingEnrollment.Status.IN_PROGRESS}:
                raise ValidationError({"status": "Only active enrollments can be marked failed."})
            previous_status = enrollment.status
            enrollment.status = TrainingEnrollment.Status.FAILED
            enrollment.save(update_fields=["status", "updated_at"])
            record_audit_event(
                request=request, action="enrollment_failed", entity_type=enrollment._meta.label,
                object_id=enrollment.pk, metadata={"previous_status": previous_status, "reason": reason.strip()},
            )
            return Response(self.get_serializer(enrollment).data)

    def _decision(self, request, decision):
        self.check_manage(request)
        comment = request.data.get("comment")
        if not isinstance(comment, str) or not comment.strip():
            raise ValidationError({"comment": "A decision comment is required."})
        with transaction.atomic():
            enrollment = TrainingEnrollment.objects.select_for_update().select_related("course", "employee").get(
                pk=self.get_object().pk, organization=request.organization,
            )
            if enrollment.status != TrainingEnrollment.Status.REQUESTED:
                raise ValidationError({"status": "Only requested enrollments can be approved or rejected."})
            enrollment.status = (
                TrainingEnrollment.Status.APPROVED
                if decision == TrainingApprovalEvent.Decision.APPROVED
                else TrainingEnrollment.Status.REJECTED
            )
            enrollment.approved_by = request.user if decision == TrainingApprovalEvent.Decision.APPROVED else None
            enrollment.approved_at = timezone.now() if decision == TrainingApprovalEvent.Decision.APPROVED else None
            enrollment.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
            event = TrainingApprovalEvent.objects.create(
                organization=request.organization, enrollment=enrollment, actor=request.user,
                decision=decision, comment=comment.strip(),
            )
            record_audit_event(
                request=request, action=f"enrollment_{decision}", entity_type=enrollment._meta.label,
                object_id=enrollment.pk, metadata={"decision": decision, "approval_event_id": str(event.pk)},
            )
            recipient_id = enrollment.employee.user_id
            if recipient_id:
                notify(
                    request.organization, recipient_id, f"enrollment_{decision}",
                    f"Your enrollment for {enrollment.course.title} was {decision}.",
                    f"enrollment:{enrollment.pk}:{decision}", enrollment,
                )
            return Response(self.get_serializer(enrollment).data, headers={"X-Approval-Event": str(event.pk)})

    @action(detail=True, methods=["post"], url_path="progress-update")
    def progress_update(self, request, pk=None):
        enrollment = self.get_object()
        employee = caller_employee(request)
        if not allowed(request, "training.manage") and not (employee and employee.pk == enrollment.employee_id):
            raise PermissionDenied("Only the enrolled employee or training manager may update progress.")
        raw_progress = request.data.get("progress")
        if isinstance(raw_progress, bool) or not isinstance(raw_progress, (int, str)):
            raise ValidationError({"progress": "Progress must be a whole number from 0 to 100."})
        try:
            progress = int(raw_progress)
        except (TypeError, ValueError):
            raise ValidationError({"progress": "Progress must be a whole number from 0 to 100."})
        if isinstance(raw_progress, str) and not raw_progress.isdecimal():
            raise ValidationError({"progress": "Progress must be a whole number from 0 to 100."})
        if not 0 <= progress <= 100:
            raise ValidationError({"progress": "Progress must be between 0 and 100."})
        with transaction.atomic():
            enrollment = TrainingEnrollment.objects.select_for_update().select_related("course", "employee").get(
                pk=enrollment.pk, organization=request.organization,
            )
            if enrollment.status not in {TrainingEnrollment.Status.APPROVED, TrainingEnrollment.Status.IN_PROGRESS}:
                raise ValidationError({"status": "Only approved or in-progress enrollments can change progress."})
            previous_progress = enrollment.progress
            previous_status = enrollment.status
            enrollment.progress = progress
            enrollment.status = (
                TrainingEnrollment.Status.COMPLETED if progress == 100
                else TrainingEnrollment.Status.IN_PROGRESS if progress > 0
                else TrainingEnrollment.Status.APPROVED
            )
            enrollment.completed_at = timezone.now() if progress == 100 else None
            enrollment.save(update_fields=["progress", "status", "completed_at", "updated_at"])
            record_audit_event(
                request=request, action="progress_update", entity_type=enrollment._meta.label,
                object_id=enrollment.pk,
                metadata={"previous_progress": previous_progress, "progress": progress,
                          "previous_status": previous_status, "status": enrollment.status},
            )
            if progress == 100 and enrollment.employee.user_id:
                notify(request.organization, enrollment.employee.user_id, "course_completed", f"You completed {enrollment.course.title}.", f"enrollment:{enrollment.pk}:completed", enrollment)
            return Response(self.get_serializer(enrollment).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        enrollment = self.get_object()
        employee = caller_employee(request)
        if not allowed(request, "training.manage") and not (employee and employee.pk == enrollment.employee_id):
            raise PermissionDenied("Only the enrolled employee or training manager may cancel this enrollment.")
        if enrollment.status not in {TrainingEnrollment.Status.REQUESTED, TrainingEnrollment.Status.APPROVED}:
            raise ValidationError({"status": "Only requested or approved enrollments can be cancelled."})
        previous_status = enrollment.status
        enrollment.status = TrainingEnrollment.Status.CANCELLED
        enrollment.save(update_fields=["status", "updated_at"])
        record_audit_event(
            request=request, action="cancel", entity_type=enrollment._meta.label,
            object_id=enrollment.pk, metadata={"previous_status": previous_status, "status": enrollment.status},
        )
        return Response(self.get_serializer(enrollment).data)


class TrainingCertificateViewSet(TrainingViewSet):
    queryset = TrainingCertificate.objects.select_related("enrollment", "enrollment__employee", "enrollment__course").order_by("-issued_on", "certificate_number")
    serializer_class = TrainingCertificateSerializer
    search_fields = ["certificate_number", "enrollment__course__title"]
    http_method_names = ["get", "post", "head", "options"]

    def create(self, request, *args, **kwargs):
        self.check_manage(request)
        try:
            with transaction.atomic():
                return super().create(request, *args, **kwargs)
        except IntegrityError:
            raise ValidationError({"enrollment": "A certificate has already been issued for this enrollment, or the number is already in use."})

    def perform_create(self, serializer):
        self.check_manage(self.request)
        instance = serializer.save(organization=self.request.organization)
        record_audit_event(request=self.request, action="certificate_issue", entity_type=instance._meta.label, object_id=instance.pk)
        enrollment = instance.enrollment
        if enrollment.employee.user_id:
            notify(instance.organization, enrollment.employee.user_id, "certificate_issued", f"Your certificate for {enrollment.course.title} is ready.", f"certificate:{instance.pk}:issued", enrollment)


class TrainingApprovalHistoryViewSet(TrainingAccess, ReadOnlyModelViewSet):
    queryset = TrainingApprovalEvent.objects.select_related("enrollment", "enrollment__employee", "actor").all()
    serializer_class = TrainingApprovalEventSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get_queryset(self):
        self.check_read(self.request)
        queryset = self.queryset.filter(organization=self.request.organization)
        return self.employee_scope(self.request, queryset, "enrollment__employee")


class TrainingNotificationViewSet(TrainingAccess, ReadOnlyModelViewSet):
    queryset = TrainingNotification.objects.all()
    serializer_class = TrainingNotificationSerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        self.check_read(self.request)
        return self.queryset.filter(organization=self.request.organization, recipient=self.request.user)

    @action(detail=True, methods=["post"], url_path="read")
    def mark_read(self, request, pk=None):
        notification = self.get_object()
        if notification.read_at is None:
            notification.read_at = timezone.now()
            notification.save(update_fields=["read_at", "updated_at"])
        return Response(self.get_serializer(notification).data)


class TrainingReminderPolicyViewSet(TrainingAccess, ModelViewSet):
    queryset = TrainingReminderPolicy.objects.all()
    serializer_class = TrainingReminderPolicySerializer
    permission_classes = [IsAuthenticated, IsOrganizationMember]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        self.check_read(self.request)
        policy, _created = TrainingReminderPolicy.objects.get_or_create(organization=self.request.organization)
        return self.queryset.filter(pk=policy.pk)

    def create(self, request, *args, **kwargs):
        self.check_manage(request)
        instance, _created = TrainingReminderPolicy.objects.get_or_create(organization=request.organization)
        serializer = self.get_serializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        record_audit_event(
            request=request, action="training_reminder_policy_update",
            entity_type="training.TrainingReminderPolicy", object_id=instance.pk,
        )
        return Response(serializer.data)

    def partial_update(self, request, *args, **kwargs):
        self.check_manage(request)
        return super().partial_update(request, *args, **kwargs)

    def perform_update(self, serializer):
        instance = serializer.save()
        record_audit_event(
            request=self.request, action="training_reminder_policy_update",
            entity_type="training.TrainingReminderPolicy", object_id=instance.pk,
        )


class TrainingDashboardView(TrainingAccess, APIView):
    permission_classes = [IsAuthenticated, IsOrganizationMember]

    def get(self, request):
        self.check_read(request)
        enrollments = TrainingEnrollment.objects.filter(organization=request.organization).select_related(
            "course", "employee", "employee__department", "employee__manager", "recommended_source",
        )
        enrollments = self.employee_scope(request, enrollments)
        courses = TrainingCourse.objects.filter(organization=request.organization, status=TrainingCourse.Status.PUBLISHED)
        total = enrollments.count()
        completed = enrollments.filter(status=TrainingEnrollment.Status.COMPLETED).count()
        recommendation_enrollments = enrollments.filter(recommended_source__isnull=False).count()
        recommendation_count = enrollments.filter(
            recommended_source__isnull=False,
        ).values("recommended_source_id").distinct().count()
        completion_denominator = enrollments.filter(status__in=[
            TrainingEnrollment.Status.APPROVED, TrainingEnrollment.Status.IN_PROGRESS,
            TrainingEnrollment.Status.COMPLETED, TrainingEnrollment.Status.FAILED,
        ]).count()
        return Response({
            "published_courses": courses.count(),
            "courses": courses.count(),
            "enrollments": total,
            "requested": enrollments.filter(status=TrainingEnrollment.Status.REQUESTED).count(),
            "active": enrollments.filter(status__in=[TrainingEnrollment.Status.APPROVED, TrainingEnrollment.Status.IN_PROGRESS]).count(),
            "in_progress": enrollments.filter(status=TrainingEnrollment.Status.IN_PROGRESS).count(),
            "completed": completed,
            "completion_rate": completed * 100 / completion_denominator if completion_denominator else None,
            "by_course": list(enrollments.values("course__id", "course__title").annotate(enrollments=Count("pk"), completed=Count("pk", filter=Q(status=TrainingEnrollment.Status.COMPLETED))).order_by("course__title")),
            "by_department": list(enrollments.values("employee__department_id", "employee__department__name").annotate(enrollments=Count("pk"), completed=Count("pk", filter=Q(status=TrainingEnrollment.Status.COMPLETED))).order_by("employee__department__name")),
            "completion_trends": list(enrollments.filter(status=TrainingEnrollment.Status.COMPLETED, completed_at__isnull=False).annotate(month=TruncMonth("completed_at")).values("month").annotate(completions=Count("pk")).order_by("month")),
            "overdue": enrollments.filter(due_date__lt=timezone.localdate(), status__in=[TrainingEnrollment.Status.APPROVED, TrainingEnrollment.Status.IN_PROGRESS]).count(),
            "recommendation_enrollments": recommendation_enrollments,
            "recommendations_converted": recommendation_count,
        })


