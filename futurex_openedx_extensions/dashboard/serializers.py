"""Serializers for the dashboard details API."""
# pylint: disable=too-many-lines
from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Tuple

from common.djangoapps.student.auth import add_users
from common.djangoapps.student.models import CourseEnrollment
from common.djangoapps.student.roles import CourseInstructorRole, CourseStaffRole
from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils.timezone import now
from eox_nelp.course_experience.models import FeedbackCourse
from eox_tenant.models import TenantConfig
from lms.djangoapps.courseware.courses import get_course_blocks_completion_summary
from lms.djangoapps.grades.api import CourseGradeFactory
from lms.djangoapps.grades.context import grading_context_for_course
from lms.djangoapps.grades.models import PersistentSubsectionGrade
from opaque_keys import InvalidKeyError
from opaque_keys.edx.locator import CourseLocator
from openedx.core.djangoapps.content.block_structure.api import get_block_structure_manager
from openedx.core.djangoapps.content.course_overviews.models import CourseOverview
from openedx.core.djangoapps.discussions.models import DiscussionsConfiguration
from openedx.core.djangoapps.django_comment_common.models import assign_default_role
from openedx.core.djangoapps.django_comment_common.utils import seed_permissions_roles
from openedx.core.djangoapps.user_api.accounts.serializers import AccountLegacyProfileSerializer
from openedx.core.lib.courses import get_course_by_id
from organizations.api import add_organization_course, ensure_organization
from rest_framework import serializers
from rest_framework.fields import empty
from social_django.models import UserSocialAuth
from xmodule.course_block import CourseFields
from xmodule.modulestore import ModuleStoreEnum
from xmodule.modulestore.django import modulestore
from xmodule.modulestore.exceptions import DuplicateCourseError
from zeitlabs_payments.models import Cart

from futurex_openedx_extensions.dashboard.custom_serializers import (
    ListSerializerOptionalFields,
    ModelSerializerOptionalFields,
    OptionalFieldsSerializerMixin,
    SerializerOptionalMethodField,
)
from futurex_openedx_extensions.helpers.certificates import get_certificate_date, get_certificate_url
from futurex_openedx_extensions.helpers.constants import (
    ALLOWED_FILE_EXTENSIONS,
    COURSE_ACCESS_ROLES_GLOBAL,
    COURSE_STATUS_SELF_PREFIX,
    COURSE_STATUSES,
)
from futurex_openedx_extensions.helpers.converters import (
    DEFAULT_DATETIME_FORMAT,
    dt_to_str,
    relative_url_to_absolute_url,
)
from futurex_openedx_extensions.helpers.course_categories import CourseCategories
from futurex_openedx_extensions.helpers.exceptions import FXCodedException, FXExceptionCodes
from futurex_openedx_extensions.helpers.export_csv import get_exported_file_url
from futurex_openedx_extensions.helpers.extractors import (
    extract_arabic_name_from_user,
    extract_full_name_from_user,
    import_from_path,
    verify_course_ids,
)
from futurex_openedx_extensions.helpers.models import CourseLearnerMeta, DataExportTask, TenantAsset
from futurex_openedx_extensions.helpers.roles import (
    RoleType,
    get_course_access_roles_queryset,
    get_user_course_access_roles,
)
from futurex_openedx_extensions.helpers.tenants import (
    get_all_tenants_info,
    get_org_to_tenant_map,
    get_sso_sites,
    get_tenants_by_org,
    get_tenants_extended_profile_fields,
    set_request_domain_by_org,
)
from futurex_openedx_extensions.helpers.upload import rewrite_legacy_cloudfront_asset_urls
from futurex_openedx_extensions.helpers.users import get_user_by_key

logger = logging.getLogger(__name__)


class DataExportTaskSerializer(ModelSerializerOptionalFields):
    """Serializer for Data Export Task"""
    download_url = SerializerOptionalMethodField(field_tags=['download_url'])

    class Meta:
        model = DataExportTask
        fields = [
            'id',
            'user_id',
            'tenant_id',
            'status',
            'progress',
            'view_name',
            'related_id',
            'filename',
            'notes',
            'created_at',
            'started_at',
            'completed_at',
            'download_url',
            'error_message',
        ]
        read_only_fields = [
            field.name for field in DataExportTask._meta.fields if field.name not in ['notes']
        ]

    def validate_notes(self: Any, value: str) -> str:  # pylint: disable=no-self-use
        """Sanitize the notes field and escape HTML tags."""
        value = re.sub(r'<', '&lt;', value)
        value = re.sub(r'>', '&gt;', value)
        return value

    def get_download_url(self, obj: DataExportTask) -> Any:  # pylint: disable=no-self-use
        """Return download url."""
        return get_exported_file_url(obj)


class LearnerBasicDetailsSerializer(ModelSerializerOptionalFields):
    """Serializer for learner's basic details."""
    user_id = serializers.SerializerMethodField(help_text='User ID in edx-platform')
    full_name = serializers.SerializerMethodField(help_text='Full name of the user')
    alternative_full_name = serializers.SerializerMethodField(help_text='Arabic name (if available)')
    username = serializers.SerializerMethodField(help_text='Username of the user in edx-platform')
    national_id = serializers.SerializerMethodField(help_text='National ID of the user (if available)')
    email = serializers.SerializerMethodField(help_text='Email of the user in edx-platform')
    mobile_no = serializers.SerializerMethodField(help_text='Mobile number of the user (if available)')
    year_of_birth = serializers.SerializerMethodField(help_text='Year of birth of the user (if available)')
    gender = serializers.SerializerMethodField(help_text='Gender code of the user (if available)')
    gender_display = serializers.SerializerMethodField(help_text='Gender of the user (if available)')
    date_joined = serializers.SerializerMethodField(
        help_text='Date when the user was registered in the platform regardless of which tenant',
    )
    last_login = serializers.SerializerMethodField(help_text='Date when the user last logged in')
    custom_fields = serializers.SerializerMethodField(
        help_text='Values of the custom registration fields of the tenants in scope (name: value, null when unset)',
    )

    class Meta:
        model = get_user_model()
        fields = [
            'user_id',
            'full_name',
            'alternative_full_name',
            'username',
            'national_id',
            'email',
            'mobile_no',
            'year_of_birth',
            'gender',
            'gender_display',
            'date_joined',
            'last_login',
            'custom_fields',
        ]

    def _get_user(self, obj: Any = None) -> get_user_model | None:  # pylint: disable=no-self-use
        """
        Retrieve the associated user for the given object.

        This method can be overridden in child classes to provide a different
        implementation for accessing the user, depending on how the user is
        related to the object (e.g., `obj.user`, `obj.profile.user`, etc.).
        """
        return obj

    def _get_profile_field(self: Any, obj: get_user_model, field_name: str) -> Any:
        """Get the profile field value."""
        user = self._get_user(obj)
        return getattr(user.profile, field_name) if hasattr(user, 'profile') and user.profile else None

    def _get_extra_field(self: Any, obj: get_user_model, field_name: str) -> Any:
        """Get the extra field value."""
        user = self._get_user(obj)
        return getattr(user.extrainfo, field_name) if hasattr(user, 'extrainfo') and user.extrainfo else None

    def get_user_id(self, obj: get_user_model) -> int:
        """Return user ID."""
        return self._get_user(obj).id  # type: ignore

    def get_email(self, obj: get_user_model) -> str:
        """Return user ID."""
        return self._get_user(obj).email  # type: ignore

    def get_username(self, obj: get_user_model) -> str:
        """Return user ID."""
        return self._get_user(obj).username  # type: ignore

    def get_date_joined(self, obj: Any) -> str | None:
        date_joined = self._get_user(obj).date_joined  # type: ignore
        return dt_to_str(date_joined)

    def get_last_login(self, obj: Any) -> str | None:
        last_login = self._get_user(obj).last_login  # type: ignore
        return dt_to_str(last_login)

    def get_national_id(self, obj: get_user_model) -> Any:
        """Return national ID."""
        return self._get_extra_field(obj, 'national_id')

    def get_full_name(self, obj: get_user_model) -> Any:
        """Return full name."""
        return extract_full_name_from_user(self._get_user(obj))

    def get_alternative_full_name(self, obj: get_user_model) -> Any:
        """Return alternative full name."""
        return (
            extract_arabic_name_from_user(self._get_user(obj)) or
            extract_full_name_from_user(self._get_user(obj), alternative=True)
        )

    def get_mobile_no(self, obj: get_user_model) -> Any:
        """Return mobile number."""
        return self._get_profile_field(obj, 'phone_number')

    def get_gender(self, obj: get_user_model) -> Any:
        """Return gender."""
        return self._get_profile_field(obj, 'gender')

    def get_gender_display(self, obj: get_user_model) -> Any:
        """Return readable text for gender"""
        return self._get_profile_field(obj, 'gender_display')

    def get_year_of_birth(self, obj: get_user_model) -> Any:
        """Return year of birth."""
        return self._get_profile_field(obj, 'year_of_birth')

    def _get_custom_field_names(self) -> List[str]:
        """
        Get the custom registration field names of the tenants in the request's scope, computed once per serializer.
        """
        names = getattr(self, '_custom_field_names', None)
        if names is None:
            request = self.context.get('request') if self.context else None
            fx_permission_info = getattr(request, 'fx_permission_info', None)
            tenant_ids = fx_permission_info.get(
                'view_allowed_tenant_ids_any_access', [],
            ) if isinstance(fx_permission_info, dict) else []
            names = get_tenants_extended_profile_fields(tenant_ids)
            self._custom_field_names = names  # pylint: disable=attribute-defined-outside-init
        return names

    def get_custom_fields(self, obj: get_user_model) -> Dict[str, Any]:
        """Return the values of the custom registration fields, stored by Open edX in the profile meta."""
        names = self._get_custom_field_names()
        if not names:
            return {}

        profile = getattr(self._get_user(obj), 'profile', None)
        meta: Any = {}
        if profile:
            try:
                meta = profile.get_meta()
            except ValueError:
                meta = {}
        if not isinstance(meta, dict):
            meta = {}
        return {name: meta.get(name) for name in names}

    def to_representation(self, instance: Any) -> Any:
        """Return the representation; with the `csv_export` tag, custom_fields becomes one column per field."""
        representation = super().to_representation(instance)
        if 'csv_export' in (self.context.get('requested_optional_field_tags') or []) and isinstance(
            representation.get('custom_fields'), dict,
        ):
            for name, value in representation.pop('custom_fields').items():
                representation[f'custom_field - {name}'] = value
        return representation


