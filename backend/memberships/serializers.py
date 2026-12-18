import warnings
from pathlib import Path

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

from PIL import Image, UnidentifiedImageError

from rest_framework import serializers

from .models import (
    ApplicationDocument,
    ApplicationReview,
    Membership,
    MembershipApplication,
    MembershipReinstatement,
    MembershipStatusHistory,
)


MAX_DOCUMENT_SIZE = 5 * 1024 * 1024  # 5 MB
MAX_DOCUMENTS_PER_APPLICATION = 5

ALLOWED_DOCUMENT_EXTENSIONS = {
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
}

ALLOWED_IMAGE_FORMATS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
}


def validate_application_document(file):
    """Validate document size, extension, and actual file content."""

    filename = Path(file.name).name
    extension = Path(filename).suffix.lower()

    if extension not in ALLOWED_DOCUMENT_EXTENSIONS:
        raise serializers.ValidationError(
            "Only PDF, JPG, JPEG, and PNG documents are accepted."
        )

    if file.size == 0:
        raise serializers.ValidationError(
            "Empty files cannot be uploaded."
        )

    if file.size > MAX_DOCUMENT_SIZE:
        raise serializers.ValidationError(
            "Each document must not exceed 5 MB."
        )

    try:
        file.seek(0)

        if extension == ".pdf":
            if not file.read(5).startswith(b"%PDF-"):
                raise serializers.ValidationError(
                    "The uploaded file is not a valid PDF document."
                )

        else:
            with warnings.catch_warnings():
                warnings.simplefilter(
                    "error",
                    Image.DecompressionBombWarning,
                )

                with Image.open(file) as image:
                    if image.format != ALLOWED_IMAGE_FORMATS[extension]:
                        raise serializers.ValidationError(
                            "The file content does not match its extension."
                        )

                    image.verify()

    except serializers.ValidationError:
        raise

    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        SyntaxError,
        ValueError,
        EOFError,
    ):
        raise serializers.ValidationError(
            "The uploaded document is invalid or corrupted."
        )

    finally:
        file.seek(0)

    return file


def validate_model_instance(instance, *, exclude=None):
    """Run Django model validation and translate errors into DRF errors."""

    try:
        instance.full_clean(exclude=exclude or [])
    except DjangoValidationError as exc:
        if hasattr(exc, "message_dict"):
            detail = exc.message_dict
        else:
            detail = exc.messages

        raise serializers.ValidationError(detail)


# ---------------------------------------------------------------------
# Application documents
# ---------------------------------------------------------------------

class ApplicationDocumentUploadSerializer(serializers.ModelSerializer):
    """Validate a supporting document uploaded with an application."""

    file = serializers.FileField(write_only=True)

    class Meta:
        model = ApplicationDocument
        fields = (
            "document_type",
            "file",
        )

    def validate_file(self, value):
        return validate_application_document(value)

    def validate(self, attrs):
        attrs = super().validate(attrs)

        filename = Path(attrs["file"].name).name

        if len(filename) > 255:
            raise serializers.ValidationError({
                "file": "Filename must not exceed 255 characters."
            })

        document = ApplicationDocument(
            document_type=attrs["document_type"],
            file=attrs["file"],
            original_filename=filename,
        )

        validate_model_instance(
            document,
            exclude=["application"],
        )

        return attrs


