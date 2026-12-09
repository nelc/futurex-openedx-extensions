"""Tests for add_config_access management command."""
import pytest
from django.core.management import call_command

from futurex_openedx_extensions.helpers.management.commands.add_config_access import Command
from futurex_openedx_extensions.helpers.models import ConfigAccessControl, ConfigMirror


@pytest.mark.django_db
class TestAddConfigAccessCommand:  # pylint: disable=no-self-use
    """Tests for add_config_access management command."""

    def test_command_creates_entries(self):
        """Test that the command creates ConfigAccessControl entries."""
        ConfigAccessControl.objects.all().delete()

        call_command('add_config_access')

        assert ConfigAccessControl.objects.count() > 0

        entry = ConfigAccessControl.objects.get(key_name='custom_pages')
        assert entry.key_type == 'list'
        assert entry.path == 'theme_v2.custom_pages'
        assert entry.writable is True

        entry = ConfigAccessControl.objects.get(key_name='site_domain')
        assert entry.key_type == 'string'
        assert entry.path == 'SITE_NAME'
        assert entry.writable is False

    def test_command_creates_learner_theme_entries(self):
        """Test that the command seeds the learner theme keys; only learner_theme_allowed is staff_only."""
        ConfigAccessControl.objects.all().delete()

        call_command('add_config_access')

        expected = {
            'learner_theme_allowed': ('boolean', 'theme_v2.learner_theme.allowed', True),
            'learner_theme_enabled': ('boolean', 'theme_v2.learner_theme.enabled', False),
            'entity_identity': ('dict', 'theme_v2.entity_identity', False),
        }
        for key_name, (key_type, path, staff_only) in expected.items():
            entry = ConfigAccessControl.objects.get(key_name=key_name)
            assert (entry.key_type, entry.path, entry.writable, entry.staff_only) == (key_type, path, True, staff_only)
        assert list(ConfigAccessControl.objects.filter(staff_only=True).values_list('key_name', flat=True)) == [
            'learner_theme_allowed',
        ]

    def test_command_creates_page_entries(self):
        """Test that the command seeds the FAQ, privacy and learner guide pages next to the terms page."""
        ConfigAccessControl.objects.all().delete()

        call_command('add_config_access')

        for key_name, path in (
            ('pages_faq', 'theme_v2.pages.faq'),
            ('pages_privacy', 'theme_v2.pages.privacy'),
            ('pages_learner_guide', 'theme_v2.pages.learner_guide'),
            ('pages_terms', 'theme_v2.pages.terms'),
        ):
            entry = ConfigAccessControl.objects.get(key_name=key_name)
            assert (entry.key_type, entry.path, entry.writable, entry.staff_only) == ('dict', path, True, False)
        assert not ConfigAccessControl.objects.filter(key_name='pages_tos').exists()

    def test_command_updates_existing_entries(self):
        """Test that the command updates existing entries."""
        ConfigAccessControl.objects.create(
            key_name='custom_pages',
            key_type='string',
            path='wrong.path',
            writable=False
        )

        call_command('add_config_access')

        entry = ConfigAccessControl.objects.get(key_name='custom_pages')
        assert entry.key_type == 'list'
        assert entry.path == 'theme_v2.custom_pages'
        assert entry.writable is True

    def test_command_creates_mirror_entries(self):
        """Test that the command creates ConfigMirror entries."""
        ConfigMirror.objects.all().delete()

        call_command('add_config_access')

        assert ConfigMirror.objects.count() == 3

        entry = ConfigMirror.objects.get(source_path='theme_v2.platform_settings.site_name.en')
        assert entry.destination_path == 'PLATFORM_NAME'
        assert entry.priority == 20
        assert entry.enabled is True

        entry = ConfigMirror.objects.get(source_path='PLATFORM_NAME')
        assert entry.destination_path == 'platform_name'
        assert entry.priority == 0
        assert entry.enabled is True

    def test_command_updates_existing_mirror_entries(self):
        """
        Test that the command updates existing ConfigMirror entries.
        """
        mirror_data = Command.CONFIG_MIRROR_DATA[0]
        ConfigMirror.objects.create(
            source_path=mirror_data['source_path'],
            destination_path=mirror_data['destination_path'],
            priority=mirror_data['priority'] + 10,
            enabled=not mirror_data['enabled'],
        )

        call_command('add_config_access')

        assert ConfigMirror.objects.count() == 3

        updated_mirror = ConfigMirror.objects.get(
            source_path=mirror_data['source_path'],
            destination_path=mirror_data['destination_path']
        )
        assert updated_mirror.priority == mirror_data['priority']
        assert updated_mirror.enabled == mirror_data['enabled']
