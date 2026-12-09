"""Tests for the learner theme helpers"""
# pylint: disable=too-many-lines
import copy
import datetime
import re
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from common.djangoapps.course_modes.models import CourseMode
from common.djangoapps.student.models import CourseEnrollment
from completion_aggregator.models import Aggregator
from custom_reg_form.models import ExtraInfo
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import override_settings
from django.utils import timezone
from eox_tenant.models import TenantConfig
from opaque_keys.edx.keys import CourseKey
from openedx.core.djangoapps.content.course_overviews.models import CourseOverview
from social_django.models import UserSocialAuth

from futurex_openedx_extensions.helpers import learner_theme as lt
from futurex_openedx_extensions.helpers.exceptions import FXCodedException, FXExceptionCodes
from futurex_openedx_extensions.helpers.models import CourseCertificateIssuance, CourseLearnerMeta

TENANT1_COURSES = {
    'course-v1:Org1+1+1',
    'course-v1:ORG1+2+2', 'course-v1:ORG1+3+3', 'course-v1:ORG1+4+4', 'course-v1:ORG1+5+5',
    'course-v1:ORG2+1+1', 'course-v1:ORG2+2+2', 'course-v1:ORG2+3+3', 'course-v1:ORG2+4+4',
    'course-v1:ORG2+5+5', 'course-v1:ORG2+6+6', 'course-v1:ORG2+7+7',
}

PROGRAM_KEYS = {
    'id', 'title', 'title_en', 'image_url', 'about_url', 'effort_hours', 'units', 'level', 'learning_mode',
    'is_mandatory', 'has_certificate', 'category_ids', 'status', 'start_date', 'enrolled', 'price', 'currency',
}


def _request(domain='s1.sample.com', user=None):
    """Return a request-like object for the helpers"""
    return Mock(site=Mock(domain=domain), user=user or AnonymousUser(), scheme='https')


def _set_lms_configs(tenant_id, **values):
    """Merge values into the tenant's lms_configs"""
    tenant = TenantConfig.objects.get(id=tenant_id)
    tenant.lms_configs.update(values)
    tenant.save()


@pytest.mark.django_db
@pytest.mark.parametrize('request_obj, expected', [
    (Mock(site=Mock(domain='s1.sample.com')), 1),
    (Mock(site=Mock(domain='s3.sample.com')), 3),
    (Mock(site=Mock(domain='unknown.sample.com')), None),
    (Mock(site=None), None),
    (Mock(spec=[]), None),
])
def test_get_request_tenant_id(request_obj, expected, base_data):  # pylint: disable=unused-argument
    """Verify the tenant is taken from the request's site"""
    assert lt.get_request_tenant_id(request_obj) == expected


@pytest.mark.parametrize('link, expected', [
    ({'page': 'home'}, '/'),
    ({'page': 'about-us'}, '/about'),
    ({'page': 'external_link', 'custom_url': 'https://x.sa'}, 'https://x.sa'),
    ({'page': 'external_link'}, None),
    ({'page': 'external_link', 'custom_url': 'javascript:alert(1)'}, None),
    ({'page': 'external_link', 'custom_url': '//evil.sa'}, None),
    ({'page': 'custom-page-1'}, '/p/my-page'),
    ({'page': 'custom_page_1'}, '/p/my-page'),
    ({'page': 'nothing'}, None),
    ({}, None),
    ('not a dict', None),
    (None, None),
])
def test_resolve_link(link, expected):
    """Verify links resolve like the theme's get_fx_link_sections"""
    assert lt.resolve_link(link, {'custom_page_1': 'my-page'}) == expected


@pytest.mark.parametrize('url, expected', [
    ('/courses', '/courses'),
    ('  /courses  ', '/courses'),
    ('#top', '#top'),
    ('http://x.sa/a?b=1', 'http://x.sa/a?b=1'),
    ('HTTPS://x.sa', 'HTTPS://x.sa'),
    ('mailto:help@x.sa', 'mailto:help@x.sa'),
    ('tel:+966500000000', 'tel:+966500000000'),
    ('javascript:alert(1)', None),
    (' JavaScript:alert(1)', None),
    ('java\tscript:alert(1)', None),
    ('data:text/html;base64,AAAA', None),
    ('vbscript:x', None),
    ('//evil.sa', None),
    ('/\\evil.sa', None),
    ('x.sa/page', 'https://x.sa/page'),
    ('www.example.sa', 'https://www.example.sa'),
    ('  www.example.sa  ', 'https://www.example.sa'),
    ('example.com/path?a=1', 'https://example.com/path?a=1'),
    ('x.com/name', 'https://x.com/name'),
    ('sub.domain.org:8443/x', 'https://sub.domain.org:8443/x'),
    ('JaVaScRiPt:x', None),
    ('data:text/html,x', None),
    ('//evil.com', None),
    ('/\\evil.com', None),
    ('www.exa mple.sa', None),
    ('www.example.sa\n/x', None),
    ('www.example.sa\x00', None),
    ('javascript:alert(1).com', None),
    ('user@example.com', None),
    ('faq', None),
    ('example.com:alert(1)', None),
    ('localhost:8000', None),
    ('example.com/a b', None),
    ('example.com/a\u00a0b', None),
    ('a.b:\u0668\u0660', None),
    ('http://[bad', None),
    ('', None),
    ('   ', None),
    (None, None),
    (5, None),
    ({'page': 'home'}, None),
])
def test_safe_url(url, expected):
    """Verify only site-relative paths, anchors, http(s), mailto and tel survive, and a bare host gets https://"""
    assert lt.safe_url(url) == expected


@pytest.mark.parametrize('visual_identity, expected', [
    ({'colors': [{'color_type': 'primary_color', 'hex': '#0a7d4f'}]}, '#0a7d4f'),
    ({'colors': [{'color_type': 'primary_color', 'hex': '#FFF'}]}, '#FFF'),
    ({'colors': [
        {'color_type': 'heading_color', 'hex': '#111111'}, 'bad', None,
        {'color_type': 'primary_color', 'hex': '#222222'},
        {'color_type': 'primary_color', 'hex': 'red;} body{display:none'},
    ]}, '#222222'),
    ({'colors': [{'color_type': 'primary_color', 'hex': 'red'}]}, None),
    ({'colors': [{'color_type': 'primary_color', 'hex': 123456}]}, None),
    ({'colors': [{'color_type': 'primary_color'}]}, None),
    ({'colors': [{'color_type': 'button_color', 'hex': '#333333'}]}, None),
    ({'colors': 'not a list'}, None),
    ({}, None),
    (None, None),
    ('not a dict', None),
])
def test_get_brand_color(visual_identity, expected):
    """Verify the brand colour is the tenant's valid primary colour, read like the theme's head-extra"""
    assert lt.get_brand_color(visual_identity) == expected