class CourseScoreAndCertificateSerializer(ModelSerializerOptionalFields):
    """
    Course Score and Certificate Details Serializer

    Handles data for multiple courses, but exam_scores is included only for a single course when course_id is
    provided in the context. Otherwise, exam_scores is excluded, even if requested in requested_optional_field_tags.
    """
    exam_scores = SerializerOptionalMethodField(field_tags=['exam_scores', 'csv_export'])
    certificate_available = serializers.BooleanField()
    course_score = serializers.FloatField()
    active_in_course = serializers.BooleanField()
    progress = SerializerOptionalMethodField(field_tags=['progress', 'csv_export'])
    certificate_url = SerializerOptionalMethodField(field_tags=['certificate_url', 'csv_export'])
    certificate_date = SerializerOptionalMethodField(field_tags=['certificate_date', 'csv_export'])

    class Meta:
        fields = [
            'certificate_available',
            'course_score',
            'active_in_course',
            'progress',
            'certificate_url',
            'certificate_date',
            'exam_scores',
        ]

    def __init__(self, *args: Any, **kwargs: Any):
        """Initialize the serializer."""
        super().__init__(*args, **kwargs)
        self._is_exam_name_in_header = self.context.get('omit_subsection_name', '0') != '1'
        self._grading_info: Dict[str, Any] = {}
        self._subsection_locations: Dict[str, Any] = {}

        if self.context.get('course_id'):
            self.collect_grading_info()

    def collect_grading_info(self) -> None:
        """
        Collect the grading info.
        """
        course_id = CourseLocator.from_string(self.context.get('course_id'))
        self._grading_info = {}
        self._subsection_locations = {}
        if not self.is_optional_field_requested('exam_scores'):
            return

        grading_context = grading_context_for_course(get_course_by_id(course_id))
        index = 0
        for assignment_type_name, subsection_infos in grading_context['all_graded_subsections_by_type'].items():
            for subsection_index, subsection_info in enumerate(subsection_infos, start=1):
                header_enum = f' {subsection_index}' if len(subsection_infos) > 1 else ''
                header_name = f'{assignment_type_name}{header_enum}'
                if self.is_exam_name_in_header:
                    header_name += f': {subsection_info["subsection_block"].display_name}'

                self._grading_info[str(index)] = {
                    'header_name': header_name,
                    'location': str(subsection_info['subsection_block'].location),
                }
                self._subsection_locations[str(subsection_info['subsection_block'].location)] = str(index)
                index += 1

    @property
    def is_exam_name_in_header(self) -> bool:
        """Check if the exam name is needed in the header."""
        return self._is_exam_name_in_header

    @property
    def grading_info(self) -> Dict[str, Any]:
        """Get the grading info."""
        return self._grading_info

    @property
    def subsection_locations(self) -> Dict[str, Any]:
        """Get the subsection locations."""
        return self._subsection_locations

    def _get_course_id(self, obj: Any = None) -> Any:
        """Get the course ID. Its helper method required for CourseScoreAndCertificateSerializer"""
        raise NotImplementedError('Child class must implement _get_user method.')

    def _get_user(self, obj: Any = None) -> Any:
        """Get the User. Its helper method required for CourseScoreAndCertificateSerializer"""
        raise NotImplementedError('Child class must implement _get_course_id method.')

    def get_certificate_url(self, obj: Any) -> Any:
        """Return the certificate URL."""
        return get_certificate_url(
            self.context.get('request'), self._get_user(obj), self._get_course_id(obj)
        )

    def get_certificate_date(self, obj: Any) -> Any:
        """Return the certificate Date."""
        return dt_to_str(get_certificate_date(
            self._get_user(obj), self._get_course_id(obj)
        ))

    def get_progress(self, obj: Any) -> Any:  # pylint: disable=no-self-use
        """Return the certificate URL."""
        return getattr(obj, 'progress', 0.0) or 0.0

    def get_exam_scores(self, obj: Any) -> Dict[str, Tuple[float, float] | None]:
        """Return exam scores."""
        result: Dict[str, Tuple[float, float] | None] = {__index: None for __index in self.grading_info}
        grades = PersistentSubsectionGrade.objects.filter(
            user_id=self._get_user(obj).id,
            course_id=self._get_course_id(obj),
            usage_key__in=self.subsection_locations.keys(),
            first_attempted__isnull=False,
        ).values('usage_key', 'earned_all', 'possible_all')

        for grade in grades:
            result[self.subsection_locations[str(grade['usage_key'])]] = (grade['earned_all'], grade['possible_all'])

        return result

    def to_representation(self, instance: Any) -> Any:
        """Return the representation of the instance."""
        def _extract_exam_scores(representation_item: dict[str, Any]) -> None:
            exam_scores = representation_item.pop('exam_scores', {})
            for index, score in exam_scores.items():
                earned_key = f'earned - {self.grading_info[index]["header_name"]}'
                possible_key = f'possible - {self.grading_info[index]["header_name"]}'
                representation_item[earned_key] = score[0] if score else 'no attempt'
                representation_item[possible_key] = score[1] if score else 'no attempt'

        representation = super().to_representation(instance)

        _extract_exam_scores(representation)

        return representation


class LearnerDetailsSerializer(LearnerBasicDetailsSerializer):
    """Serializer for learner details."""
    enrolled_courses_count = serializers.SerializerMethodField(help_text='Number of courses the user is enrolled in')
    certificates_count = serializers.SerializerMethodField(help_text='Number of certificates the user has earned')

    class Meta:
        model = get_user_model()
        fields = LearnerBasicDetailsSerializer.Meta.fields + [
            'enrolled_courses_count',
            'certificates_count',
        ]

    def get_certificates_count(self, obj: get_user_model) -> Any:  # pylint: disable=no-self-use
        """Return certificates count."""
        return obj.certificates_count

    def get_enrolled_courses_count(self, obj: get_user_model) -> Any:  # pylint: disable=no-self-use
        """Return enrolled courses count."""
        return obj.courses_count


class LearnerDetailsForCourseSerializer(
    LearnerBasicDetailsSerializer, CourseScoreAndCertificateSerializer
):  # pylint: disable=too-many-ancestors
    """Serializer for learner details for a course."""

    class Meta:
        model = get_user_model()
        fields = LearnerBasicDetailsSerializer.Meta.fields + CourseScoreAndCertificateSerializer.Meta.fields

    def _get_course_id(self, obj: Any = None) -> CourseLocator:
        """Get the course ID. Its helper method required for CourseScoreAndCertificateSerializer"""
        return CourseLocator.from_string(self.context.get('course_id'))

    def _get_user(self, obj: Any = None) -> get_user_model:
        """Get the User. Its helper method required for CourseScoreAndCertificateSerializer"""
        return obj


class LearnerEnrollmentSerializer(
    LearnerBasicDetailsSerializer, CourseScoreAndCertificateSerializer
):  # pylint: disable=too-many-ancestors
    """Serializer for learner enrollments"""
    course_id = serializers.SerializerMethodField()
    sso_external_id = SerializerOptionalMethodField(field_tags=['sso_external_id', 'csv_export'])

    class Meta:
        model = CourseEnrollment
        fields = (
            LearnerBasicDetailsSerializer.Meta.fields +
            CourseScoreAndCertificateSerializer.Meta.fields +
            ['course_id', 'sso_external_id']
        )

    def _get_course_id(self, obj: Any = None) -> CourseLocator | None:
        """Get the course ID. Its helper method required for CourseScoreAndCertificateSerializer"""
        return obj.course_id if obj else None

    def _get_user(self, obj: Any = None) -> get_user_model | None:
        """
        Get the User. Its helper method required for CourseScoreAndCertificateSerializer. It also
        plays important role for LearnerBasicDetailsSerializer
        """
        return obj.user if obj else None

    def get_course_id(self, obj: Any) -> str:
        """Get course id"""
        return str(self._get_course_id(obj))

    @staticmethod
    def get_sso_site_info(obj: Any) -> List[Dict[str, Any]]:
        """Get SSO information of the tenant's site related to the course"""
        course_tenants = get_org_to_tenant_map().get(obj.course_id.org.lower(), [])
        for tenant_id in course_tenants:
            sso_site_info = get_sso_sites().get(get_all_tenants_info()['sites'][tenant_id])
            if sso_site_info:
                return sso_site_info

        return []

    def get_sso_external_id(self, obj: Any) -> str:
        """Get the SSO external ID from social auth extra_data."""
        result = ''

        sso_site_info = self.get_sso_site_info(obj)
        if not sso_site_info:
            return result

        social_auth_records = UserSocialAuth.objects.filter(user=obj.user, provider='tpa-saml')
        user_auth_by_slug = {}
        for record in social_auth_records:
            if record.uid.count(':') == 1:
                sso_slug, _ = record.uid.split(':')
                user_auth_by_slug[sso_slug] = record

        if not user_auth_by_slug:
            return result

        for entity_id, sso_info in settings.FX_SSO_INFO.items():
            if not sso_info.get('external_id_field') or not sso_info.get('external_id_extractor'):
                logger.warning(
                    'Bad (external_id_field) or (external_id_extractor) settings for Entity ID (%s)', entity_id,
                )
                continue

            for sso_links in sso_site_info:
                if entity_id == sso_links['entity_id']:
                    user_auth_record = user_auth_by_slug.get(sso_links['slug'])
                    if not user_auth_record:
                        continue

                    external_id_value = user_auth_record.extra_data.get(sso_info['external_id_field'])
                    if external_id_value:
                        try:
                            external_id_extractor = import_from_path(sso_info['external_id_extractor'])
                        except Exception as exc:
                            raise FXCodedException(
                                code=FXExceptionCodes.BAD_CONFIGURATION_EXTERNAL_ID_EXTRACTOR,
                                message=f'Bad configuration: FX_SSO_INFO.{entity_id}.external_id_extractor. {str(exc)}'
                            ) from exc

                        try:
                            result = str(external_id_extractor(external_id_value) or '')
                        except Exception as exc:
                            logger.warning(
                                'SSO External ID extraction raised and error for user %s: %s', obj.user.username, exc,
                            )
                    break

        return result


