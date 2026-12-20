
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from memberships.models import Membership


class AccountActivationSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )
    confirm_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    def validate(self, attrs):
        if attrs["password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({
                "confirm_password": "The passwords do not match."
            })

        validate_password(attrs["password"])

        return attrs


class ActivationResendSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        return value.strip().lower()


class CurrentUserMembershipSerializer(serializers.ModelSerializer):
    class Meta:
        model = Membership
        fields = (
            "id",
            "status",
            "institution",
            "applicant_category",
            "registration_number",
            "course",
            "campus",
            "expected_graduation_year",
            "actual_graduation_year",
        )
        read_only_fields = fields


class CurrentUserSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    email = serializers.EmailField(read_only=True)
    first_name = serializers.CharField(read_only=True)
    last_name = serializers.CharField(read_only=True)
    is_active = serializers.BooleanField(read_only=True)
    is_superuser = serializers.BooleanField(read_only=True)
    groups = serializers.SerializerMethodField()
    membership = serializers.SerializerMethodField()

    def get_groups(self, obj):
        return list(
            obj.groups.order_by("name").values_list("name", flat=True)
        )

    def get_membership(self, obj):
        try:
            membership = obj.membership
        except Membership.DoesNotExist:
            return None

        return CurrentUserMembershipSerializer(membership).data
