from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

import praetorian_cli.handlers.update  # noqa: F401
from praetorian_cli.handlers.chariot import chariot
from praetorian_cli.sdk.entities.assets import Assets

ASSET_KEY = '#asset#example.com#1.2.3.4'
APP_KEY = '#application#7c9fbf81-70d4-4a3d-af81-4ba45d4fb53b'


def assets_with(asset, cascaded):
    api = MagicMock()
    api.search.by_exact_key.return_value = asset
    api.upsert.side_effect = lambda _type, body: cascaded if body['key'] == APP_KEY else [body]
    return Assets(api), api


def test_cascade_updates_the_application():
    member = {'key': ASSET_KEY, 'group_key': APP_KEY}
    assets, api = assets_with(member, [member, {'key': APP_KEY}])

    assets.cascade(ASSET_KEY, 'F')

    api.upsert.assert_called_once_with('asset', {'key': APP_KEY, 'status': 'F'})


def test_cascade_restores_a_deleted_asset_on_its_own():
    # The application's response only holds live members, so a deleted asset is missing from it.
    assets, api = assets_with({'key': ASSET_KEY, 'group_key': APP_KEY}, [{'key': APP_KEY}])

    assets.cascade(ASSET_KEY, 'A')

    assert [c.args[1]['key'] for c in api.upsert.call_args_list] == [APP_KEY, ASSET_KEY]


@pytest.mark.parametrize('asset', [None, {'key': ASSET_KEY}])
def test_cascade_requires_an_application(asset):
    assets, api = assets_with(asset, [])

    with pytest.raises(ValueError):
        assets.cascade(ASSET_KEY, 'F')
    api.upsert.assert_not_called()


@pytest.mark.parametrize('argv, cascaded', [
    (['-s', 'F'], False),
    (['-s', 'F', '--cascade'], True),
])
def test_update_asset_cascades_only_with_the_flag(argv, cascaded):
    sdk = invoke(['update', 'asset', ASSET_KEY, *argv]).sdk

    assert sdk.assets.cascade.called == cascaded
    assert sdk.assets.update.called != cascaded


@pytest.mark.parametrize('argv', [
    ['--cascade'],
    ['-s', 'F', '--cascade', '-f', 'internal'],
    ['-s', 'F', '--cascade', '--secret', 'cred-1'],
])
def test_update_asset_cascade_rejects_other_fields(argv):
    result = invoke(['update', 'asset', ASSET_KEY, *argv])

    assert result.exit_code != 0
    assert '--cascade requires --status' in result.output
    result.sdk.assets.cascade.assert_not_called()


def invoke(argv):
    sdk = MagicMock()
    with patch('praetorian_cli.sdk.chariot.Chariot', return_value=sdk), \
         patch('praetorian_cli.handlers.cli_decorators.upgrade_check', lambda f: f):
        result = CliRunner().invoke(chariot, argv, obj={'keychain': MagicMock(), 'proxy': ''})
    result.sdk = sdk
    return result
