"""Constants for the FutureX Open edX Extensions app."""
from openedx.core.lib.api.authentication import BearerAuthentication
from rest_framework.authentication import SessionAuthentication

CACHE_NAME_ALL_COURSE_ORG_FILTER_LIST = 'fx_course_org_filter_list'
CACHE_NAME_ALL_TENANTS_INFO = 'fx_tenants_info_v3'
CACHE_NAME_ALL_VIEW_ROLES = 'fx_view_roles'
CACHE_NAME_ORG_TO_TENANT_MAP = 'fx_org_to_tenant_mapping'
CACHE_NAME_USER_COURSE_ACCESS_ROLES = 'fx_user_course_access_roles'
CACHE_NAME_LIVE_STATISTICS_PER_TENANT = 'fx_live_statistics_per_tenant'
CACHE_NAME_CONFIG_ACCESS_CONTROL = 'fx_config_access_control'
CACHE_NAME_TENANT_READABLE_LMS_CONFIG = 'fx_config_tenant_lms_config'
CACHE_NAME_COURSES_RATINGS = 'fx_courses_ratings'
CACHE_NAME_LEARNER_THEME_SHELL = 'fx_learner_theme_shell'
CACHE_NAME_LEARNER_THEME_CATALOG = 'fx_learner_theme_catalog'
CACHE_NAME_ALL_EXTENDED_PROFILE_FIELDS = 'fx_extended_profile_fields'

CACHE_NAMES = {
    CACHE_NAME_ALL_COURSE_ORG_FILTER_LIST: {
        'short_description': 'Course Organization Filter',
        'long_description': 'List of all course org filter for all tenants',
    },
    CACHE_NAME_ALL_TENANTS_INFO: {
        'short_description': 'Tenants Info',
        'long_description': 'Basic information about all tenants',
    },
    CACHE_NAME_ALL_VIEW_ROLES: {
        'short_description': 'View Accessible Roles',
        'long_description': 'Information about accessible roles for all supported views',
    },
    CACHE_NAME_ORG_TO_TENANT_MAP: {
        'short_description': 'Organization to Tenant Mapping',
        'long_description': 'Mapping of organization to tenant',
    },
    CACHE_NAME_ALL_EXTENDED_PROFILE_FIELDS: {
        'short_description': 'Custom Registration Fields',
        'long_description': 'Names of the custom registration fields (extended_profile_fields) of all tenants',
    },
}

CLICKHOUSE_FX_BUILTIN_ORG_IN_TENANTS = '__orgs_of_tenants__'
CLICKHOUSE_FX_BUILTIN_CA_USERS_OF_TENANTS = '__ca_users_of_tenants__'

CLICKHOUSE_QUERY_SLUG_PATTERN = r'[a-z0-9_\-.]+'

ID_PART = r'[a-zA-Z0-9_\-]+'
ID_RUN = r'[a-zA-Z0-9_.\-]+'
COURSE_ID_REGX = \
    fr'(?P<course_id>course-v1:(?P<org>{ID_PART})\+(?P<course>{ID_PART})\+(?P<run>{ID_RUN}))'
COURSE_ID_REGX_EXACT = rf'^{COURSE_ID_REGX}$'

LIBRARY_ID_REGX = \
    fr'(?P<library_id>library-v1:(?P<org>{ID_PART})\+(?P<code>{ID_PART}))'
LIBRARY_ID_REGX_EXACT = rf'^{LIBRARY_ID_REGX}$'

COURSE_STATUSES = {
    'active': 'active',
    'archived': 'archived',
    'upcoming': 'upcoming',
}

COURSE_STATUS_SELF_PREFIX = 'self_'

RATING_RANGE = range(1, 6)  # Course ratings from 1 to 5 stars

COURSE_CREATOR_ROLE_TENANT = 'org_course_creator_group'
COURSE_CREATOR_ROLE_GLOBAL = 'course_creator_group'
COURSE_SUPPORT_ROLE_GLOBAL = 'support'
COURSE_FX_API_ACCESS_ROLE = 'fx_api_access'
COURSE_FX_API_ACCESS_ROLE_GLOBAL = 'fx_api_access_global'

COURSE_ACCESS_ROLES_SUPPORTED_BUT_HIDDEN = [
    COURSE_FX_API_ACCESS_ROLE,
    COURSE_FX_API_ACCESS_ROLE_GLOBAL,
]

COURSE_ACCESS_ROLES_USER_VIEW_MAPPING = [
    COURSE_FX_API_ACCESS_ROLE,
    COURSE_FX_API_ACCESS_ROLE_GLOBAL
]

COURSE_ACCESS_ROLES_COURSE_ONLY = [
    'beta_testers',
    'ccx_coach',
    'finance_admin',
]
COURSE_ACCESS_ROLES_TENANT_ONLY = [
    COURSE_CREATOR_ROLE_TENANT,
]

COURSE_ACCESS_ROLES_STAFF_EDITOR = 'staff'
COURSE_TEAM_ROLES = ['staff', 'instructor']  # Studio's course team: "Staff" and "Admin"
COURSE_ACCESS_ROLES_LIBRARY_USER = 'library_user'

COURSE_ACCESS_ROLES_TENANT_OR_COURSE = [
    'data_researcher',
    'instructor',
    'limit-staff',
    COURSE_ACCESS_ROLES_LIBRARY_USER,
    COURSE_ACCESS_ROLES_STAFF_EDITOR,
    COURSE_FX_API_ACCESS_ROLE,
]
COURSE_ACCESS_ROLES_GLOBAL = [
    COURSE_CREATOR_ROLE_GLOBAL,
    COURSE_SUPPORT_ROLE_GLOBAL,
    COURSE_FX_API_ACCESS_ROLE_GLOBAL,
]