@pytest.mark.parametrize('visual_identity, expected', [
    ({'colors': [{'color_type': 'primary_color', 'hex': '#0a7d4f'}]}, '#0a7d4f'),
    ({'colors': [{'color_type': 'primary_color', 'hex': '#0A7D4F'}]}, '#0A7D4F'),
    ({'colors': [{'color_type': 'primary_color', 'hex': '#Fa0'}]}, '#FFaa00'),
    ({'colors': [{'color_type': 'primary_color', 'hex': '#4600C7'}]}, '#1B8354'),
    ({'colors': [{'color_type': 'primary_color', 'hex': '#4600c7'}]}, '#1B8354'),
    ({'colors': [{'color_type': 'primary_color', 'hex': '#4600C8'}]}, '#4600C8'),
    ({'colors': [{'color_type': 'primary_color', 'hex': 'red'}]}, '#1B8354'),
    ({'colors': [{'color_type': 'button_color', 'hex': '#3b85ff'}]}, '#1B8354'),
    ({}, '#1B8354'),
    (None, '#1B8354'),
])
def test_get_effective_brand_color(visual_identity, expected):
    """
    Verify the learner pages' colour: the tenant's own primary colour as 6-digit hex, else the design colour; a
    stock default of the theme designer is not the tenant's own
    """
    assert lt.get_effective_brand_color(visual_identity) == expected


FULL_THEME_CONFIG = {
    'PLATFORM_NAME': 'Platform',
    'logo_image_url': 'https://cdn.sample.com/logo.png',
    'THEME_OPTIONS': {'theme': {'name': 'fx-learner', 'parent': 'indigo'}},
    'theme_v2': {
        'learner_theme': {'allowed': True, 'enabled': True},
        'visual_identity': {'colors': [{'color_type': 'primary_color', 'hex': '#0a7d4f'}]},
        'custom_pages': [{'key': 'custom_page_1', 'url_slug': 'guide'}, {'key': 'broken'}, 'bad'],
        'platform_settings': {
            'site_name': {'ar': 'منصة', 'en': ''},
            'language': {'languages': ['ar', 'en'], 'default_language': 'ar'},
        },
        'entity_identity': {
            'short_name': {'ar': 'هيئة', 'en': 'Authority'},
            'parent_org': {'ar': 'وزارة'},
            'site_label': {'ar': 'الموقع', 'en': 'Website'},
            'site_url': 'https://entity.sa',
            'help_link': {'page': 'custom-page-1'},
        },
        'header': {'sections': [
            {'page': 'courses', 'link_title': {'ar': 'البرامج', 'en': 'Programs'}, 'new_tab': False},
            {'page': 'invalid', 'link_title': {'en': 'Gone'}},
            {'page': 'external_link', 'custom_url': 'https://x.sa', 'link_title': {'en': 'X'}, 'new_tab': True},
        ]},
        'footer': {
            'sections': [{'page': 'terms', 'link_title': {'en': 'Terms'}}],
            'social_media_links': [{'provider': 'x', 'value': 'https://x.com/a'}, {'provider': 'facebook'}, 'bad'],
            'copyrights_text': {'ar': 'حقوق', 'en': 'Rights'},
        },
    },
}


@pytest.mark.django_db
def test_get_learner_theme_shell_full(base_data):  # pylint: disable=unused-argument
    """Verify the shell shape built from published values"""
    _set_lms_configs(1, **FULL_THEME_CONFIG)

    assert lt.get_learner_theme_shell(1) == {
        'active': True,
        'logo_url': 'https://cdn.sample.com/logo.png',
        'brand_color': '#0a7d4f',
        'site_name': {'ar': 'منصة', 'en': 'Platform'},
        'short_name': {'ar': 'هيئة', 'en': 'Authority'},
        'parent_org': {'ar': 'وزارة', 'en': ''},
        'nav': [
            {'title': {'ar': 'البرامج', 'en': 'Programs'}, 'url': '/courses', 'new_tab': False},
            {'title': {'ar': '', 'en': 'X'}, 'url': 'https://x.sa', 'new_tab': True},
        ],
        'footer': {
            'links': [{'title': {'ar': '', 'en': 'Terms'}, 'url': '/tos', 'new_tab': False}],
            'social': [{'provider': 'x', 'value': 'https://x.com/a'}],
            'copyright': {'ar': 'حقوق', 'en': 'Rights'},
            'site_label': {'ar': 'الموقع', 'en': 'Website'},
            'site_url': 'https://entity.sa',
        },
        'help_url': '/p/guide',
        'languages': ['ar', 'en'],
        'default_language': 'ar',
        'urls': {
            'home': '/', 'catalog': '/courses', 'about': '/about', 'my': '/learner/my',
            'certificates': '/learner/certificates', 'profile': '/learner/profile', 'login': '/login',
            'logout': '/logout',
        },
    }
    assert lt.is_learner_theme_active(1) is True


@pytest.mark.django_db
@pytest.mark.parametrize('short_name, expected', [
    (None, {'ar': 'منصة', 'en': 'Platform'}),
    ({'ar': '', 'en': ''}, {'ar': 'منصة', 'en': 'Platform'}),
    ({'ar': 'هيئة'}, {'ar': 'هيئة', 'en': 'Platform'}),
    ({'en': 'Authority'}, {'ar': 'منصة', 'en': 'Authority'}),
])
def test_get_learner_theme_shell_short_name_fallback(
    short_name, expected, base_data,
):  # pylint: disable=unused-argument
    """Verify an empty short name falls back to the site name per language, so the brand is never empty"""
    config = copy.deepcopy(FULL_THEME_CONFIG)
    config['theme_v2']['entity_identity'] = {'short_name': short_name} if short_name is not None else {}
    _set_lms_configs(1, **config)

    shell = lt.get_learner_theme_shell(1)

    assert shell['short_name'] == expected
    assert shell['help_url'] == '/faq'


@pytest.mark.parametrize('page, title_ar, expected', [
    ('home', '', 'Home'),
    ('courses', 'الدورات', 'Training programs'),
    ('about-us', None, 'About the platform'),
    ('contact-us', '', 'Contact us'),
    ('faq', '', 'Frequently asked questions'),
    ('terms', '', 'Terms and conditions'),
    ('privacy', '', 'Privacy policy'),
    ('external_link', 'دليل المتدرب', 'Trainee guide'),
    ('external_link', '  الأسئلة   الشائعة ', 'Frequently asked questions'),
    ('external_link', 'الشروط والأحكام', 'Terms and conditions'),
    ('external_link', 'سياسة الخصوصيّة', 'Privacy policy'),
    ('external_link', 'الرئيســية', 'Home'),
    ('courses', 'تواصل معنا', 'Contact us'),
    ('external_link', 'بوابة الجهة', ''),
    ('custom-page-1', 'صفحة', ''),
    ('blog', '', ''),
    (None, None, ''),
    (5, 5, ''),
])
def test_get_known_link_title_en(page, title_ar, expected):
    """Verify the theme's own English title of a known page, by the Arabic title first, then by the page name"""
    assert lt.get_known_link_title_en(page, title_ar) == expected


