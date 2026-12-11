from unittest.mock import MagicMock, call, patch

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
def test_cascade_updates_an_asset_outside_any_application_on_its_own(asset):
    assets, api = assets_with(asset, [])

    assets.cascade(ASSET_KEY, 'F')

    api.upsert.assert_called_once_with('asset', {'key': ASSET_KEY, 'status': 'F'})


@pytest.mark.parametrize('argv, cascade, update', [
    (['-s', 'F'], call(ASSET_KEY, 'F'), None),
    (['-s', 'F', '--no-cascade'], None, call(ASSET_KEY, 'F', '', secret=None)),
    (['-s', 'F', '--no-cascade', '-f', 'internal'], None, call(ASSET_KEY, 'F', 'internal', secret=None)),
    (['-s', 'F', '-f', 'internal'], call(ASSET_KEY, 'F'), call(ASSET_KEY, None, 'internal', secret=None)),
    (['-f', 'internal', '--no-cascade'], None, call(ASSET_KEY, None, 'internal', secret=None)),
    (['--secret', 'cred-1'], None, call(ASSET_KEY, None, '', secret='cred-1')),
])
def test_update_asset_cascades_status_unless_no_cascade(argv, cascade, update):
    result = invoke(['update', 'asset', ASSET_KEY, *argv])

    assert result.exit_code == 0, result.output
    assert result.sdk.assets.cascade.call_args == cascade
    assert result.sdk.assets.update.call_args == update


@pytest.mark.parametrize('argv', [[], ['--no-cascade'], ['-f', '']])
def test_update_asset_rejects_nothing_to_update(argv):
    result = invoke(['update', 'asset', ASSET_KEY, *argv])

    assert result.exit_code == 2
    assert 'Nothing to update' in result.output
    result.sdk.assets.cascade.assert_not_called()
    result.sdk.assets.update.assert_not_called()


def invoke(argv):
    sdk = MagicMock()
    with patch('praetorian_cli.sdk.chariot.Chariot', return_value=sdk), \
         patch('praetorian_cli.handlers.cli_decorators.upgrade_check', lambda f: f):
        result = CliRunner().invoke(chariot, argv, obj={'keychain': MagicMock(), 'proxy': ''})
    result.sdk = sdk
    return result