COURSE_ACCESS_ROLES_SUPPORTED_EDIT = list(set(
    COURSE_ACCESS_ROLES_COURSE_ONLY +
    COURSE_ACCESS_ROLES_TENANT_ONLY +
    COURSE_ACCESS_ROLES_TENANT_OR_COURSE
) - set(COURSE_ACCESS_ROLES_SUPPORTED_BUT_HIDDEN))

COURSE_ACCESS_ROLES_SUPPORTED_READ = list(
    set(COURSE_ACCESS_ROLES_SUPPORTED_EDIT + COURSE_ACCESS_ROLES_GLOBAL) |
    set(COURSE_ACCESS_ROLES_SUPPORTED_BUT_HIDDEN)
)

COURSE_ACCESS_ROLES_ACCEPT_COURSE_ID = COURSE_ACCESS_ROLES_COURSE_ONLY + COURSE_ACCESS_ROLES_TENANT_OR_COURSE

COURSE_ACCESS_ROLES_UNSUPPORTED = [
    'sales_admin',  # won't be supported, looks like a deprecated role, there is no useful code for it
]

COURSE_ACCESS_ROLES_ALL = \
    COURSE_ACCESS_ROLES_SUPPORTED_READ + \
    COURSE_ACCESS_ROLES_UNSUPPORTED

COURSE_ACCESS_ROLES_MAX_USERS_PER_OPERATION = 20

USER_KEY_TYPE_ID = 'ID'
USER_KEY_TYPE_USERNAME = 'username'
USER_KEY_TYPE_EMAIL = 'email'
USER_KEY_TYPE_NOT_ID = 'username/email'

CSV_TASK_LIMIT_PER_USER = 3

FX_VIEW_DEFAULT_AUTH_CLASSES = [SessionAuthentication, BearerAuthentication]

KEY_TYPE_MAP = {
    'string': str,
    'integer': int,
    'boolean': bool,
    'dict': dict,
    'list': list,
}

ALLOWED_FILE_EXTENSIONS = ['.png', '.jpeg', '.jpg', '.ico', '.svg', '.css']

CSV_EXPORT_UPLOAD_DIR = 'exported_files'
CONFIG_FILES_UPLOAD_DIR = 'config_files'

LEARNER_THEME_ALLOWED_KEY = 'learner_theme_allowed'
LEARNER_THEME_ENABLED_KEY = 'learner_theme_enabled'
LEARNER_THEME_ALLOWED_PATH = 'theme_v2.learner_theme.allowed'
LEARNER_THEME_ENABLED_PATH = 'theme_v2.learner_theme.enabled'
LEARNER_THEME_NAME = 'fx-learner'
LEARNER_THEME_PARENT_NAME = 'indigo'
LEARNER_THEME_SWITCHABLE_THEMES = [LEARNER_THEME_PARENT_NAME, LEARNER_THEME_NAME]
LEARNER_THEME_MFE_FLAG = 'FX_LEARNER_THEME'
LEARNER_THEME_MFE_URLS = {
    'LEARNER_HOME_MICROFRONTEND_URL': '/learner/my',
    'PROFILE_MICROFRONTEND_URL': '/learner/profile/u/',
    'ACCOUNT_MICROFRONTEND_URL': '/learner/profile',
}
LEARNER_THEME_LEARNER_HOME_FLAG = 'ENABLE_LEARNER_HOME_MFE'
LEARNER_THEME_SAVED_KEY = 'FX_LEARNER_THEME_SAVED'
LEARNER_THEME_INTERACTIVE_COLOR_KEY = 'interactive_color'
LEARNER_THEME_SAVED_INTERACTIVE_COLOR_KEY = 'THEME_OPTIONS.interactive_color'
LEARNER_THEME_DEFAULT_BRAND_COLOR = '#1B8354'
# Primary colours the dashboard's theme designer saves by itself (lower case): not a tenant choice
LEARNER_THEME_STOCK_PRIMARY_COLORS = ['#4600c7']

# Per-tenant custom registration fields: the four lms_configs keys read by the registration form
REG_FIELDS_NAMES_KEY = 'extended_profile_fields'
REG_FIELDS_VISIBILITY_KEY = 'REGISTRATION_EXTRA_FIELDS'
REG_FIELDS_OPTIONS_KEY = 'EXTRA_FIELD_OPTIONS'
REG_FIELDS_TRANSLATIONS_KEY = 'extended_profile_fields_translations'
REG_FIELDS_LANGUAGES = ['ar', 'en']
REG_FIELDS_NAME_PATTERN = r'^[a-z][a-z0-9_]{1,63}$'
REG_FIELDS_MAX_FIELDS = 20
REG_FIELDS_MAX_OPTIONS = 300
# Stock registration fields and custom_reg_form.ExtraInfo fields: never usable as a custom field name
REG_FIELDS_RESERVED_NAMES = [
    'allow_newsletter_emails', 'arabic_first_name', 'arabic_last_name', 'arabic_name', 'city', 'confirm_email',
    'country', 'email', 'first_name', 'gender', 'goals', 'honor_code', 'is_phone_validated', 'last_name',
    'level_of_education', 'mailing_address', 'name', 'national_id', 'occupation', 'password', 'phone_number',
    'sector', 'specific_sector', 'terms_of_service', 'username', 'year_of_birth',
]