class LearnerDetailsExtendedSerializer(LearnerDetailsSerializer):  # pylint: disable=too-many-ancestors
    """Serializer for extended learner details."""
    city = serializers.SerializerMethodField()
    bio = serializers.SerializerMethodField()
    level_of_education = serializers.SerializerMethodField()
    social_links = serializers.SerializerMethodField()
    image = serializers.SerializerMethodField()
    profile_link = serializers.SerializerMethodField()

    class Meta:
        model = get_user_model()
        fields = LearnerDetailsSerializer.Meta.fields + [
            'city',
            'bio',
            'level_of_education',
            'social_links',
            'image',
            'profile_link',
        ]

    def get_city(self, obj: get_user_model) -> Any:
        """Return city."""
        return self._get_profile_field(obj, 'city')

    def get_bio(self, obj: get_user_model) -> Any:
        """Return bio."""
        return self._get_profile_field(obj, 'bio')

    def get_level_of_education(self, obj: get_user_model) -> Any:
        """Return level of education."""
        return self._get_profile_field(obj, 'level_of_education_display')

    def get_social_links(self, obj: get_user_model) -> Any:  # pylint: disable=no-self-use
        """Return social links."""
        result = {}
        profile = obj.profile if hasattr(obj, 'profile') else None
        if profile:
            links = profile.social_links.all().order_by('platform')
            for link in links:
                result[link.platform] = link.social_link
        return result

    def get_image(self, obj: get_user_model) -> Any:
        """Return image."""
        if hasattr(obj, 'profile') and obj.profile:
            return AccountLegacyProfileSerializer.get_profile_image(
                obj.profile, obj, self.context.get('request')
            )['image_url_large']

        return None

    def get_profile_link(self, obj: get_user_model) -> Any:
        """Return profile link."""
        return relative_url_to_absolute_url(f'/u/{obj.username}/', self.context.get('request'))


class CourseDetailsBaseSerializer(serializers.ModelSerializer):
    """Serializer for course details."""
    status = serializers.SerializerMethodField()
    start_date = serializers.SerializerMethodField()
    end_date = serializers.SerializerMethodField()
    start_enrollment_date = serializers.SerializerMethodField()
    end_enrollment_date = serializers.SerializerMethodField()
    display_name = serializers.CharField()
    image_url = serializers.SerializerMethodField()
    org = serializers.CharField()
    tenant_ids = serializers.SerializerMethodField()

    class Meta:
        model = CourseOverview
        fields = [
            'id',
            'status',
            'self_paced',
            'start_date',
            'end_date',
            'start_enrollment_date',
            'end_enrollment_date',
            'display_name',
            'image_url',
            'org',
            'tenant_ids',
        ]

    def get_status(self, obj: CourseOverview) -> Any:  # pylint: disable=no-self-use
        """Return the course status."""
        now_time = now()
        if obj.end and obj.end < now_time:
            status = COURSE_STATUSES['archived']
        elif obj.start and obj.start > now_time:
            status = COURSE_STATUSES['upcoming']
        else:
            status = COURSE_STATUSES['active']

        return f'{COURSE_STATUS_SELF_PREFIX if obj.self_paced else ""}{status}'

    def get_start_enrollment_date(self, obj: CourseOverview) -> Any:  # pylint: disable=no-self-use
        """Return the start enrollment date."""
        return dt_to_str(obj.enrollment_start)

    def get_end_enrollment_date(self, obj: CourseOverview) -> Any:  # pylint: disable=no-self-use
        """Return the end enrollment date."""
        return dt_to_str(obj.enrollment_end)

    def get_image_url(self, obj: CourseOverview) -> Any:  # pylint: disable=no-self-use
        """Return the course image URL."""
        return obj.course_image_url

    def get_tenant_ids(self, obj: CourseOverview) -> Any:  # pylint: disable=no-self-use
        """Return the tenant IDs."""
        return get_tenants_by_org(obj.org)

    def get_start_date(self, obj: CourseOverview) -> Any:  # pylint: disable=no-self-use
        """Return the start date."""
        return dt_to_str(obj.start)

    def get_end_date(self, obj: CourseOverview) -> Any:  # pylint: disable=no-self-use
        """Return the end date."""
        return dt_to_str(obj.end)


class CourseDetailsSerializer(ModelSerializerOptionalFields, CourseDetailsBaseSerializer):
    """Serializer for course details."""
    rating = serializers.SerializerMethodField()
    enrolled_count = serializers.IntegerField()
    active_count = serializers.IntegerField()
    certificates_count = serializers.IntegerField()
    completion_rate = serializers.FloatField()
    categories = SerializerOptionalMethodField(field_tags=['categories'])
    effort = serializers.SerializerMethodField()
    title_en = serializers.CharField(allow_null=True)  # CoursesView annotation; None when absent
    is_mandatory = serializers.BooleanField(default=False)  # CoursesView annotation; False when absent

    class Meta:
        model = CourseOverview
        fields = CourseDetailsBaseSerializer.Meta.fields + [
            'rating',
            'enrolled_count',
            'active_count',
            'certificates_count',
            'completion_rate',
            'categories',
            'effort',
            'title_en',
            'is_mandatory',
        ]

    def __init__(self, instance: Any = None, data: Any = empty, **kwargs: Any) -> None:
        """Initialize the serializer."""
        super().__init__(instance, data, **kwargs)
        self._tenant_categories: Dict[int, Any] = {}

    def get_tenant_categories(self, obj: CourseOverview) -> Any:
        """Return the tenant categories."""
        tenant_id = get_tenants_by_org(obj.org)[0]

        if not tenant_id:
            return None
        if tenant_id not in self._tenant_categories:
            self._tenant_categories[tenant_id] = CourseCategories(tenant_id)

        return self._tenant_categories[tenant_id]

    def get_rating(self, obj: CourseOverview) -> Any:  # pylint: disable=no-self-use
        """Return the course rating."""
        return round(obj.rating_total / obj.rating_count if obj.rating_count else 0, 1)

    def get_effort(self, obj: CourseOverview) -> Any:  # pylint: disable=no-self-use
        """Return the course effort as entered in Studio, or None when empty."""
        return obj.effort or None

    def get_categories(self, obj: CourseOverview) -> Any:
        """Return the course categories."""
        tenant_categories = self.get_tenant_categories(obj)
        if not tenant_categories:
            return []
        return list(tenant_categories.get_categories_for_course(str(obj.id)).keys())


