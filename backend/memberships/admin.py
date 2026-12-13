
from django.contrib import admin

from .models import (
    ApplicationDocument,
    ApplicationReview,
    Membership,
    MembershipApplication,
    MembershipReinstatement,
    MembershipStatusHistory,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    """Provides read-only access to membership records."""

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

@admin.register(MembershipApplication)
class MembershipApplicationAdmin(ReadOnlyAdmin):
    list_display = (
        "first_name",
        "last_name",
        "email",
        "institution",
        "applicant_category",
        "status",
        "submitted_at",
    )
    list_filter = ("status", "institution", "applicant_category")
    search_fields = (
        "first_name",
        "last_name",
        "email",
        "registration_number",
    )
    readonly_fields = tuple(
        field.name for field in MembershipApplication._meta.fields
    )


@admin.register(ApplicationDocument)
class ApplicationDocumentAdmin(ReadOnlyAdmin):
    list_display = (
        "application",
        "document_type",
        "original_filename",
        "created_at",
    )
    list_filter = ("document_type",)
    search_fields = (
        "original_filename",
        "application__email",
    )
    readonly_fields = tuple(
        field.name for field in ApplicationDocument._meta.fields
    )


@admin.register(ApplicationReview)
class ApplicationReviewAdmin(ReadOnlyAdmin):
    list_display = (
        "application",
        "reviewer",
        "decision",
        "created_at",
    )
    list_filter = ("decision",)
    search_fields = (
        "application__email",
        "reviewer__email",
    )
    readonly_fields = tuple(
        field.name for field in ApplicationReview._meta.fields
    )


@admin.register(Membership)
class MembershipAdmin(ReadOnlyAdmin):
    list_display = (
        "first_name",
        "last_name",
        "registration_number",
        "institution",
        "applicant_category",
        "status",
        "joined_at",
    )
    list_filter = ("status", "institution", "applicant_category")
    search_fields = (
        "first_name",
        "last_name",
        "email",
        "registration_number",
    )
    readonly_fields = tuple(
        field.name for field in Membership._meta.fields
    )


@admin.register(MembershipStatusHistory)
class MembershipStatusHistoryAdmin(ReadOnlyAdmin):
    list_display = (
        "membership",
        "previous_status",
        "new_status",
        "change_source",
        "changed_by",
        "effective_at",
    )
    list_filter = ("new_status", "change_source")
    search_fields = (
        "membership__registration_number",
        "membership__email",
        "reason",
    )
    readonly_fields = tuple(
        field.name for field in MembershipStatusHistory._meta.fields
    )


@admin.register(MembershipReinstatement)
class MembershipReinstatementAdmin(ReadOnlyAdmin):
    list_display = (
        "membership",
        "decision",
        "decision_date",
        "recorded_by",
    )
    list_filter = ("decision",)
    search_fields = (
        "membership__registration_number",
        "executive_committee_reference",
    )
    readonly_fields = tuple(
        field.name for field in MembershipReinstatement._meta.fields
    )