@pytest.mark.django_db
def test_get_learner_theme_shell_english_fallbacks(base_data):  # pylint: disable=unused-argument
    """Verify the English UI gets English for known links and the site name when the tenant saved Arabic only"""
    config = copy.deepcopy(FULL_THEME_CONFIG)
    config['PLATFORM_NAME'] = 'المنصة'
    config['PLATFORM_NAME_EN'] = 'Platform EN'
    config['theme_v2']['entity_identity'] = {}
    config['theme_v2']['header'] = {'sections': [
        {'page': 'home', 'link_title': {'ar': 'الرئيسية'}},
        {'page': 'courses', 'link_title': {'ar': 'البرامج التدريبية', 'en': 'Catalogue'}},
        {'page': 'custom-page-1', 'link_title': {'ar': 'صفحة خاصة'}},
    ]}
    config['theme_v2']['footer'] = {'sections': [
        {'page': 'external_link', 'custom_url': 'https://x.sa/guide', 'link_title': {'ar': 'دليل المتدرب'}},
        {'page': 'external_link', 'custom_url': 'https://x.sa/other', 'link_title': {'ar': 'رابط آخر'}},
    ]}
    _set_lms_configs(1, **config)

    shell = lt.get_learner_theme_shell(1)

    assert shell['site_name'] == {'ar': 'منصة', 'en': 'Platform EN'}
    assert shell['short_name'] == {'ar': 'منصة', 'en': 'Platform EN'}
    assert [link['title'] for link in shell['nav']] == [
        {'ar': 'الرئيسية', 'en': 'Home'},
        {'ar': 'البرامج التدريبية', 'en': 'Catalogue'},
        {'ar': 'صفحة خاصة', 'en': ''},
    ]
    assert [link['title'] for link in shell['footer']['links']] == [
        {'ar': 'دليل المتدرب', 'en': 'Trainee guide'},
        {'ar': 'رابط آخر', 'en': ''},
    ]


@pytest.mark.django_db
def test_get_learner_theme_shell_site_name_ar_ignores_platform_name_en(base_data):  # pylint: disable=unused-argument
    """Verify the Arabic site name never takes the English platform name"""
    _set_lms_configs(2, PLATFORM_NAME='المنصة', PLATFORM_NAME_EN='Platform EN')

    assert lt.get_learner_theme_shell(2)['site_name'] == {'ar': 'المنصة', 'en': 'Platform EN'}


@pytest.mark.django_db
def test_build_programs_invite_only(base_data):  # pylint: disable=unused-argument
    """Verify an invitation-only course gets the invite_only status in its program dict"""
    course = CourseOverview.objects.get(id='course-v1:ORG1+5+5')
    course.invitation_only = True
    with patch('futurex_openedx_extensions.helpers.learner_theme.get_course_units_count', return_value=0):
        assert lt.build_programs(1, [course], None)[0]['status'] == 'invite_only'


@pytest.mark.django_db
def test_is_sso_linked(base_data):  # pylint: disable=unused-argument
    """Verify the flag follows the account's own third-party-auth links, whatever the provider"""
    user = get_user_model().objects.get(id=15)
    other = get_user_model().objects.get(id=16)
    UserSocialAuth.objects.filter(user_id__in=[15, 16]).delete()
    assert lt.is_sso_linked(user) is False

    UserSocialAuth.objects.create(user=other, provider='tpa-saml', uid='nafath:16')
    assert lt.is_sso_linked(user) is False

    UserSocialAuth.objects.create(user=user, provider='tpa-saml', uid='nafath:15')
    assert lt.is_sso_linked(user) is True


@pytest.mark.django_db
def test_get_learner_theme_shell_defaults(base_data):  # pylint: disable=unused-argument
    """Verify the shell of a tenant with none of the theme keys"""
    shell = lt.get_learner_theme_shell(2)

    assert shell['active'] is False
    assert shell['logo_url'] is None
    assert shell['brand_color'] == '#1B8354'
    assert shell['site_name'] == {'ar': '', 'en': ''}
    assert shell['nav'] == []
    assert shell['footer'] == {
        'links': [], 'social': [], 'copyright': {'ar': '', 'en': ''}, 'site_label': {'ar': '', 'en': ''},
        'site_url': None,
    }
    assert shell['short_name'] == {'ar': '', 'en': ''}
    assert shell['help_url'] == '/faq'
    assert (shell['languages'], shell['default_language']) == (['en'], 'en')
    assert lt.is_learner_theme_active(2) is False


@pytest.mark.django_db
def test_get_learner_theme_shell_unsafe_urls(base_data):  # pylint: disable=unused-argument
    """Verify URLs from the tenant config that are not safe link targets never reach the shell"""
    config = copy.deepcopy(FULL_THEME_CONFIG)
    unsafe = {'page': 'external_link', 'custom_url': 'javascript:alert(document.cookie)', 'link_title': {'en': 'X'}}
    config['theme_v2']['entity_identity'].update({'site_url': 'javascript:alert(1)', 'help_link': unsafe})
    config['theme_v2']['header']['sections'] = [unsafe, {'page': 'courses', 'link_title': {'en': 'Programs'}}]
    config['theme_v2']['footer']['sections'] = [unsafe, {**unsafe, 'custom_url': 'mailto:help@x.sa'}]
    _set_lms_configs(1, **config)

    shell = lt.get_learner_theme_shell(1)

    assert shell['footer']['site_url'] is None
    assert shell['help_url'] == '/faq'
    assert [link['url'] for link in shell['nav']] == ['/courses']
    assert [link['url'] for link in shell['footer']['links']] == ['mailto:help@x.sa']
    assert 'javascript' not in str(shell)


@pytest.mark.django_db
@pytest.mark.parametrize('theme_name, switch', [
    ('indigo', {'allowed': True, 'enabled': True}),
    ('fx-learner', {'allowed': True, 'enabled': False}),
    ('fx-learner', {'allowed': False, 'enabled': True}),
])
def test_get_learner_theme_shell_not_active(theme_name, switch, base_data):  # pylint: disable=unused-argument
    """Verify `active` needs allowed AND enabled AND the fx-learner theme"""
    _set_lms_configs(1, THEME_OPTIONS={'theme': {'name': theme_name}}, theme_v2={'learner_theme': switch})
    assert lt.get_learner_theme_shell(1)['active'] is False


@pytest.mark.django_db
def test_get_learner_theme_shell_unknown_tenant(base_data):  # pylint: disable=unused-argument
    """Verify an unknown tenant gives an empty shell"""
    assert not lt.get_learner_theme_shell(9999)
    assert lt.is_learner_theme_active(9999) is False


@pytest.mark.django_db
def test_get_learner_theme_shell_bad_default_language(base_data):  # pylint: disable=unused-argument
    """Verify a default language outside the languages list falls back to the first language"""
    _set_lms_configs(1, theme_v2={'platform_settings': {'language': {'languages': ['ar'], 'default_language': 'fr'}}})
    assert lt.get_learner_theme_shell(1)['default_language'] == 'ar'