class ApplicationDocumentReadSerializer(serializers.ModelSerializer):
    """Expose document metadata without exposing a writable file field."""

    class Meta:
        model = ApplicationDocument
        fields = (
            "id",
            "document_type",
            "original_filename",
            "created_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------
# Membership applications
# ---------------------------------------------------------------------

class MembershipApplicationSubmissionSerializer(
    serializers.ModelSerializer
):
    """Accept and validate public membership applications."""

    documents = ApplicationDocumentUploadSerializer(
        many=True,
        required=False,
        write_only=True,
        max_length=MAX_DOCUMENTS_PER_APPLICATION,
    )

    class Meta:
        model = MembershipApplication
        fields = (
            "id",
            "first_name",
            "last_name",
            "email",
            "nationality",
            "phone_number",
            "location",
            "institution",
            "applicant_category",
            "registration_number",
            "course",
            "campus",
            "expected_graduation_year",
            "actual_graduation_year",
            "documents",
            "submitted_at",
        )
        read_only_fields = (
            "id",
            "submitted_at",
        )

    def validate_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        attrs = super().validate(attrs)

        application_data = {
            key: value
            for key, value in attrs.items()
            if key != "documents"
        }

        application = MembershipApplication(**application_data)

        validate_model_instance(
            application,
            exclude=[
                "user",
                "created_by",
                "updated_by",
            ],
        )

        return attrs

    @transaction.atomic
    def create(self, validated_data):
        documents_data = validated_data.pop("documents", [])
        stored_files = []

        try:
            with transaction.atomic():
                application = MembershipApplication.objects.create(
                    **validated_data
                )

                for document_data in documents_data:
                    document = ApplicationDocument(
                        application=application,
                        original_filename=document_data["file"].name,
                        **document_data,
                    )

                    try:
                        document.save()
                    finally:
                        if document.file and document.file.name:
                            stored_files.append(
                                (
                                    document.file.storage,
                                    document.file.name,
                                )
                            )

            return application

        except Exception:
            for storage, file_name in stored_files:
                try:
                    storage.delete(file_name)
                except Exception:
                    # Preserve the original submission error.
                    pass

            raise


class MembershipApplicationReadSerializer(serializers.ModelSerializer):
    """Read-only representation of a membership application."""

    documents = serializers.SerializerMethodField()
    reviews = serializers.SerializerMethodField()

    class Meta:
        model = MembershipApplication
        fields = (
            "id",
            "first_name",
            "last_name",
            "email",
            "nationality",
            "phone_number",
            "location",
            "institution",
            "applicant_category",
            "registration_number",
            "course",
            "campus",
            "expected_graduation_year",
            "actual_graduation_year",
            "status",
            "resubmission_of",
            "submitted_at",
            "documents",
            "reviews",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_documents(self, obj):
        documents = getattr(obj, "_prefetched_documents", None)

        if documents is None:
            documents = ApplicationDocument.objects.filter(
                application=obj
            ).order_by("created_at")

        return ApplicationDocumentReadSerializer(
            documents,
            many=True,
            context=self.context,
        ).data

    def get_reviews(self, obj):
        reviews = getattr(obj, "_prefetched_reviews", None)

        if reviews is None:
            reviews = ApplicationReview.objects.filter(
                application=obj
            ).order_by("created_at")

        return ApplicationReviewReadSerializer(
            reviews,
            many=True,
            context=self.context,
        ).data


# ---------------------------------------------------------------------
# Application review
# ---------------------------------------------------------------------

class ApplicationReviewInputSerializer(serializers.Serializer):
    """Validate an administrator's application review decision."""

    decision = serializers.ChoiceField(
        choices=ApplicationReview.Decision.choices,
    )
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )

    def validate(self, attrs):
        if (
            attrs["decision"] == ApplicationReview.Decision.REJECTED
            and not attrs.get("reason", "").strip()
        ):
            raise serializers.ValidationError({
                "reason": "A reason is required when rejecting an application."
            })

        return attrs


class ApplicationReviewReadSerializer(serializers.ModelSerializer):
    """Read-only application review history."""

    class Meta:
        model = ApplicationReview
        fields = (
            "id",
            "application",
            "reviewer",
            "decision",
            "reason",
            "created_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------
# Membership creation and representation
# ---------------------------------------------------------------------

class MembershipCreationInputSerializer(serializers.Serializer):
    """Validate parameters required by the membership creation service."""

    initial_status = serializers.ChoiceField(
        choices=Membership.Status.choices,
    )
    reason = serializers.CharField(
        trim_whitespace=True,
    )

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError(
                "A reason is required when creating a membership."
            )

        return value


class MembershipReadSerializer(serializers.ModelSerializer):
    """Read-only membership representation."""

    status_history = serializers.SerializerMethodField()
    reinstatement_requests = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = (
            "id",
            "user",
            "source_application",
            "first_name",
            "last_name",
            "email",
            "nationality",
            "phone_number",
            "location",
            "institution",
            "applicant_category",
            "registration_number",
            "course",
            "campus",
            "expected_graduation_year",
            "actual_graduation_year",
            "status",
            "suspension_ends_at",
            "joined_at",
            "status_history",
            "reinstatement_requests",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_status_history(self, obj):
        history = getattr(obj, "_prefetched_status_history", None)

        if history is None:
            history = MembershipStatusHistory.objects.filter(
                membership=obj
            ).order_by("effective_at", "created_at")

        return MembershipStatusHistoryReadSerializer(
            history,
            many=True,
            context=self.context,
        ).data

    def get_reinstatement_requests(self, obj):
        records = getattr(obj, "_prefetched_reinstatements", None)

        if records is None:
            records = MembershipReinstatement.objects.filter(
                membership=obj
            ).order_by("created_at")

        return MembershipReinstatementReadSerializer(
            records,
            many=True,
            context=self.context,
        ).data


# ---------------------------------------------------------------------
# Membership status transitions
# ---------------------------------------------------------------------

class MembershipStatusTransitionInputSerializer(serializers.Serializer):
    """Validate parameters required by the membership transition service."""

    new_status = serializers.ChoiceField(
        choices=Membership.Status.choices,
    )
    reason = serializers.CharField(
        trim_whitespace=True,
    )
    suspension_ends_at = serializers.DateTimeField(
        required=False,
        allow_null=True,
    )

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError(
                "A reason is required for every status transition."
            )

        return value

    def validate(self, attrs):
        new_status = attrs["new_status"]
        suspension_ends_at = attrs.get("suspension_ends_at")

        if (
            new_status == Membership.Status.SUSPENDED
            and suspension_ends_at is None
        ):
            raise serializers.ValidationError({
                "suspension_ends_at": (
                    "A suspension end date is required."
                )
            })

        if (
            new_status != Membership.Status.SUSPENDED
            and suspension_ends_at is not None
        ):
            raise serializers.ValidationError({
                "suspension_ends_at": (
                    "This field is only allowed when suspending a membership."
                )
            })

        return attrs


# ---------------------------------------------------------------------
# Membership status history
# ---------------------------------------------------------------------

class MembershipStatusHistoryReadSerializer(
    serializers.ModelSerializer
):
    """Expose permanent membership status history as read-only data."""

    class Meta:
        model = MembershipStatusHistory
        fields = (
            "id",
            "previous_status",
            "new_status",
            "reason",
            "change_source",
            "changed_by",
            "effective_at",
            "created_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------
# Exceptional EC reinstatement
# ---------------------------------------------------------------------

class MembershipReinstatementInputSerializer(serializers.Serializer):
    """Validate an Executive Committee reinstatement decision record."""

    justification = serializers.CharField(
        trim_whitespace=True,
    )
    decision = serializers.ChoiceField(
        choices=MembershipReinstatement.Decision.choices,
    )
    executive_committee_reference = serializers.CharField(
        trim_whitespace=True,
    )
    decision_date = serializers.DateField()

    def validate_justification(self, value):
        if not value:
            raise serializers.ValidationError(
                "A justification is required."
            )

        return value

    def validate_executive_committee_reference(self, value):
        if not value:
            raise serializers.ValidationError(
                "An Executive Committee decision reference is required."
            )

        return value


class MembershipReinstatementReadSerializer(
    serializers.ModelSerializer
):
    """Read-only record of an Executive Committee reinstatement decision."""

    class Meta:
        model = MembershipReinstatement
        fields = (
            "id",
            "membership",
            "justification",
            "decision",
            "executive_committee_reference",
            "decision_date",
            "recorded_by",
            "created_at",
        )
        read_only_fields = fields