class CourseCreateSerializer(serializers.Serializer):
    """Serializer for course create."""
    COURSE_NUMBER_PATTERN = re.compile(r'^[a-zA-Z0-9_-]+$')
    MAX_COURSE_ID_LENGTH = 250

    tenant_id = serializers.IntegerField(
        help_text='Tenant ID for the course. Must be a valid tenant ID.',
    )
    number = serializers.CharField(help_text='Course code number, like "CS101"')
    run = serializers.CharField(help_text='Course run, like "2023_Fall"')
    display_name = serializers.CharField(
        help_text='Display name of the course.',
    )
    start = serializers.DateTimeField(
        required=False,
        help_text='Start date of the course.',
    )
    end = serializers.DateTimeField(
        required=False,
        help_text='End date of the course.',
    )
    enrollment_start = serializers.DateTimeField(
        required=False,
        help_text='Start date of the course enrollment.',
    )
    enrollment_end = serializers.DateTimeField(
        required=False,
        help_text='End date of the course enrollment.',
    )
    self_paced = serializers.BooleanField(
        default=False,
        help_text='If true, the course is self-paced. If false, the course is instructor-paced.',
    )
    invitation_only = serializers.BooleanField(
        default=False,
        help_text='If true, the course enrollment is invitation-only.',
    )
    language = serializers.ChoiceField(
        choices=[],
        required=False,
        help_text='Language code for the course, like "en" for English.',
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Initialize the serializer."""
        super().__init__(*args, **kwargs)
        self._default_org = ''
        self.fields['language'].choices = getattr(settings, 'FX_ALLOWED_COURSE_LANGUAGE_CODES', [])

    @property
    def default_org(self) -> str:
        """Get the default organization for the tenant."""
        return self._default_org

    def get_absolute_url(self) -> str | None:
        """Get the absolute URL for the course."""
        if not self.default_org:
            raise serializers.ValidationError('Default organization is not set. Call validate_tenant_id first.')

        course_id = f'course-v1:{self.default_org}+{self.validated_data["number"]}+{self.validated_data["run"]}'
        set_request_domain_by_org(self.context.get('request'), self.default_org)
        return relative_url_to_absolute_url(f'/courses/{course_id}/', self.context.get('request'))

    def validate_tenant_id(self, tenant_id: Any) -> Any:
        """Validate the tenant ID."""
        default_orgs = get_all_tenants_info().get('default_org_per_tenant', {})
        if tenant_id not in default_orgs:
            raise serializers.ValidationError(
                f'Invalid tenant_id: {tenant_id}. This tenant does not exist or is not configured properly.'
            )

        if not default_orgs[tenant_id]:
            raise serializers.ValidationError(
                f'No default organization configured for tenant_id: {tenant_id}.'
            )
        if tenant_id not in get_org_to_tenant_map().get(default_orgs[tenant_id], []):
            raise serializers.ValidationError(
                f'Invalid default organization ({default_orgs[tenant_id]}) configured for tenant ID {tenant_id}.'
            )
        self._default_org = default_orgs[tenant_id]
        return tenant_id

    def validate_number(self, value: str) -> str:
        """Validate that number matches COURSE_NUMBER_PATTERN."""
        if not self.COURSE_NUMBER_PATTERN.match(value):
            raise serializers.ValidationError(
                f'Invalid number ({value}). Only alphanumeric characters, underscores, and hyphens are allowed.'
            )
        return value

    def validate_run(self, value: str) -> str:
        """Validate that run matches COURSE_NUMBER_PATTERN."""
        if not self.COURSE_NUMBER_PATTERN.match(value):
            raise serializers.ValidationError(
                f'Invalid run ({value}). Only alphanumeric characters, underscores, and hyphens are allowed.'
            )
        return value

    def validate(self, attrs: dict) -> dict:
        """Validate the course creation data."""
        number = attrs.get('number', '')
        run = attrs.get('run', '')
        if len(f'course-v1:{self.default_org}+{number}+{run}') > self.MAX_COURSE_ID_LENGTH:
            raise serializers.ValidationError(
                f'Course ID is too long. The maximum length is {self.MAX_COURSE_ID_LENGTH} characters.'
            )

        dates = {
            'start': attrs.get('start', CourseFields.start.default),
            'end': attrs.get('end'),
            'enrollment_start': attrs.get('enrollment_start', CourseFields.enrollment_start.default),
            'enrollment_end': attrs.get('enrollment_end'),
        }
        greater_or_equal_rules = [
            ('end', 'start'),
            ('enrollment_end', 'enrollment_start'),
            ('start', 'enrollment_start'),
            ('end', 'enrollment_end'),
        ]
        for rule in greater_or_equal_rules:
            lvalue, rvalue = rule
            if dates[lvalue] and dates[rvalue] and dates[lvalue] < dates[rvalue]:
                raise serializers.ValidationError(
                    f'{lvalue} cannot be before {rvalue}. {lvalue}[{dates[lvalue]}], {rvalue}[{dates[rvalue]}]'
                )

        return attrs

    @staticmethod
    def update_course_discussions_settings(course: Any) -> None:
        """
        Add course discussion settings to the course.
        CMS References: cms.djangoapps.contentstore.utils.update_course_discussions_settings
        """
        provider = DiscussionsConfiguration.get(context_key=course.id).provider_type
        course.discussions_settings['provider_type'] = provider
        modulestore().update_item(course, course.published_by)

    @staticmethod
    def initialize_permissions(course: Any, user: get_user_model) -> None:
        """
        seeds permissions, enrolls the user, and assigns the default role for the course.

        CMS Reference: cms.djangoapps.contentstore.utils.initialize_permissions
        """
        seed_permissions_roles(course.id)
        CourseEnrollment.enroll(user, course.id)
        assign_default_role(course.id, user)

    @staticmethod
    def add_roles_and_permissions(course: Any, user: get_user_model) -> None:
        """
        Assigns instructor and staff roles and required permissions
        """
        CourseInstructorRole(course.id).add_users(user)
        add_users(user, CourseStaffRole(course.id), user)
        CourseCreateSerializer.initialize_permissions(course, user)

    def create(self, validated_data: dict) -> Any:
        """
        Create new course.

        TODO: Update code to create rerun.
        """
        user = self.context['request'].user
        tenant_id = validated_data['tenant_id']
        org = get_all_tenants_info()['default_org_per_tenant'][tenant_id]
        number = validated_data.get('number')
        run = validated_data['run']

        field_names = [
            'start',
            'end',
            'enrollment_start',
            'enrollment_end',
            'language',
            'self_paced',
            'invitation_only',
            'display_name',
        ]
        fields = {
            field_name: validated_data.get(field_name) for field_name in field_names if field_name in validated_data
        }
        # This path bypasses Studio, so it must apply the platform's catalog visibility for new courses itself
        if catalog_visibility := getattr(settings, 'NEW_COURSE_CATALOG_VISIBILITY', None):
            fields['catalog_visibility'] = catalog_visibility

        try:
            org_data = ensure_organization(org)
        except Exception as exc:
            raise serializers.ValidationError(
                'Organization does not exist. Please add the organization before proceeding.'
            ) from exc

        try:
            store = modulestore().default_modulestore.get_modulestore_type()
            with modulestore().default_store(store):
                new_course = modulestore().create_course(
                    org,
                    number,
                    run,
                    user.id,
                    fields=fields,
                )
                self.add_roles_and_permissions(new_course, user)
            add_organization_course(org_data, new_course.id)
            self.update_course_discussions_settings(new_course)
        except DuplicateCourseError as exc:
            raise serializers.ValidationError(
                f'Course with org: {org}, number: {number}, run: {run} already exists.'
            ) from exc

        return new_course

    def update(self, instance: Any, validated_data: Any) -> Any:
        """Not implemented: Update an existing object."""
        raise ValueError('This serializer does not support update.')


class LearnerCoursesDetailsSerializer(CourseDetailsBaseSerializer):
    """Serializer for learner's courses details."""
    username = serializers.CharField(source='related_username', help_text='Username of the learner')
    enrollment_date = serializers.DateTimeField(format=DEFAULT_DATETIME_FORMAT)
    last_activity = serializers.DateTimeField(format=DEFAULT_DATETIME_FORMAT)
    certificate_url = serializers.SerializerMethodField()
    certificate_status = serializers.CharField(
        allow_null=True, help_text='Raw Open edX certificate status (e.g. downloadable, notpassing); null if none',
    )
    certificate_mode = serializers.CharField(allow_null=True, help_text='Certificate mode; null if no certificate')
    certificate_grade = serializers.CharField(allow_null=True, help_text='Certificate grade; null if no certificate')
    certificate_date = serializers.DateTimeField(
        format=DEFAULT_DATETIME_FORMAT, allow_null=True, help_text='Creation date of the downloadable certificate',
    )
    progress_url = serializers.SerializerMethodField()
    grades_url = serializers.SerializerMethodField()
    progress = serializers.SerializerMethodField()
    grade = serializers.SerializerMethodField()

    class Meta:
        model = CourseOverview
        fields = CourseDetailsBaseSerializer.Meta.fields + [
            'username',
            'enrollment_date',
            'last_activity',
            'certificate_url',
            'certificate_status',
            'certificate_mode',
            'certificate_grade',
            'certificate_date',
            'progress_url',
            'grades_url',
            'progress',
            'grade',
        ]

    def __init__(self, *args: Any, **kwargs: Any):
        """Initialize the serializer."""
        super().__init__(*args, **kwargs)
        self._users: dict[int, Any] = {}

    def _get_user(self, obj: CourseOverview) -> Any:
        """Return the learner of the row, fetched once per serializer instance."""
        if obj.related_user_id not in self._users:
            self._users[obj.related_user_id] = get_user_model().objects.get(id=obj.related_user_id)
        return self._users[obj.related_user_id]

    def get_certificate_url(self, obj: CourseOverview) -> Any:
        """Return the certificate URL."""
        return get_certificate_url(self.context.get('request'), self._get_user(obj), obj.id)

    def get_progress_url(self, obj: CourseOverview) -> Any:
        """Return the certificate URL."""
        set_request_domain_by_org(self.context.get('request'), obj.org)
        return relative_url_to_absolute_url(
            f'/learning/course/{obj.id}/progress/{obj.related_user_id}/',
            self.context.get('request')
        )

    def get_grades_url(self, obj: CourseOverview) -> Any:
        """Return the certificate URL."""
        set_request_domain_by_org(self.context.get('request'), obj.org)
        return relative_url_to_absolute_url(
            f'/gradebook/{obj.id}/',
            self.context.get('request')
        )

    def get_progress(self, obj: CourseOverview) -> Any:
        """Return the completion summary, with percent = complete / (complete + incomplete + locked)."""
        progress = get_course_blocks_completion_summary(obj.id, self._get_user(obj))
        total = sum(progress.get(key, 0) for key in ('complete_count', 'incomplete_count', 'locked_count'))
        return {**progress, 'percent': round(progress.get('complete_count', 0) / total, 2) if total else None}

    def get_grade(self, obj: CourseOverview) -> Any:
        """Return the grade summary."""
        collected_block_structure = get_block_structure_manager(obj.id).get_collected()
        course_grade = CourseGradeFactory().read(
            self._get_user(obj),
            collected_block_structure=collected_block_structure
        )

        return {
            'percent': course_grade.percent,
            'letter_grade': course_grade.letter_grade,
            'is_passing': course_grade.passed,
        }


class UserRolesSerializer(LearnerBasicDetailsSerializer):
    """Serializer for user roles."""
    tenants = serializers.SerializerMethodField()
    global_roles = serializers.SerializerMethodField()

    def __init__(self, instance: Any | None = None, data: Any = empty, **kwargs: Any):
        """Initialize the serializer."""
        self._org_tenant: dict[str, list[int]] = {}
        self._roles_data: dict[Any, Any] = {}

        permission_info = kwargs['context']['request'].fx_permission_info
        self.orgs_filter = permission_info['view_allowed_any_access_orgs']
        self.permitted_tenant_ids = permission_info['view_allowed_tenant_ids_any_access']
        self.query_params = self.parse_query_params(kwargs['context']['request'].query_params)

        if instance:
            self.construct_roles_data(instance if isinstance(instance, list) else [instance])

        super().__init__(instance, data, **kwargs)

    @staticmethod
    def parse_query_params(query_params: dict[str, Any]) -> dict[str, Any]:
        """
        Parse the query parameters.

        :param query_params: The query parameters.
        :type query_params: dict[str, Any]
        """
        result = {
            'search_text': query_params.get('search_text', ''),
            'course_ids_filter': query_params[
                'only_course_ids'
            ].split(',') if query_params.get('only_course_ids') else [],
            'roles_filter': query_params.get('only_roles', '').split(',') if query_params.get('only_roles') else [],
            'include_hidden_roles': query_params.get('include_hidden_roles', '0') == '1',
        }

        if query_params.get('active_users_filter') is not None:
            result['active_filter'] = query_params['active_users_filter'] == '1'
        else:
            result['active_filter'] = None

        excluded_role_types = query_params.get('excluded_role_types', '').split(',') \
            if query_params.get('excluded_role_types') else []

        result['excluded_role_types'] = []
        if 'global' in excluded_role_types:
            result['excluded_role_types'].append(RoleType.GLOBAL)

        if 'tenant' in excluded_role_types:
            result['excluded_role_types'].append(RoleType.ORG_WIDE)

        if 'course' in excluded_role_types:
            result['excluded_role_types'].append(RoleType.COURSE_SPECIFIC)

        return result

    def get_org_tenants(self, org: str) -> list[int]:
        """
        Get the tenants for an organization.

        :param org: The organization to get the tenants for.
        :type org: str
        :return: The tenants.
        :rtype: list[int]
        """
        result = self._org_tenant.get(org)
        if not result:
            result = get_tenants_by_org(org)
            self._org_tenant[org] = result

        return result or []

    def construct_roles_data(self, users: list[get_user_model]) -> None:
        """
        Construct the roles data.

        {
            "<userID>": {
                "<tenantID>": {
                    "tenant_roles": ["<roleName>", "<roleName>"],
                    "course_roles": {
                        "<courseID>": ["<roleName>", "<roleName>"],
                        "<courseID>": ["<roleName>", "<roleName>"],
                    },
                },
                ....
            },
            ....
        }

        :param users: The user instances.
        :type users: list[get_user_model]
        """
        self._roles_data = {}
        for user in users:
            self._roles_data[user.id] = {}

        records = get_course_access_roles_queryset(
            self.orgs_filter,
            remove_redundant=True,
            users=users,
            search_text=self.query_params['search_text'],
            roles_filter=self.query_params['roles_filter'],
            active_filter=self.query_params['active_filter'],
            course_ids_filter=self.query_params['course_ids_filter'],
            excluded_role_types=self.query_params['excluded_role_types'],
            excluded_hidden_roles=not self.query_params['include_hidden_roles'],
        )

        for record in records or []:
            usr_data = self._roles_data[record.user_id]
            for tenant_id in self.get_org_tenants(record.org):
                if tenant_id not in self.permitted_tenant_ids:
                    continue

                if tenant_id not in usr_data:
                    usr_data[tenant_id] = {
                        'tenant_roles': [],
                        'course_roles': {},
                    }

                course_id = str(record.course_id) if record.course_id else None
                if course_id and course_id not in usr_data[tenant_id]['course_roles']:
                    usr_data[tenant_id]['course_roles'][course_id] = []

                if course_id:
                    usr_data[tenant_id]['course_roles'][course_id].append(record.role)
                elif record.role not in usr_data[tenant_id]['tenant_roles']:
                    usr_data[tenant_id]['tenant_roles'].append(record.role)

    @property
    def roles_data(self) -> dict[Any, Any] | None:
        """Get the roles data."""
        return self._roles_data

    def get_tenants(self, obj: get_user_model) -> Any:
        """Return the tenants."""
        return self.roles_data.get(obj.id, {}) if self.roles_data else {}

    def get_global_roles(self, obj: get_user_model) -> Any:  # pylint:disable=no-self-use
        """Return the global roles."""
        roles_dict = get_user_course_access_roles(obj)['roles']
        return [role for role in roles_dict if role in COURSE_ACCESS_ROLES_GLOBAL]

    class Meta:
        model = get_user_model()
        fields = [
            'user_id',
            'email',
            'username',
            'national_id',
            'full_name',
            'alternative_full_name',
            'global_roles',
            'tenants',
        ]


class ReadOnlySerializer(serializers.Serializer):
    """A serializer that is only used for read operations and does not require create/update methods."""

    def create(self, validated_data: Any) -> Any:
        """Not implemented: Create a new object."""
        raise ValueError('This serializer is read-only and does not support object creation.')

    def update(self, instance: Any, validated_data: Any) -> Any:
        """Not implemented: Update an existing object."""
        raise ValueError('This serializer is read-only and does not support object updates.')


class LearnerCourseProgressSerializer(ReadOnlySerializer):
    """One enrollment row of the bulk progress feed. Reads the values() rows of get_learners_progress_queryset."""
    national_id = serializers.CharField(
        source='user__extrainfo__national_id', allow_null=True, help_text='National ID of the user (if available)',
    )
    user_id = serializers.IntegerField(help_text='User ID in edx-platform')
    email = serializers.CharField(source='user__email', help_text='Email of the user')
    course_id = serializers.SerializerMethodField(help_text='Course ID')
    date_joined = serializers.DateTimeField(
        source='user__date_joined', format=DEFAULT_DATETIME_FORMAT, help_text='Date the user registered',
    )
    last_login = serializers.DateTimeField(
        source='user__last_login', format=DEFAULT_DATETIME_FORMAT, allow_null=True,
        help_text='Date the user last logged in',
    )
    course_score = serializers.FloatField(
        allow_null=True, help_text='Grade percent (0 to 1) from the persisted course grade; null if never graded',
    )
    progress = serializers.FloatField(help_text='Course completion (0 to 1); always above 0 in this feed')
    certificate_available = serializers.SerializerMethodField(help_text='True if a downloadable certificate exists')
    certificate_date = serializers.DateTimeField(
        format=DEFAULT_DATETIME_FORMAT, allow_null=True, help_text='Creation date of the downloadable certificate',
    )
    grade = serializers.CharField(
        source='letter_grade', allow_null=True,
        help_text='Letter grade as configured in the course (free text); empty when not passing, null if never graded',
    )
    passed = serializers.SerializerMethodField(help_text='True if the learner has earned a passing grade')

    def get_course_id(self, obj: dict) -> str:  # pylint: disable=no-self-use
        """Return the course ID as a string."""
        return str(obj['course_id'])

    def get_certificate_available(self, obj: dict) -> bool:  # pylint: disable=no-self-use
        """Return True if a downloadable certificate exists."""
        return obj['certificate_date'] is not None

    def get_passed(self, obj: dict) -> bool:  # pylint: disable=no-self-use
        """Return True if the learner has earned a passing grade."""
        return obj['passed_timestamp'] is not None


class LibrarySerializer(serializers.Serializer):
    """Serializer for library."""
    library_key = serializers.CharField(source='location.library_key', read_only=True)
    edited_by = serializers.IntegerField(source='_edited_by', read_only=True)
    edited_on = serializers.DateTimeField(source='_edited_on', read_only=True)
    tenant_ids = serializers.SerializerMethodField(read_only=True)
    display_name = serializers.CharField()
    tenant_id = serializers.IntegerField(write_only=True)
    number = serializers.CharField(write_only=True)

    def get_tenant_ids(self, obj: Any) -> Any:  # pylint: disable=no-self-use
        """Return the tenant IDs."""
        return get_tenants_by_org(obj.location.library_key.org)

    def validate_tenant_id(self, tenant_id: Any) -> Any:  # pylint: disable=no-self-use
        """Validate the tenant ID."""
        default_orgs = get_all_tenants_info().get('default_org_per_tenant', {})
        if tenant_id not in default_orgs:
            raise serializers.ValidationError(
                f'Invalid tenant_id: "{tenant_id}". This tenant does not exist or is not configured properly.'
            )
        if not default_orgs[tenant_id]:
            raise serializers.ValidationError(
                f'No default organization configured for tenant_id: "{tenant_id}".'
            )
        if tenant_id not in get_org_to_tenant_map().get(default_orgs[tenant_id], []):
            raise serializers.ValidationError(
                f'Invalid default organization "{default_orgs[tenant_id]}" configured for tenant ID "{tenant_id}". '
                'This organization is not associated with the tenant.'
            )
        return tenant_id

    def create(self, validated_data: Any) -> Any:
        """Create new library object."""
        user = self.context['request'].user
        tenant_id = validated_data['tenant_id']
        org = get_all_tenants_info()['default_org_per_tenant'][tenant_id]
        try:
            store = modulestore()
            with store.default_store(ModuleStoreEnum.Type.split):
                library = store.create_library(
                    org=org,
                    library=validated_data['number'],
                    user_id=user.id,
                    fields={
                        'display_name': validated_data['display_name']
                    },
                )
            # can't use auth.add_users here b/c it requires user to already have Instructor perms in this course
            CourseInstructorRole(library.location.library_key).add_users(user)
            add_users(user, CourseStaffRole(library.location.library_key), user)
            return library
        except DuplicateCourseError as exc:
            raise serializers.ValidationError(
                f'Library with org: {org} and number: {validated_data["number"]} already exists.'
            ) from exc

    def update(self, instance: Any, validated_data: Any) -> Any:
        """Not implemented: Update an existing object."""
        raise ValueError('This serializer does not support update.')

    def to_representation(self, instance: Any) -> dict:
        """Return representation."""
        instance.org = instance.location.library_key.org
        rep = super().to_representation(instance)
        return rep


class CoursesFeedbackSerializer(serializers.ModelSerializer):
    """Serializer for courses feedback."""
    course_id = serializers.SerializerMethodField()
    course_name = serializers.SerializerMethodField()
    author_username = serializers.SerializerMethodField()
    author_full_name = serializers.SerializerMethodField()
    author_altternative_full_name = serializers.SerializerMethodField()
    author_email = serializers.SerializerMethodField()

    class Meta:
        model = FeedbackCourse
        fields = (
            'id', 'course_id', 'course_name', 'author_username', 'author_full_name', 'author_altternative_full_name',
            'author_email', 'rating_content', 'feedback', 'public', 'rating_instructors', 'recommended'
        )

    def get_course_id(self, obj: FeedbackCourse) -> str:  # pylint: disable=no-self-use
        """Get course id"""
        return str(obj.course_id.id)

    def get_course_name(self, obj: FeedbackCourse) -> str:  # pylint: disable=no-self-use
        """Get course id"""
        return obj.course_id.display_name

    def get_author_username(self, obj: FeedbackCourse) -> str:  # pylint: disable=no-self-use
        """Get course id"""
        return str(obj.author.username)

    def get_author_email(self, obj: FeedbackCourse) -> str:  # pylint: disable=no-self-use
        """Get course id"""
        return str(obj.author.email)

    def get_author_full_name(self, obj: FeedbackCourse) -> str:  # pylint: disable=no-self-use
        """Return full name."""
        return extract_full_name_from_user(obj.author)

    def get_author_altternative_full_name(self, obj: FeedbackCourse) -> str:  # pylint: disable=no-self-use
        """Return alternative full name."""
        return (
            extract_arabic_name_from_user(obj.author) or
            extract_full_name_from_user(obj.author, alternative=True)
        )


class AggregatedCountsQuerySettingsSerializer(ReadOnlySerializer):
    """Serializer for aggregated counts settings."""
    aggregate_period = serializers.CharField()
    date_from = serializers.DateTimeField(format=DEFAULT_DATETIME_FORMAT)
    date_to = serializers.DateTimeField(format=DEFAULT_DATETIME_FORMAT)


class AggregatedCountsTotalsSerializer(ReadOnlySerializer):
    enrollments_count = serializers.IntegerField(required=False, allow_null=True)


class AggregatedCountsValuesSerializer(ReadOnlySerializer):
    label = serializers.CharField()
    value = serializers.IntegerField()


class AggregatedCountsAllTenantsSerializer(ReadOnlySerializer):
    enrollments_count = AggregatedCountsValuesSerializer(required=False, allow_null=True, many=True)
    totals = AggregatedCountsTotalsSerializer()


class AggregatedCountsOneTenantSerializer(AggregatedCountsAllTenantsSerializer):
    tenant_id = serializers.IntegerField()


class AggregatedCountsSerializer(ReadOnlySerializer):
    query_settings = AggregatedCountsQuerySettingsSerializer()
    all_tenants = AggregatedCountsAllTenantsSerializer()
    by_tenant = AggregatedCountsOneTenantSerializer(many=True)
    limited_access = serializers.BooleanField()


class FxPermissionInfoSerializerMixin:  # pylint: disable=too-few-public-methods
    """Mixin to add a property fx_permission_info that loads the fx_permission_info from the request context."""

    @property
    def fx_permission_info(self) -> dict[str, Any]:
        """
        Get the fx_permission_info from the request context.

        :return: The fx_permission_info dictionary.
        :rtype: dict[str, Any]
        """
        request = self.context.get('request')  # type: ignore[attr-defined]
        if not request:
            raise serializers.ValidationError('Unable to load fx_permission_info as request object is missing.')
        if not hasattr(request, 'fx_permission_info'):
            raise serializers.ValidationError('fx_permission_info is missing in the request context of the serializer!')

        return request.fx_permission_info


class FileUploadSerializer(FxPermissionInfoSerializerMixin, ReadOnlySerializer):
    """
    Serializer for handling the file upload request. It validates and serializes the input data.
    """
    file = serializers.FileField(help_text='File to be uploaded')
    slug = serializers.SlugField(help_text='File slug. Only alphanumeric characters, and underscores are allowed.')
    tenant_id = serializers.IntegerField(help_text='Tenant ID')

    def validate_tenant_id(self, value: int) -> int:
        """
        Custom validation for tenant_id to ensure that the tenant exists.
        """
        try:
            TenantConfig.objects.get(id=value)
        except TenantConfig.DoesNotExist as exc:
            raise serializers.ValidationError(f'Tenant with ID {value} does not exist.') from exc

        if value not in self.fx_permission_info['view_allowed_tenant_ids_full_access']:
            raise serializers.ValidationError(f'User does not have have required access for tenant ({value}).')

        return value


class TenantAssetSerializer(FxPermissionInfoSerializerMixin, serializers.ModelSerializer):
    """Serializer for Data Export Task"""
    file_url = serializers.SerializerMethodField()
    file = serializers.FileField(write_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(queryset=TenantConfig.objects.all(), source='tenant')

    class Meta:
        model = TenantAsset
        fields = ['id', 'tenant_id', 'slug', 'file', 'file_url', 'updated_by', 'updated_at']
        read_only_fields = ['id', 'updated_at', 'file_url', 'updated_by']

    def __init__(self, *args: Any, **kwargs: Any):
        """Override init to dynamically change fields. This change is only for swagger docs"""
        include_write_only = kwargs.pop('include_write_only', True)
        super().__init__(*args, **kwargs)
        if include_write_only is False:
            self.fields.pop('file')

    def get_unique_together_validators(self) -> list:
        """
        Overriding this method to bypass the unique_together constraint on 'tenant' and 'slug'.
        This prevents an error from being raised before reaching the create or update logic.
        """
        return []

    def validate_file(self, file: Any) -> Any:  # pylint: disable=no-self-use
        """
        Custom validation for file to ensure file extension.
        """
        file_extension = os.path.splitext(file.name)[1]
        if file_extension.lower() not in ALLOWED_FILE_EXTENSIONS:
            raise serializers.ValidationError(f'Invalid file type. Allowed types are {ALLOWED_FILE_EXTENSIONS}.')
        return file

    def validate_tenant_id(self, tenant: TenantConfig) -> int:
        """
        Custom validation for tenant to ensure that the tenant permissions.
        """
        if tenant.id not in self.fx_permission_info['view_allowed_tenant_ids_full_access']:
            template_tenant_id = get_all_tenants_info()['template_tenant']['tenant_id']
            if self.fx_permission_info['is_system_staff_user'] and template_tenant_id == tenant.id:
                return tenant
            raise serializers.ValidationError(
                f'User does not have have required access for tenant ({tenant.id}).'
            )

        return tenant

    def validate_slug(self, slug: str) -> str:
        """
        Custom validation for the slug to ensure it doesn't start with an underscore unless the user is a system staff.
        """
        if slug.startswith('_') and not self.fx_permission_info['is_system_staff_user']:
            raise serializers.ValidationError(
                'Slug cannot start with an underscore unless the user is a system staff.'
            )
        return slug

    def get_file_url(self, obj: TenantAsset) -> Any:  # pylint: disable=no-self-use
        """Return the relative serve URL for this asset's current file."""
        filename = os.path.basename(obj.file.name)
        return reverse(
            'fx_dashboard:tenant-asset-serve',
            kwargs={'tenant_id': obj.tenant_id, 'filename': filename},
        )

    def create(self, validated_data: dict) -> TenantAsset:
        """
        Override the create method to handle scenarios where a user tries to upload a new asset with the same slug
        for the same tenant. Instead of creating a new asset, the existing asset will be updated with the new file.
        """
        request = self.context.get('request')
        asset, _ = TenantAsset.objects.update_or_create(
            tenant=validated_data['tenant'], slug=validated_data['slug'],
            defaults={
                'file': validated_data['file'],
                'updated_by': request.user,
                'updated_at': now()
            }
        )
        return asset


class TenantConfigSerializer(ReadOnlySerializer):
    """Serializer for Tenant Configurations."""
    values = serializers.DictField(default=dict)
    not_permitted = serializers.ListField(child=serializers.CharField(), default=list)
    bad_keys = serializers.ListField(child=serializers.CharField(), default=list)
    revision_ids = serializers.SerializerMethodField()

    def get_revision_ids(self, obj: Any) -> Dict[str, str]:  # pylint: disable=no-self-use
        """Return the revision IDs as strings."""
        revision_ids = obj.get('revision_ids', {})
        return {key: str(value) for key, value in revision_ids.items()}

    def to_representation(self, instance: Any) -> Any:
        """Rewrite legacy CloudFront dashboard asset URLs to the LMS serve route."""
        data = super().to_representation(instance)
        data['values'] = rewrite_legacy_cloudfront_asset_urls(data.get('values', {}))
        return data


class CategorySerializer(OptionalFieldsSerializerMixin, FxPermissionInfoSerializerMixin, serializers.Serializer):
    """Serializer for course category."""
    id = serializers.CharField(read_only=True)  # pylint: disable=invalid-name
    label = serializers.DictField(child=serializers.CharField())
    courses = SerializerOptionalMethodField(field_tags=['courses', 'courses_display_names'])
    courses_display_names = SerializerOptionalMethodField(field_tags=['courses', 'courses_display_names'])
    tenant_id = serializers.IntegerField(write_only=True)

    class Meta:
        list_serializer_class = ListSerializerOptionalFields

    def __init__(self, *args: Any, **kwargs: Any):
        """Initialize the serializer and validate context."""
        super().__init__(*args, **kwargs)

        request = self.context.get('request')
        if request and request.method == 'GET':
            if 'categories' not in self.context:
                raise serializers.ValidationError('categories dictionary is missing from context')

    def get_courses(self, instance: dict) -> list:
        """Get courses for the category."""
        return self.context['categories'].get(instance['id'], {}).get('courses', [])

    def get_courses_display_names(self, instance: dict) -> dict[str, str]:
        """Get display names of courses for the category."""
        course_ids = self.context['categories'].get(instance['id'], {}).get('courses', [])
        verify_course_ids_option = self.context.get('verify_course_ids', False)

        if verify_course_ids_option:
            verify_course_ids(course_ids)

        courses = CourseOverview.objects.filter(id__in=course_ids).values('id', 'display_name')
        id_to_name = {str(course['id']): course['display_name'] for course in courses}
        if verify_course_ids_option:
            non_existent_course_ids = set(course_ids) - set(id_to_name.keys())
            if non_existent_course_ids:
                raise serializers.ValidationError(
                    f'The following course IDs do not exist: {list(non_existent_course_ids)}.'
                )

        return id_to_name

    def to_representation(self, instance: Any) -> Any:
        """Extract the category data from the context and serialize it."""
        category_data = self.context['categories'].get(instance, {})

        data = {'id': instance}
        data.update(category_data)

        return super().to_representation(data)

    def validate_tenant_id(self, value: int) -> int:
        """Validate tenant_id."""
        if value not in self.fx_permission_info['view_allowed_tenant_ids_full_access']:
            raise serializers.ValidationError(f'User does not have required access for tenant ({value}).')
        return value

    def validate_label(self, value: dict) -> dict:  # pylint: disable=no-self-use
        """Validate label is a non-empty dict."""
        if not value or not isinstance(value, dict):
            raise serializers.ValidationError('Label must be a non-empty dictionary.')
        return value

    def create(self, validated_data: dict) -> dict:
        """Create a new category."""
        tenant_id = validated_data['tenant_id']
        label = validated_data['label']

        category_manager = CourseCategories(tenant_id, open_as_read_only=False)
        category_name = category_manager.add_category(label=label, courses=[])
        category_manager.save()

        return {
            'id': category_name,
            'tenant_id': tenant_id,
            'label': label,
        }

    def update(self, instance: dict, validated_data: dict) -> dict:
        """Update an existing category."""
        raise ValueError('This serializer does not support update. Use partial_update (PATCH) instead.')


class CategoryUpdateSerializer(FxPermissionInfoSerializerMixin, ReadOnlySerializer):
    """Serializer for updating course category."""
    label = serializers.DictField(child=serializers.CharField(), required=False)
    courses = serializers.ListField(child=serializers.CharField(), required=False)

    def validate_label(self, value: dict) -> dict:  # pylint: disable=no-self-use
        """Validate label is a non-empty dict."""
        if not value or not isinstance(value, dict):
            raise serializers.ValidationError('Label must be a non-empty dictionary.')
        return value

    def validate_courses(self, value: list) -> list:  # pylint: disable=no-self-use
        """Validate courses is a list."""
        verify_course_ids(value)

        courses_qs = CourseOverview.objects.filter(id__in=value).values_list('id', flat=True)
        courses = [str(course_id) for course_id in courses_qs]
        invalid_courses = []
        for course_id in value:
            if course_id not in courses:
                invalid_courses.append(course_id)
        if invalid_courses:
            raise serializers.ValidationError(f'The following course IDs are invalid: {invalid_courses}.')
        return value


class CategoriesOrderSerializer(FxPermissionInfoSerializerMixin, ReadOnlySerializer):
    """Serializer for updating categories order."""
    tenant_id = serializers.IntegerField(required=True)
    categories = serializers.ListField(child=serializers.CharField(), required=True)

    def validate_tenant_id(self, value: int) -> int:
        """Validate tenant_id."""
        if value not in self.fx_permission_info['view_allowed_tenant_ids_full_access']:
            raise serializers.ValidationError(f'User does not have required access for tenant ({value}).')
        return value

    def validate_categories(self, value: list) -> list:  # pylint: disable=no-self-use
        """Validate categories is a non-empty list."""
        if not value or not isinstance(value, list):
            raise serializers.ValidationError('Categories must be a non-empty list.')
        return value


class CourseCategoriesSerializer(ReadOnlySerializer):
    """Serializer for assigning categories to a course."""
    categories = serializers.ListField(child=serializers.CharField(), required=True)


class CourseCertificatesSerializer(ReadOnlySerializer):
    """Serializer for enabling or disabling certificates of a course."""
    enabled = serializers.BooleanField(required=True)


class CourseLearnerMetaSerializer(ReadOnlySerializer):
    """Serializer for setting the level, learning mode, English title and mandatory flag of a course."""
    level = serializers.ChoiceField(choices=CourseLearnerMeta.LEVEL_CHOICES, allow_null=True, required=True)
    learning_mode = serializers.ChoiceField(
        choices=CourseLearnerMeta.LEARNING_MODE_CHOICES, allow_null=True, required=True,
    )
    title_en = serializers.CharField(max_length=255, allow_null=True, allow_blank=True, required=False)
    is_mandatory = serializers.BooleanField(required=False)


class LearnerUnenrollSerializer(FxPermissionInfoSerializerMixin, serializers.Serializer):
    """
    Serializer for unenrolling a learner from a course.
    Accepts user_key which can be a user ID, username, or email to identify the user.
    """
    user_key = serializers.CharField(
        required=True,
        help_text='User identifier: can be user ID, username, or email'
    )
    course_id = serializers.CharField(
        required=True,
        help_text='Course ID from which to unenroll the learner'
    )
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text='Optional reason for unenrollment'
    )

    def validate_course_id(self, value: str) -> CourseLocator:  # pylint: disable=no-self-use
        """Validate and convert course_id to CourseLocator."""
        try:
            course_key = CourseLocator.from_string(value)
        except InvalidKeyError as exc:
            raise serializers.ValidationError(f'Invalid course ID format: {value}') from exc

        return course_key

    def get_user(self) -> get_user_model:
        """Get the user based on provided identifier."""
        user_key = self.validated_data.get('user_key')
        user_info = get_user_by_key(user_key)
        if not user_info['user']:
            raise serializers.ValidationError(
                f"({user_info['error_code']}): Invalid user: {user_info['error_message']}"
            )

        return user_info['user']

    def unenroll(self) -> dict:
        """
        Unenroll the user from the course.
        :return: Dictionary with success status and message
        :rtype: dict
        """
        user = self.get_user()
        course_key = self.validated_data['course_id']

        try:
            enrollment = CourseEnrollment.objects.get(
                user=user,
                course_id=course_key
            )
        except CourseEnrollment.DoesNotExist as exc:
            raise serializers.ValidationError(
                f'User {user.username} is not enrolled in course {course_key}'
            ) from exc

        if not enrollment.is_active:
            raise serializers.ValidationError(
                f'User {user.username} is already unenrolled from course {course_key}'
            )

        CourseEnrollment.unenroll(user, course_key)

        return {
            'success': True,
            'message': f'Successfully unenrolled {user.username} from {course_key}',
            'user_id': user.id,
            'username': user.username,
            'course_id': str(course_key),
        }

    def create(self, validated_data: Any) -> Any:
        """Not implemented: Create is handled by unenroll method."""
        raise ValueError('Use unenroll() method instead of create().')

    def update(self, instance: Any, validated_data: Any) -> Any:
        """Not implemented: Update an existing object."""
        raise ValueError('This serializer does not support update.')


class ReportDateFilterSerializer(ReadOnlySerializer):
    """Serializer for report date filters."""
    date_from = serializers.DateField(
        required=False,
        input_formats=['%Y-%m-%d'],
    )
    date_to = serializers.DateField(
        required=False,
        input_formats=['%Y-%m-%d'],
    )


class PaymentOrderV2Serializer(ModelSerializerOptionalFields):
    """Flat Cart-based serializer for payment orders v2.

    Inlines learner fields on each order and exposes invoice details as
    `invoice_id` / `invoice_url`.
    """
    user_id = serializers.SerializerMethodField(help_text='User ID in edx-platform')
    full_name = serializers.SerializerMethodField(help_text='Full name of the user')
    alternative_full_name = serializers.SerializerMethodField(help_text='Arabic name (if available)')
    username = serializers.SerializerMethodField(help_text='Username of the user in edx-platform')
    national_id = serializers.SerializerMethodField(help_text='National ID of the user (if available)')
    email = serializers.SerializerMethodField(help_text='Email of the user in edx-platform')
    mobile_no = serializers.SerializerMethodField(help_text='Mobile number of the user (if available)')
    created_at = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    paid_at = serializers.SerializerMethodField()
    invoice_id = serializers.SerializerMethodField()
    invoice_url = serializers.SerializerMethodField()
    transaction_id = serializers.SerializerMethodField(help_text='HyperPay payment id (null for manual payments)')

    class Meta:
        model = Cart
        fields = [
            'id',
            'user_id',
            'full_name',
            'alternative_full_name',
            'username',
            'national_id',
            'email',
            'mobile_no',
            'status',
            'created_at',
            'total',
            'currency',
            'paid_at',
            'invoice_id',
            'invoice_url',
            'transaction_id',
        ]

    def _get_user(self, obj: Any = None) -> Any:  # pylint: disable=no-self-use
        """Return the User attached to the Cart."""
        return obj.user if obj is not None else None

    def _get_profile_field(self: Any, obj: Any, field_name: str) -> Any:
        """Get the profile field value."""
        user = self._get_user(obj)
        return getattr(user.profile, field_name) if hasattr(user, 'profile') and user.profile else None

    def _get_extra_field(self: Any, obj: Any, field_name: str) -> Any:
        """Get the extra field value."""
        user = self._get_user(obj)
        return getattr(user.extrainfo, field_name) if hasattr(user, 'extrainfo') and user.extrainfo else None

    def get_user_id(self, obj: Any) -> int:
        """Return user ID."""
        return self._get_user(obj).id

    def get_email(self, obj: Any) -> str:
        """Return user email."""
        return self._get_user(obj).email

    def get_username(self, obj: Any) -> str:
        """Return username."""
        return self._get_user(obj).username

    def get_national_id(self, obj: Any) -> Any:
        """Return national ID."""
        return self._get_extra_field(obj, 'national_id')

    def get_full_name(self, obj: Any) -> Any:
        """Return full name."""
        return extract_full_name_from_user(self._get_user(obj))

    def get_alternative_full_name(self, obj: Any) -> Any:
        """Return alternative full name."""
        return (
            extract_arabic_name_from_user(self._get_user(obj)) or
            extract_full_name_from_user(self._get_user(obj), alternative=True)
        )

    def get_mobile_no(self, obj: Any) -> Any:
        """Return mobile number."""
        return self._get_profile_field(obj, 'phone_number')

    def _get_invoice(self, obj: Any) -> Any:  # pylint: disable=no-self-use
        """Return the latest invoice attached to the Cart, or None."""
        return obj.invoices.first()

    def get_created_at(self, obj: Any) -> Any:  # pylint: disable=no-self-use
        """Return ISO-formatted created_at."""
        return dt_to_str(obj.created_at)

    def get_total(self, obj: Any) -> Any:  # pylint: disable=no-self-use
        """Return the cart total as a float."""
        total = obj.total
        return float(total) if total is not None else None

    def get_currency(self, obj: Any) -> Any:
        """Return the currency from the cart's invoice."""
        invoice = self._get_invoice(obj)
        return invoice.currency if invoice else None

    def get_paid_at(self, obj: Any) -> Any:
        """Return the invoice's paid date, or None when no invoice is attached."""
        invoice = self._get_invoice(obj)
        return dt_to_str(invoice.paid_at) if invoice else None

    def get_invoice_id(self, obj: Any) -> Any:
        """Return the invoice number, or None when no invoice is attached."""
        invoice = self._get_invoice(obj)
        return invoice.invoice_number if invoice else None

    def get_invoice_url(self, obj: Any) -> Any:
        """Build the invoice URL as a tenant-relative path."""
        invoice_id = self.get_invoice_id(obj)
        if not invoice_id:
            return None
        return f'/payment/v1/invoice/{invoice_id}/'

    def get_transaction_id(self, obj: Any) -> Any:
        """Return the payment gateway's transaction id, or None for a manual payment or no invoice."""
        invoice = self._get_invoice(obj)
        transaction = invoice.related_transaction if invoice else None
        return transaction.gateway_transaction_id if transaction else None


class PaymentInvoiceSerializer(serializers.Serializer):  # pylint: disable=abstract-method
    """Serializer for one paid invoice with its items, buyer, seller identity, and payment reference."""
    BUYER_FIELDS = ['user_id', 'username', 'full_name', 'alternative_full_name', 'national_id', 'email']

    invoice_number = serializers.CharField()
    status = serializers.CharField()
    paid_at = serializers.SerializerMethodField()
    currency = serializers.CharField()
    gross_total = serializers.FloatField()
    discount_total = serializers.FloatField()
    tax_total = serializers.FloatField()
    total = serializers.FloatField()
    tenant_id = serializers.SerializerMethodField()
    seller = serializers.SerializerMethodField()
    buyer = serializers.SerializerMethodField()
    items = serializers.SerializerMethodField()
    payment = serializers.SerializerMethodField()
    invoice_url = serializers.SerializerMethodField()

    def _get_tenant_configs(self, tenant_ids: List[int]) -> Dict[int, dict]:
        """Return the lms_configs of the given tenants, cached on the serializer context."""
        cache = self.context.setdefault('tenant_lms_configs', {})
        missing = [tenant_id for tenant_id in tenant_ids if tenant_id not in cache]
        if missing:
            cache.update(dict(TenantConfig.objects.filter(id__in=missing).values_list('id', 'lms_configs')))
        return {tenant_id: cache.get(tenant_id) or {} for tenant_id in tenant_ids}

    def get_tenant_id(self, obj: Any) -> int | None:
        """
        Return the tenant that issued the invoice: among the tenants of the course's org, the one whose
        invoice_prefix starts the invoice number, else the only tenant of the org. None when undecidable.
        """
        item = next(iter(obj.items.all()), None)
        catalogue_item = item.cart_item.catalogue_item if item and item.cart_item else None
        if not catalogue_item:
            return None
        try:
            org = CourseLocator.from_string(catalogue_item.item_ref_id).org
        except InvalidKeyError:
            return None

        tenant_ids = get_tenants_by_org(str(org))
        prefix = obj.invoice_number.rsplit('-', 1)[0]
        for tenant_id, lms_configs in self._get_tenant_configs(tenant_ids).items():
            payments_settings = lms_configs.get('ZEITLABS_PAYMENTS_SETTINGS') or {}
            if payments_settings.get('invoice_prefix') == prefix:
                return tenant_id
        return tenant_ids[0] if len(tenant_ids) == 1 else None

    def get_seller(self, obj: Any) -> Dict[str, Any]:
        """Return the seller identity from the issuing tenant's current payments settings."""
        tenant_id = self.get_tenant_id(obj)
        lms_configs = self._get_tenant_configs([tenant_id])[tenant_id] if tenant_id else {}
        payments_settings = lms_configs.get('ZEITLABS_PAYMENTS_SETTINGS') or {}
        return {
            'organization': payments_settings.get('organization'),
            'tax_number': payments_settings.get('customer_number'),
        }

    def get_paid_at(self, obj: Any) -> Any:  # pylint: disable=no-self-use
        """Return ISO-formatted paid_at."""
        return dt_to_str(obj.paid_at)

    def get_buyer(self, obj: Any) -> Dict[str, Any]:
        """Return the buyer's learner fields, using the same logic as the orders v2 API."""
        order_serializer = PaymentOrderV2Serializer(context=self.context)
        return {field: getattr(order_serializer, f'get_{field}')(obj.cart) for field in self.BUYER_FIELDS}

    def get_items(self, obj: Any) -> List[Dict[str, Any]]:  # pylint: disable=no-self-use
        """Return the invoice items."""
        result = []
        for item in obj.items.all():
            catalogue_item = item.cart_item.catalogue_item if item.cart_item else None
            result.append({
                'sku': catalogue_item.sku if catalogue_item else None,
                'title': catalogue_item.title if catalogue_item else None,
                'course_id': catalogue_item.item_ref_id if catalogue_item else None,
                'original_price': float(item.original_price),
                'discount_amount': float(item.discount_amount),
                'tax_amount': float(item.tax_amount),
                'price': float(item.price),
                'quantity': item.quantity,
            })
        return result

    def get_payment(self, obj: Any) -> Dict[str, Any]:  # pylint: disable=no-self-use
        """Return the payment reference; gateway is 'manual' when no gateway transaction is attached."""
        transaction = obj.related_transaction
        return {
            'gateway': transaction.gateway if transaction else 'manual',
            'method': transaction.method if transaction else None,
            'transaction_id': transaction.gateway_transaction_id if transaction else None,
        }

    def get_invoice_url(self, obj: Any) -> str:  # pylint: disable=no-self-use
        """Build the invoice URL as a tenant-relative path."""
        return f'/payment/v1/invoice/{obj.invoice_number}/'