@pytest.mark.django_db
def test_get_tenant_catalog_queryset(base_data):  # pylint: disable=unused-argument
    """
    Verify the catalogue rule: listed in the catalogue (visibility `both`; `about` and `none` are not listed), and
    enrollment open OR not ended; other tenants' courses never show
    """
    past = timezone.now() - datetime.timedelta(days=2)
    future = timezone.now() + datetime.timedelta(days=2)
    CourseOverview.objects.filter(id='course-v1:ORG1+2+2').update(enrollment_end=past, end=past)
    CourseOverview.objects.filter(id='course-v1:ORG1+3+3').update(enrollment_end=past, end=future)
    CourseOverview.objects.filter(id='course-v1:ORG1+4+4').update(catalog_visibility='none')
    CourseOverview.objects.filter(id='course-v1:ORG1+5+5').update(visible_to_staff_only=True)
    CourseOverview.objects.filter(id='course-v1:ORG2+1+1').update(enrollment_start=future)
    CourseOverview.objects.filter(id='course-v1:ORG2+2+2').update(catalog_visibility='about')

    result = {str(course.id) for course in lt.get_tenant_catalog_queryset(1)}

    assert result == TENANT1_COURSES - {
        'course-v1:ORG1+2+2', 'course-v1:ORG1+4+4', 'course-v1:ORG1+5+5', 'course-v1:ORG2+2+2',
    }
    assert {str(course.id) for course in lt.get_tenant_courses_queryset(1)} == TENANT1_COURSES


@pytest.mark.parametrize('effort, expected', [
    ('40', 40), (' 4 ', 4), ('1.5', 1.5), ('02:30', 2.5), ('3:00', 3), ('0:20', 0.33),
    ('about a week', None), ('', None), (None, None), ('1:75', None),
])
def test_parse_effort_hours(effort, expected):
    """Verify the course effort is parsed to hours"""
    assert lt.parse_effort_hours(effort) == expected


def test_parse_effort_hours_uses_eox_nelp_patterns():
    """Verify eox-nelp's patterns are used when eox-nelp is installed"""
    fake_effort = SimpleNamespace(
        HH_MM=re.compile(r'^(\d+)h(\d\d)$'), INTEGER=re.compile(r'^\d+$'), DECIMAL=re.compile(r'^\d+\.\d+$'),
    )
    with patch.dict(sys.modules, {'eox_nelp.effort': fake_effort}):
        assert lt.parse_effort_hours('2h30') == 2.5
        assert lt.parse_effort_hours('02:30') is None


@pytest.mark.parametrize('sections, expected', [
    ([], 0),
    ([SimpleNamespace(visibility=SimpleNamespace(visible_to_staff_only=False))] * 3, 3),
    ([
        SimpleNamespace(visibility=SimpleNamespace(visible_to_staff_only=False)),
        SimpleNamespace(visibility=SimpleNamespace(visible_to_staff_only=True)),
        SimpleNamespace(),
    ], 2),
])
def test_get_course_units_count(sections, expected):
    """Verify units = chapters that are not staff-only"""
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_course_outline',
        return_value=SimpleNamespace(sections=sections),
    ):
        assert lt.get_course_units_count(CourseKey.from_string('course-v1:ORG1+1+1')) == expected


def test_get_course_units_count_no_outline():
    """Verify a course without an outline has 0 units"""
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_course_outline', side_effect=ValueError('no outline'),
    ):
        assert lt.get_course_units_count(CourseKey.from_string('course-v1:ORG1+1+1')) == 0


def test_get_course_units_count_cached():
    """Verify the cached value is used"""
    with patch('futurex_openedx_extensions.helpers.learner_theme.cache') as mock_cache, patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_course_outline',
    ) as mock_outline:
        mock_cache.get.return_value = 7
        assert lt.get_course_units_count(CourseKey.from_string('course-v1:ORG1+1+1')) == 7
    mock_outline.assert_not_called()


NOW = timezone.now()
DAY = datetime.timedelta(days=1)


@pytest.mark.parametrize('fields, active_enrollments, expected', [
    ({}, 0, 'open'),
    ({'enrollment_end': NOW - DAY}, 0, 'closed'),
    ({'end': NOW - DAY}, 0, 'closed'),
    ({'enrollment_start': NOW + DAY}, 0, 'upcoming'),
    ({'enrollment_start': NOW - DAY, 'enrollment_end': NOW + DAY, 'end': NOW + DAY}, 0, 'open'),
    ({'max_student_enrollments_allowed': 5}, 5, 'full'),
    ({'max_student_enrollments_allowed': 5}, 4, 'open'),
    ({'max_student_enrollments_allowed': 0}, 9, 'open'),
    ({'invitation_only': True}, 0, 'invite_only'),
    ({'invitation_only': False}, 0, 'open'),
    ({'invitation_only': None}, 0, 'open'),
    ({'invitation_only': True, 'enrollment_end': NOW - DAY}, 0, 'closed'),
    ({'invitation_only': True, 'end': NOW - DAY}, 0, 'closed'),
    ({'invitation_only': True, 'enrollment_start': NOW + DAY}, 0, 'invite_only'),
    ({'invitation_only': True, 'max_student_enrollments_allowed': 5}, 5, 'full'),
    ({'enrollment_start': NOW + DAY, 'max_student_enrollments_allowed': 5}, 5, 'full'),
    ({'enrollment_start': NOW + DAY, 'max_student_enrollments_allowed': 5}, 4, 'upcoming'),
    ({'invitation_only': True, 'enrollment_start': NOW + DAY, 'max_student_enrollments_allowed': 5}, 5, 'full'),
    ({'invitation_only': True, 'max_student_enrollments_allowed': 5}, 4, 'invite_only'),
])
def test_get_program_status(fields, active_enrollments, expected):
    """Verify the enrollment status of a course"""
    course = SimpleNamespace(**{
        'enrollment_start': None, 'enrollment_end': None, 'end': None, 'max_student_enrollments_allowed': None,
        **fields,
    })
    assert lt.get_program_status(course, active_enrollments, NOW) == expected


@pytest.mark.django_db
def test_get_course_category_ids(base_data):  # pylint: disable=unused-argument
    """Verify course categories come from the existing course categories feature, in its order"""
    _set_lms_configs(1, theme_v2={'course_categories': {
        'categories': {
            'category_1': {'label': {'ar': 'أ', 'en': 'A'}, 'courses': ['course-v1:ORG1+2+2']},
            'category_2': {'label': {'en': 'B'}, 'courses': ['course-v1:ORG1+2+2', 'course-v1:ORG2+3+3']},
        },
        'sorting': ['category_2', 'category_1'],
    }})
    with patch(
        'futurex_openedx_extensions.helpers.course_categories.get_tenant_config_value',
        return_value=TenantConfig.objects.get(id=1).lms_configs['theme_v2']['course_categories'],
    ):
        course_categories, categories = lt.get_course_category_ids(1)

    assert categories == [
        {'id': 'category_2', 'name': {'ar': '', 'en': 'B'}},
        {'id': 'category_1', 'name': {'ar': 'أ', 'en': 'A'}},
    ]
    assert course_categories == {
        'course-v1:ORG1+2+2': ['category_2', 'category_1'],
        'course-v1:ORG2+3+3': ['category_2'],
    }


def test_get_course_category_ids_invalid_settings():
    """Verify broken category settings give no categories instead of failing the page"""
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.CourseCategories',
        side_effect=FXCodedException(code=FXExceptionCodes.COURSE_CATEGORY_INVALID_SETTINGS, message='bad'),
    ):
        assert lt.get_course_category_ids(1) == ({}, [])


@pytest.mark.django_db
@patch('futurex_openedx_extensions.helpers.learner_theme.get_course_units_count', return_value=4)
def test_build_programs(_, base_data):  # pylint: disable=unused-argument
    """Verify the program dict of each course"""
    user = get_user_model().objects.get(id=3)
    start = timezone.now() - DAY
    CourseOverview.objects.filter(id='course-v1:ORG1+5+5').update(
        effort='10:30', course_image_url='/asset/img.png', start=start, has_any_active_web_certificate=True,
        max_student_enrollments_allowed=7,
    )
    CourseOverview.objects.filter(id='course-v1:ORG1+2+2').update(
        has_any_active_web_certificate=True, max_student_enrollments_allowed=50,
    )
    course5 = CourseKey.from_string('course-v1:ORG1+5+5')
    course2 = CourseKey.from_string('course-v1:ORG1+2+2')
    CourseLearnerMeta.set_meta(
        course5, level='basic', learning_mode='blended', user=user, title_en='Course five', is_mandatory=True,
    )
    CourseCertificateIssuance.set_issuance_enabled(course2, False, user)
    CourseMode.objects.create(course_id=course5, mode_slug='no-id-professional', mode_display_name='P', min_price=250)
    CourseMode.objects.create(course_id=course2, mode_slug='honor', mode_display_name='H', min_price=100)

    courses = list(CourseOverview.objects.filter(id__in=[course5, course2]).order_by('id'))
    programs = {program['id']: program for program in lt.build_programs(
        1, courses, user, course_categories={'course-v1:ORG1+5+5': ['category_1']},
    )}

    assert programs['course-v1:ORG1+5+5'] == {
        'id': 'course-v1:ORG1+5+5',
        'title': 'Course 5 of ORG1',
        'title_en': 'Course five',
        'image_url': '/asset/img.png',
        'about_url': '/courses/course-v1:ORG1+5+5/about',
        'effort_hours': 10.5,
        'units': 4,
        'level': 'basic',
        'learning_mode': 'blended',
        'is_mandatory': True,
        'has_certificate': True,
        'category_ids': ['category_1'],
        'status': 'full',
        'start_date': start.isoformat(),
        'enrolled': True,
        'price': 250,
        'currency': 'USD',
    }
    assert programs['course-v1:ORG1+2+2'] == {
        'id': 'course-v1:ORG1+2+2',
        'title': 'Course 2 of ORG1',
        'title_en': None,
        'image_url': None,
        'about_url': '/courses/course-v1:ORG1+2+2/about',
        'effort_hours': None,
        'units': 4,
        'level': None,
        'learning_mode': None,
        'is_mandatory': False,
        'has_certificate': False,
        'category_ids': [],
        'status': 'open',
        'start_date': programs['course-v1:ORG1+2+2']['start_date'],
        'enrolled': True,
        'price': 100,
        'currency': 'USD',
    }
    assert set(programs['course-v1:ORG1+2+2']) == PROGRAM_KEYS


@pytest.mark.django_db
def test_get_course_prices(base_data):  # pylint: disable=unused-argument
    """Verify the price is the lowest among the course's paid, not expired modes, with that mode's currency"""
    paid = CourseKey.from_string('course-v1:ORG1+5+5')
    free = CourseKey.from_string('course-v1:ORG1+2+2')
    expired_only = CourseKey.from_string('course-v1:ORG1+3+3')
    no_currency = CourseKey.from_string('course-v1:ORG1+4+4')
    past = timezone.now() - DAY

    def _mode(course_id, slug, price, currency='sar', expiration=None):
        CourseMode.objects.create(
            course_id=course_id, mode_slug=slug, mode_display_name=slug, min_price=price, currency=currency,
            expiration_datetime=expiration,
        )

    _mode(paid, 'no-id-professional', 300)
    _mode(paid, 'verified', 120, currency='usd', expiration=timezone.now() + DAY)
    _mode(paid, 'professional', 50, expiration=past)
    _mode(paid, 'audit', 0)
    _mode(free, 'audit', 0)
    _mode(free, 'honor', 0)
    _mode(expired_only, 'verified', 80, expiration=past)
    _mode(no_currency, 'verified', 70, currency='')

    assert lt.get_course_prices([paid, free, expired_only, no_currency]) == {
        'course-v1:ORG1+5+5': (120, 'USD'),
        'course-v1:ORG1+4+4': (70, None),
    }
    assert not lt.get_course_prices([])

    with patch('futurex_openedx_extensions.helpers.learner_theme.get_course_units_count', return_value=0):
        programs = {program['id']: program for program in lt.build_programs(
            1, list(CourseOverview.objects.filter(id__in=[paid, free, expired_only])), None, course_categories={},
        )}
    assert (programs[str(paid)]['price'], programs[str(paid)]['currency']) == (120, 'USD')
    assert (programs[str(free)]['price'], programs[str(free)]['currency']) == (None, None)
    assert (programs[str(expired_only)]['price'], programs[str(expired_only)]['currency']) == (None, None)


@pytest.mark.django_db
@patch('futurex_openedx_extensions.helpers.learner_theme.get_course_units_count', return_value=0)
def test_build_programs_anonymous(_, base_data):  # pylint: disable=unused-argument
    """Verify an anonymous visitor is never `enrolled`, and the categories are loaded when not given"""
    courses = list(CourseOverview.objects.filter(id='course-v1:ORG1+5+5'))
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_course_category_ids', return_value=({}, []),
    ) as mock_categories:
        programs = lt.build_programs(1, courses, None)

    mock_categories.assert_called_once_with(1)
    assert programs[0]['enrolled'] is False
    assert not lt.build_programs(1, [], None)


@pytest.mark.django_db
@patch('futurex_openedx_extensions.helpers.learner_theme.get_course_units_count', return_value=0)
def test_get_catalog(_, base_data):  # pylint: disable=unused-argument
    """Verify the catalogue of the request's tenant only"""
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_course_category_ids',
        return_value=({}, [{'id': 'category_1', 'name': {'ar': '', 'en': 'A'}}]),
    ):
        catalog = lt.get_catalog(_request())
        programs = lt.get_learner_theme_catalog(_request(domain='s3.sample.com'))

    assert {program['id'] for program in catalog['results']} == TENANT1_COURSES
    assert catalog['categories'] == [{'id': 'category_1', 'name': {'ar': '', 'en': 'A'}}]
    assert {program['id'] for program in programs} == {'course-v1:ORG4+1+1'}
    assert lt.get_catalog(_request(domain='unknown.sample.com')) == {'results': [], 'categories': []}


@pytest.mark.django_db
@patch('futurex_openedx_extensions.helpers.learner_theme.get_course_units_count', return_value=0)
def test_get_catalog_hides_about_only_courses(_, base_data):  # pylint: disable=unused-argument
    """Verify a course reachable by its About link only (visibility `about`) is not listed, for Mako and the API"""
    CourseOverview.objects.filter(id='course-v1:ORG1+3+3').update(catalog_visibility='about')
    CourseOverview.objects.filter(id='course-v1:ORG1+4+4').update(catalog_visibility='none')
    expected = TENANT1_COURSES - {'course-v1:ORG1+3+3', 'course-v1:ORG1+4+4'}

    assert {program['id'] for program in lt.get_catalog(_request())['results']} == expected
    assert {program['id'] for program in lt.get_learner_theme_catalog(_request())} == expected


@pytest.mark.django_db
def test_get_learner_theme_categories(base_data):  # pylint: disable=unused-argument
    """Verify the Mako categories are the catalogue endpoint's `categories`, in the programs' category id space"""
    course_id = 'course-v1:ORG1+2+2'
    categories_config = {
        'categories': {
            'category_1': {'label': {'ar': 'أ', 'en': 'A'}, 'courses': [course_id]},
            'category_2': {'label': {'en': 'B'}, 'courses': []},
        },
        'sorting': ['category_2', 'category_1'],
    }
    with patch(
        'futurex_openedx_extensions.helpers.course_categories.get_tenant_config_value',
        return_value=categories_config,
    ), patch('futurex_openedx_extensions.helpers.learner_theme.get_course_units_count', return_value=0):
        categories = lt.get_learner_theme_categories(_request())
        catalog = lt.get_catalog(_request())
        program = lt.get_learner_theme_program(_request(), course_id)

    assert categories == [
        {'id': 'category_2', 'name': {'ar': '', 'en': 'B'}},
        {'id': 'category_1', 'name': {'ar': 'أ', 'en': 'A'}},
    ]
    assert categories == catalog['categories']
    assert program['category_ids'] == ['category_1']
    assert {
        category_id for item in catalog['results'] for category_id in item['category_ids']
    } <= {category['id'] for category in categories}
    assert not lt.get_learner_theme_categories(_request(domain='unknown.sample.com'))


@pytest.mark.django_db
@patch('futurex_openedx_extensions.helpers.learner_theme.get_course_units_count', return_value=0)
def test_get_learner_theme_program(_, base_data):  # pylint: disable=unused-argument
    """
    Verify one program of the request's tenant: `about` and `both` courses are served whatever their dates, hidden
    (`none`), other tenants' and invalid courses give None
    """
    past = timezone.now() - DAY
    CourseOverview.objects.filter(id='course-v1:ORG1+4+4').update(
        catalog_visibility='about', enrollment_end=past, end=past,
    )
    CourseOverview.objects.filter(id='course-v1:ORG1+3+3').update(catalog_visibility='none')

    with override_settings(LEARNING_MICROFRONTEND_URL='https://apps.sample.com/learning/'), patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_course_goals', return_value=['Goal 1'],
    ) as mock_goals:
        program = lt.get_learner_theme_program(_request(), 'course-v1:ORG1+4+4')
    assert set(program) == PROGRAM_KEYS | {'learning_url', 'goals'}
    assert program['goals'] == ['Goal 1']
    mock_goals.assert_called_once_with(CourseKey.from_string('course-v1:ORG1+4+4'))
    assert program['learning_url'] == 'https://apps.sample.com/learning/course/course-v1:ORG1+4+4/home'
    assert lt.get_learner_theme_program(_request(), 'course-v1:ORG1+4+4')['learning_url'] == (
        'https://s1.sample.com/courses/course-v1:ORG1+4+4/courseware'
    )
    assert lt.get_learner_theme_program(_request(), 'course-v1:ORG1+5+5')['id'] == 'course-v1:ORG1+5+5'
    assert lt.get_learner_theme_program(_request(), 'course-v1:ORG1+3+3') is None
    assert program['id'] == 'course-v1:ORG1+4+4'
    assert lt.get_learner_theme_program(_request(), CourseKey.from_string('course-v1:ORG1+4+4'))['id'] == program['id']
    assert lt.get_learner_theme_program(_request(), 'course-v1:ORG4+1+1') is None
    assert lt.get_learner_theme_program(_request(), 'not-a-key') is None
    assert lt.get_learner_theme_program(_request(domain='unknown.sample.com'), 'course-v1:ORG1+4+4') is None


@pytest.mark.parametrize('learning_info, expected', [
    ([' Goal 1 ', '', '  ', 'Goal 2', None, 7], ['Goal 1', 'Goal 2']),
    ([], []),
    (None, []),
    ('not a list', []),
])
def test_get_course_goals(learning_info, expected):
    """Verify the goals are the course's non-empty learning outcomes"""
    store = Mock()
    store.get_course.return_value = SimpleNamespace(learning_info=learning_info)
    with patch('futurex_openedx_extensions.helpers.learner_theme.modulestore', return_value=store):
        assert lt.get_course_goals(CourseKey.from_string('course-v1:ORG1+1+1')) == expected
    store.get_course.assert_called_once_with(CourseKey.from_string('course-v1:ORG1+1+1'))


def test_get_course_goals_no_course():
    """Verify a course the modulestore does not have, or a modulestore error, gives no goals"""
    store = Mock()
    store.get_course.return_value = None
    with patch('futurex_openedx_extensions.helpers.learner_theme.modulestore', return_value=store):
        assert lt.get_course_goals(CourseKey.from_string('course-v1:ORG1+1+1')) == []
    store.get_course.side_effect = Exception('modulestore down')
    with patch('futurex_openedx_extensions.helpers.learner_theme.modulestore', return_value=store):
        assert lt.get_course_goals(CourseKey.from_string('course-v1:ORG1+1+1')) == []


@pytest.mark.parametrize('email, expected', [
    ('ali@example.com', 'al***@example.com'),
    ('a@example.com', 'a***@example.com'),
    ('', ''),
    (None, ''),
    ('no-at-sign', ''),
])
def test_mask_email(email, expected):
    """Verify the email masking"""
    assert lt.mask_email(email) == expected


@pytest.mark.parametrize('grade, expected', [('0.85', 85), ('1', 100), ('', None), (None, None), ('A', None)])
def test_grade_percent(grade, expected):
    """Verify the certificate grade conversion"""
    assert lt._grade_percent(grade) == expected  # pylint: disable=protected-access


def _cert(  # pylint: disable=too-many-arguments
    course_id, created, download_url='/certificates/abc', status='downloadable', grade='0.9', uuid='abc',
):
    """Return a certificates API record"""
    return {
        'course_key': CourseKey.from_string(course_id), 'status': status, 'grade': grade, 'created': created,
        'download_url': download_url, 'uuid': uuid,
    }


@pytest.mark.django_db
def test_get_learner_certificates_data(base_data):  # pylint: disable=unused-argument
    """Verify only downloadable certificates of the tenant's courses are kept"""
    user = get_user_model().objects.get(id=15)
    created = timezone.now()
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_certificates_for_user_by_course_keys',
        return_value={
            CourseKey.from_string('course-v1:ORG1+5+5'): _cert('course-v1:ORG1+5+5', created),
            CourseKey.from_string('course-v1:ORG2+7+7'): _cert('course-v1:ORG2+7+7', created, status='notpassing'),
            CourseKey.from_string('course-v1:ORG2+3+3'): None,
        },
    ) as mock_api:
        result = lt.get_learner_certificates_data(1, user)

    assert list(result) == ['course-v1:ORG1+5+5']
    assert {str(key) for key in mock_api.call_args.args[1]} == {'course-v1:ORG1+5+5', 'course-v1:ORG2+7+7'}

    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_certificates_for_user_by_course_keys',
    ) as mock_api:
        assert lt.get_learner_certificates_data(2, user) == {}
    mock_api.assert_not_called()


@pytest.mark.parametrize('setting, expected', [
    ('https://apps.sample.com/learning', 'https://apps.sample.com/learning/course/course-v1:O+1+1/home'),
    ('HTTP://apps.sample.com/learning/', 'HTTP://apps.sample.com/learning/course/course-v1:O+1+1/home'),
    ('/learning', '/learning/course/course-v1:O+1+1/home'),
    (' /learning// ', '/learning/course/course-v1:O+1+1/home'),
    (None, '/courses/course-v1:O+1+1/courseware'),
    ('', '/courses/course-v1:O+1+1/courseware'),
    ('/', '/courses/course-v1:O+1+1/courseware'),
    ('None', '/courses/course-v1:O+1+1/courseware'),
    ('//evil.sample.com/learning', '/courses/course-v1:O+1+1/courseware'),
    ('javascript:alert(1)', '/courses/course-v1:O+1+1/courseware'),
    ('apps.sample.com/learning', '/courses/course-v1:O+1+1/courseware'),
    (123, '/courses/course-v1:O+1+1/courseware'),
])
def test_get_course_home_url(setting, expected):
    """
    Verify the course home is built from the learning MFE setting (absolute or site-relative), and that an empty or
    unusable setting gives the legacy courseware URL
    """
    with override_settings(LEARNING_MICROFRONTEND_URL=setting):
        assert lt.get_course_home_url(CourseKey.from_string('course-v1:O+1+1')) == expected


def test_get_course_home_url_setting_not_defined(settings):
    """Verify the legacy courseware URL when the platform does not define the learning MFE setting"""
    del settings.LEARNING_MICROFRONTEND_URL
    assert lt.get_course_home_url('course-v1:O+1+1') == '/courses/course-v1:O+1+1/courseware'


@pytest.mark.django_db
@override_settings(LEARNING_MICROFRONTEND_URL='/learning')
def test_get_learner_programs(base_data):  # pylint: disable=unused-argument
    """Verify the learner's own programs in the request's tenant, with stats and the course to resume"""
    user = get_user_model().objects.get(id=15)
    CourseOverview.objects.filter(id='course-v1:ORG2+7+7').update(lowest_passing_grade=0.6)
    old = timezone.now() - datetime.timedelta(days=3)
    Aggregator.objects.create(
        user=user, course_key='course-v1:ORG2+7+7', aggregation_name='course', percent=0.426,
    )
    Aggregator.objects.filter(course_key='course-v1:ORG2+7+7').update(modified=old)
    Aggregator.objects.create(user=user, course_key='course-v1:ORG4+1+1', aggregation_name='course', percent=0.9)
    CourseEnrollment.objects.filter(user=user, course_id='course-v1:ORG1+5+5').update(created=old)
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_learner_certificates_data',
        return_value={'course-v1:ORG1+5+5': _cert('course-v1:ORG1+5+5', old)},
    ):
        result = lt.get_learner_programs(_request(user=user))

    assert result['user'] == {
        'full_name': '', 'first_name': '', 'arabic_name': None, 'masked_email': 'us***@example.com',
    }
    assert result['stats'] == {'in_progress': 1, 'completed': 1, 'certificates': 1}
    assert result['resume'] == {
        'title': 'Course 7 of ORG2',
        'progress_percent': 43,
        'resume_url': 'https://s1.sample.com/learning/course/course-v1:ORG2+7+7/home',
    }
    assert sorted(result['results'], key=lambda item: item['course_id']) == [
        {
            'course_id': 'course-v1:ORG1+5+5',
            'title': 'Course 5 of ORG1',
            'image_url': None,
            'progress_percent': 0,
            'next_step': None,
            'pass_grade_percent': None,
            'resume_url': 'https://s1.sample.com/learning/course/course-v1:ORG1+5+5/home',
            'completed': True,
            'certificate_url': 'https://s1.sample.com/certificates/abc',
        },
        {
            'course_id': 'course-v1:ORG2+7+7',
            'title': 'Course 7 of ORG2',
            'image_url': None,
            'progress_percent': 43,
            'next_step': None,
            'pass_grade_percent': 60,
            'resume_url': 'https://s1.sample.com/learning/course/course-v1:ORG2+7+7/home',
            'completed': False,
            'certificate_url': None,
        },
    ]


@pytest.mark.django_db
def test_get_learner_programs_resume_most_recent(base_data):  # pylint: disable=unused-argument
    """Verify the resume course is the most recently active one, falling back to the enrollment date"""
    user = get_user_model().objects.get(id=4)
    Aggregator.objects.create(user=user, course_key='course-v1:ORG1+4+4', aggregation_name='course', percent=1.0)
    CourseEnrollment.objects.filter(user=user).update(created=timezone.now() - datetime.timedelta(days=5))
    CourseEnrollment.objects.filter(user=user, course_id='course-v1:ORG2+4+4').update(created=timezone.now())
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_learner_certificates_data', return_value={},
    ):
        result = lt.get_learner_programs(_request(user=user))

    assert result['resume']['title'] == 'Course 4 of ORG2'
    assert result['resume']['resume_url'] == 'https://s1.sample.com/courses/course-v1:ORG2+4+4/courseware'
    assert [item['course_id'] for item in result['results'] if item['completed']] == ['course-v1:ORG1+4+4']


@pytest.mark.django_db
def test_get_learner_programs_all_completed(base_data):  # pylint: disable=unused-argument
    """Verify there is nothing to resume when every program is completed"""
    user = get_user_model().objects.get(id=3)
    for course_id in ('course-v1:ORG1+2+2', 'course-v1:ORG1+5+5', 'course-v1:ORG2+3+3'):
        Aggregator.objects.create(user=user, course_key=course_id, aggregation_name='course', percent=1.0)
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_learner_certificates_data', return_value={},
    ):
        result = lt.get_learner_programs(_request(user=user))

    assert result['resume'] is None
    assert result['stats'] == {'in_progress': 0, 'completed': 3, 'certificates': 0}


@pytest.mark.django_db
@pytest.mark.parametrize('domain, user_id', [
    ('unknown.sample.com', 15),
    ('s1.sample.com', None),
    ('s8.sample.com', 15),
])
def test_get_learner_programs_empty(domain, user_id, base_data):  # pylint: disable=unused-argument
    """Verify no tenant, no user or no enrollment in the tenant gives the empty answer"""
    user = get_user_model().objects.get(id=user_id) if user_id else None
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_learner_certificates_data', return_value={},
    ):
        result = lt.get_learner_programs(_request(domain=domain, user=user))
    assert result == {
        'user': lt.get_learner_user_info(user) if user else None,
        'stats': {'in_progress': 0, 'completed': 0, 'certificates': 0},
        'resume': None,
        'results': [],
    }


@pytest.mark.django_db
def test_get_learner_certificates(base_data):  # pylint: disable=unused-argument
    """Verify the learner's certificates, newest first, with absolute URLs on the request's site"""
    user = get_user_model().objects.get(id=15)
    older = timezone.now() - datetime.timedelta(days=3)
    newer = timezone.now()
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_learner_certificates_data',
        return_value={
            'course-v1:ORG1+5+5': _cert('course-v1:ORG1+5+5', older, grade='0.755', uuid='u1'),
            'course-v1:ORG2+7+7': _cert(
                'course-v1:ORG2+7+7', newer, download_url='https://pdf.sample.com/c.pdf', grade='', uuid='',
            ),
        },
    ):
        result = lt.get_learner_certificates(_request(user=user))

    assert result == [
        {
            'course_id': 'course-v1:ORG2+7+7',
            'title': 'Course 7 of ORG2',
            'issuer': 's1 platform name',
            'issued_at': newer.isoformat(),
            'grade_percent': None,
            'verify_code': None,
            'preview_url': 'https://pdf.sample.com/c.pdf',
            'download_url': 'https://pdf.sample.com/c.pdf',
            'verify_url': 'https://pdf.sample.com/c.pdf',
        },
        {
            'course_id': 'course-v1:ORG1+5+5',
            'title': 'Course 5 of ORG1',
            'issuer': 's1 platform name',
            'issued_at': older.isoformat(),
            'grade_percent': 76,
            'verify_code': 'u1',
            'preview_url': 'https://s1.sample.com/certificates/abc',
            'download_url': 'https://s1.sample.com/certificates/abc',
            'verify_url': 'https://s1.sample.com/certificates/abc',
        },
    ]


@pytest.mark.django_db
def test_get_learner_certificates_empty(base_data):  # pylint: disable=unused-argument
    """Verify no tenant, no user or no certificate gives an empty list"""
    user = get_user_model().objects.get(id=15)
    assert not lt.get_learner_certificates(_request(domain='unknown.sample.com', user=user))
    assert not lt.get_learner_certificates(_request())
    with patch(
        'futurex_openedx_extensions.helpers.learner_theme.get_learner_certificates_data', return_value={},
    ):
        assert not lt.get_learner_certificates(_request(user=user))


@pytest.mark.django_db
def test_get_learner_theme_menu(base_data):  # pylint: disable=unused-argument
    """Verify the learner menu; anonymous users get None"""
    user = get_user_model().objects.get(id=15)
    user.first_name, user.last_name = 'Ali', 'Saleh'
    user.save()
    programs = {
        'stats': {'in_progress': 1, 'completed': 1, 'certificates': 1},
        'resume': {'title': 'T', 'progress_percent': 10, 'resume_url': '/r'},
        'results': [{}, {}],
    }
    with patch('futurex_openedx_extensions.helpers.learner_theme.get_learner_programs', return_value=programs):
        assert lt.get_learner_theme_menu(_request(user=user)) == {
            'full_name': 'Ali Saleh',
            'first_name': 'Ali',
            'arabic_name': None,
            'masked_email': 'us***@example.com',
            'programs_count': 2,
            'certificates_count': 1,
            'resume': {'title': 'T', 'progress_percent': 10, 'resume_url': '/r'},
        }
        user.first_name = user.last_name = ''
        user.save()
        menu = lt.get_learner_theme_menu(_request(user=user))
        assert (menu['full_name'], menu['first_name']) == ('', '')
        assert 'user15' not in str(menu)

    assert lt.get_learner_theme_menu(_request()) is None


def test_get_learner_theme_menu_blank_name():
    """Verify a blank name gives a blank first name"""
    user = Mock(is_authenticated=True, username=' ', email='')
    with patch('futurex_openedx_extensions.helpers.learner_theme.get_learner_programs', return_value={
        'stats': {'certificates': 0}, 'resume': None, 'results': [],
    }), patch('futurex_openedx_extensions.helpers.learner_theme.extract_full_name_from_user', return_value=''):
        assert lt.get_learner_theme_menu(_request(user=user))['first_name'] == ''


def test_get_learner_theme_menu_arabic_name():
    """Verify the menu carries arabic_name and full_name next to first_name (the header's Arabic-name rule)"""
    user = Mock(is_authenticated=True, username='u', email='ali@example.com')
    with patch('futurex_openedx_extensions.helpers.learner_theme.get_learner_programs', return_value={
        'stats': {'certificates': 0}, 'resume': None, 'results': [],
    }), patch(
        'futurex_openedx_extensions.helpers.learner_theme.extract_full_name_from_user', return_value='Ali Saleh',
    ), patch(
        'futurex_openedx_extensions.helpers.learner_theme.extract_arabic_name_from_user', return_value='علي صالح',
    ):
        menu = lt.get_learner_theme_menu(_request(user=user))
    assert (menu['arabic_name'], menu['full_name'], menu['first_name']) == ('علي صالح', 'Ali Saleh', 'Ali')


@pytest.mark.django_db
def test_get_learner_user_info(base_data):  # pylint: disable=unused-argument
    """Verify the user info carries the Arabic name of the custom registration form, and never the username"""
    user = get_user_model().objects.get(id=15)
    user.first_name, user.last_name = 'Ali', 'Saleh'
    user.save()
    ExtraInfo.objects.create(user=user, arabic_name=' علي صالح ')
    user = get_user_model().objects.get(id=15)

    assert lt.get_learner_user_info(user) == {
        'full_name': 'Ali Saleh',
        'first_name': 'Ali',
        'arabic_name': 'علي صالح',
        'masked_email': 'us***@example.com',
    }


def test_get_learner_user_info_without_custom_reg_form():
    """Verify arabic_name is None when the user has no ExtraInfo (custom_reg_form not installed or no row)"""
    user = Mock(spec=['first_name', 'last_name', 'email'], first_name='Ali', last_name='', email='')
    assert lt.get_learner_user_info(user) == {
        'full_name': 'Ali', 'first_name': 'Ali', 'arabic_name': None, 'masked_email': '',
    }


def test_absolute_url_without_site():
    """Verify a relative URL stays relative when the request has no site"""
    assert lt._absolute('/x', Mock(site=None)) == '/x'  # pylint: disable=protected-access
    assert lt._absolute(None, Mock()) is None  # pylint: disable=protected-access
