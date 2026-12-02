"""Unit tests for credential add/delete + WebApplication default-credential
('--secret') update — both at the SDK layer and through the CLI."""
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

# Importing these for their side-effects: each handler module registers its
# Click commands on the `chariot` group via decorators at import time.
import praetorian_cli.handlers.add  # noqa: F401
import praetorian_cli.handlers.delete  # noqa: F401
import praetorian_cli.handlers.get  # noqa: F401
import praetorian_cli.handlers.update  # noqa: F401
from praetorian_cli.handlers.chariot import chariot
from praetorian_cli.sdk.entities.assets import Assets
from praetorian_cli.sdk.entities.credentials import Credentials


# ---------------------------------------------------------------------------
# SDK-layer tests: verify the broker / asset request shapes
# ---------------------------------------------------------------------------

class TestCredentialsAdd:
    def test_add_builds_broker_request(self):
        api = MagicMock()
        api.post.return_value = {'ok': True}
        creds = Credentials(api=api)

        creds.add(
            resource_key='#webapplication#https://app.example.com',
            category='env-integration',
            type='web-auth',
            label='Prod token',
            parameters={'method': 'static-token', 'headers': {'Authorization': 'Bearer xyz'}},
        )

        api.post.assert_called_once_with('broker', {
            'Operation': 'add',
            'ResourceKey': '#webapplication#https://app.example.com',
            'Category': 'env-integration',
            'Type': 'web-auth',
            'Parameters': {
                'method': 'static-token',
                'headers': {'Authorization': 'Bearer xyz'},
                'label': 'Prod token',
            },
        })


class TestActiveDirectoryCredentials:
    def test_add_uses_v2_endpoint_allowlist_contract(self):
        api = MagicMock()
        Credentials(api).add_active_directory(
            label='Internal AD',
            endpoint_ids=['endpoint-1', 'endpoint-2'],
            domain='corp.example',
            auth_type='password',
            username='svc-hunt',
            password='secret-value',
        )

        api.post.assert_called_once_with('broker', {
            'Operation': 'add',
            'ResourceKey': '',
            'Category': 'env-integration',
            'Type': 'active-directory',
            'Parameters': {
                'label': 'Internal AD',
                'endpointIds': ['endpoint-1', 'endpoint-2'],
                'domain': 'corp.example',
                'authType': 'password',
                'username': 'svc-hunt',
                'password': 'secret-value',
            },
        })

    def test_authorize_preserves_existing_endpoints_without_secret_rotation(self):
        api = MagicMock()
        api.search.by_key_prefix.return_value = ([{
            'credentialId': 'credential-1',
            'type': 'active-directory',
            'name': 'Internal AD',
            'endpointIds': ['endpoint-1'],
        }], None)

        Credentials(api).authorize_active_directory(
            'credential-1',
            ['endpoint-2', 'endpoint-1'],
        )

        api.post.assert_called_once_with('broker', {
            'Operation': 'update',
            'CredentialID': 'credential-1',
            'Category': 'env-integration',
            'Type': 'active-directory',
            'Format': ['env'],
            'Parameters': {
                'label': 'Internal AD',
                'endpointIds': ['endpoint-1', 'endpoint-2'],
            },
        })


class TestEphemeralCredentials:
    def test_add_uses_short_lived_broker_contract_without_resource_attachment(self):
        api = MagicMock()
        api.post.return_value = {
            'credentialValue': {'credential_id': 'opaque-reference'},
        }
        creds = Credentials(api=api)

        creds.add_ephemeral({'username': 'VALUE-1', 'password': 'VALUE-2'})

        api.post.assert_called_once_with('broker', {
            'Operation': 'add',
            'Category': 'env-integration',
            'Type': 'ephemeral',
            'Parameters': {'username': 'VALUE-1', 'password': 'VALUE-2'},
        })

    def test_delete_uses_ephemeral_compensating_cleanup_contract(self):
        api = MagicMock()
        creds = Credentials(api=api)

        creds.delete_ephemeral(' opaque-reference ')

        api.delete.assert_called_once_with('broker', {
            'CredentialID': 'opaque-reference',
            'Category': 'env-integration',
            'Type': 'ephemeral',
        }, params={})

    @pytest.mark.parametrize('parameters', [None, {}, {'username': ''}, {1: 'value'}])
    def test_add_rejects_invalid_ephemeral_payloads_before_request(self, parameters):
        api = MagicMock()

        with pytest.raises(ValueError, match='ephemeral credential parameters'):
            Credentials(api=api).add_ephemeral(parameters)

        api.post.assert_not_called()


class TestCredentialsGet:
    def test_get_builds_broker_request_without_resolution(self):
        api = MagicMock()
        api.post.return_value = {'credentialValue': {'token': 'abc'}}
        creds = Credentials(api=api)

        creds.get(
            credential_id='e699e73e-e371-4117-9192-e32147dfe98c',
            category='env-integration',
            type='aws',
            format=['token'],
            accountId='123456789012',
        )

        api.post.assert_called_once_with('broker', {
            'Operation': 'get',
            'CredentialID': 'e699e73e-e371-4117-9192-e32147dfe98c',
            'Category': 'env-integration',
            'Type': 'aws',
            'Format': ['token'],
            'Parameters': {'accountId': '123456789012'},
        })

    def test_get_web_auth_selection_parameters_without_credential_id(self):
        api = MagicMock()
        api.post.return_value = {'credentialValue': {'webauth-blob': 'encoded'}}
        parameters = {
            'web-auth-mode': 'specific',
            'web-auth-credential-id': '11111111-1111-4111-8111-111111111111',
        }

        result = Credentials(api=api).get(
            '', 'env-integration', 'web-auth', ['token'],
            resource_key='#webapplication#https://app.example.com/',
            **parameters,
        )

        api.post.assert_called_once_with('broker', {
            'Operation': 'get',
            'CredentialID': '',
            'Category': 'env-integration',
            'Type': 'web-auth',
            'Format': ['token'],
            'ResourceKey': '#webapplication#https://app.example.com/',
            'Parameters': parameters,
        })
        assert result == api.post.return_value

    def test_get_rewrites_credential_process_format_to_token(self):
        """`credential-process` is a client-side format — the broker sees
        'token' and the SDK assembles the AWS credential_process JSON from the
        response."""
        api = MagicMock()
        api.post.return_value = {
            'credentialValue': {
                'accessKeyId': 'ASIA...',
                'secretAccessKey': 'secret',
                'sessionToken': 'session',
                'expiration': '2026-04-10T12:00:00Z',
            }
        }
        creds = Credentials(api=api)

        creds.get(
            credential_id='abc-123',
            category='env-integration',
            type='aws',
            format=['credential-process'],
        )

        sent = api.post.call_args.args[1]
        assert sent['Format'] == ['token']
        assert 'Resolution' not in sent

    def test_get_without_credential_id_sends_resource_key(self):
        api = MagicMock()
        api.post.return_value = {'ok': True}
        creds = Credentials(api=api)

        creds.get(
            credential_id='',
            category='env-integration',
            type='aws',
            format=['token'],
            resource_key='#asset#example.com#1.2.3.4',
        )

        api.post.assert_called_once_with('broker', {
            'Operation': 'get',
            'CredentialID': '',
            'Category': 'env-integration',
            'Type': 'aws',
            'Format': ['token'],
            'Parameters': {},
            'ResourceKey': '#asset#example.com#1.2.3.4',
        })


class TestCredentialsDelete:
    def test_delete_builds_broker_request(self):
        api = MagicMock()
        api.delete.return_value = {'ok': True}
        creds = Credentials(api=api)

        creds.delete(
            credential_id='abc-123',
            resource_key='#webapplication#https://app.example.com',
            type='web-auth',
        )

        api.delete.assert_called_once_with('broker', {
            'CredentialID': 'abc-123',
            'ResourceKey': '#webapplication#https://app.example.com',
            'Type': 'web-auth',
        }, params={})


class TestAssetsUpdateSecret:
    def test_update_with_secret_passes_secret_through(self):
        api = MagicMock()
        api.upsert.return_value = {'ok': True}
        assets = Assets(api=api)

        assets.update('#webapplication#https://app.example.com', secret='cred-id-1')

        api.upsert.assert_called_once_with('asset', {
            'key': '#webapplication#https://app.example.com',
            'secret': 'cred-id-1',
        })

    def test_update_without_secret_omits_secret_field(self):
        api = MagicMock()
        api.upsert.return_value = {'ok': True}
        assets = Assets(api=api)

        assets.update('#asset#example.com#1.2.3.4', status='F')

        api.upsert.assert_called_once_with('asset', {
            'key': '#asset#example.com#1.2.3.4',
            'status': 'F',
        })


# ---------------------------------------------------------------------------
# CLI-layer tests: verify Click wiring + arg parsing for the new commands
# ---------------------------------------------------------------------------

@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def fake_sdk():
    sdk = MagicMock()
    sdk.credentials.add.return_value = {'ok': True}
    sdk.credentials.add_active_directory.return_value = {'ok': True}
    sdk.credentials.authorize_active_directory.return_value = {'ok': True}
    sdk.credentials.delete.return_value = {'ok': True}
    sdk.credentials.get.return_value = {'credentialValue': {'token': 'abc'}}
    sdk.credentials.format_output.side_effect = lambda r: str(r)
    sdk.assets.update.return_value = {'ok': True}
    return sdk


def _invoke(runner, fake_sdk, argv):
    """Invoke the CLI with a patched SDK factory (mirrors test_run_cli.py)."""
    obj = {'keychain': MagicMock(), 'proxy': ''}
    with patch('praetorian_cli.sdk.chariot.Chariot', return_value=fake_sdk), \
         patch('praetorian_cli.handlers.cli_decorators.upgrade_check', lambda f: f):
        return runner.invoke(chariot, argv, obj=obj, catch_exceptions=False)


class TestAddCredentialGeneric:
    """The pre-existing `guard add credential ...` flow still works after the
    Click-group conversion."""

    def test_generic_add_calls_sdk_with_parsed_params(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'add', 'credential',
            '-r', '#asset#example.com#1.2.3.4',
            '-c', 'env-integration',
            '-t', 'active-directory',
            '-l', 'Robb Stark',
            '-p', 'username=robb.stark',
            '-p', 'password=sexywolfy',
            '-p', 'domain=north.sevenkingdoms.local',
        ])
        assert result.exit_code == 0, result.output
        fake_sdk.credentials.add.assert_called_once_with(
            '#asset#example.com#1.2.3.4',
            'env-integration',
            'active-directory',
            'Robb Stark',
            {
                'username': 'robb.stark',
                'password': 'sexywolfy',
                'domain': 'north.sevenkingdoms.local',
            },
        )

    def test_generic_add_rejects_missing_required(self, runner, fake_sdk):
        # Missing --label
        result = _invoke(runner, fake_sdk, [
            'add', 'credential',
            '-r', '#asset#x#y',
            '-c', 'env-integration',
            '-t', 'active-directory',
        ])
        assert result.exit_code != 0
        assert '--label' in result.output

    def test_generic_add_rejects_bad_param_format(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'add', 'credential',
            '-r', '#asset#x#y',
            '-c', 'env-integration',
            '-t', 'static-token',
            '-l', 'Test',
            '-p', 'no-equals-sign',
        ])
        assert result.exit_code != 0
        assert 'key=value' in result.output


class TestActiveDirectoryCredentialCLI:
    def test_add_prompts_for_secret_without_command_argument(
        self,
        runner,
        fake_sdk,
    ):
        with patch(
            'praetorian_cli.handlers.add.click.prompt',
            return_value='hidden-password',
        ) as prompt:
            result = _invoke(runner, fake_sdk, [
                'add', 'credential', 'active-directory',
                '--endpoint', 'endpoint-1',
                '--label', 'Internal AD',
                '--domain', 'corp.example',
                '--username', 'svc-hunt',
            ])

        assert result.exit_code == 0, result.output
        prompt.assert_called_once_with(
            'Password',
            hide_input=True,
            confirmation_prompt=True,
        )
        fake_sdk.credentials.add_active_directory.assert_called_once_with(
            'Internal AD',
            ('endpoint-1',),
            'corp.example',
            'password',
            username='svc-hunt',
            password='hidden-password',
        )
        assert 'hidden-password' not in result.output

    def test_update_authorizes_existing_credential_for_endpoint(
        self,
        runner,
        fake_sdk,
    ):
        result = _invoke(runner, fake_sdk, [
            'update', 'credential', 'active-directory', 'credential-1',
            '--endpoint', 'endpoint-2',
        ])

        assert result.exit_code == 0, result.output
        fake_sdk.credentials.authorize_active_directory.assert_called_once_with(
            'credential-1',
            ('endpoint-2',),
        )


class TestAddCredentialWebauth:
    def test_webauth_subcommand_builds_static_token_request(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'add', 'credential', 'webauth',
            '-k', '#webapplication#https://app.example.com',
            '-l', 'Prod token',
            '-H', 'Authorization=Bearer abc123',
            '-H', 'X-Tenant=acme',
        ])
        assert result.exit_code == 0, result.output
        fake_sdk.credentials.add.assert_called_once_with(
            '#webapplication#https://app.example.com',
            'env-integration',
            'web-auth',
            'Prod token',
            {
                'method': 'static-token',
                'headers': {
                    'Authorization': 'Bearer abc123',
                    'X-Tenant': 'acme',
                },
            },
        )

    def test_webauth_preserves_equals_in_header_value(self, runner, fake_sdk):
        """Header values can themselves contain '=' (e.g. base64 padding)."""
        _invoke(runner, fake_sdk, [
            'add', 'credential', 'webauth',
            '-k', '#webapplication#https://app.example.com',
            '-l', 'Encoded',
            '-H', 'Cookie=session=abc==',
        ])
        kwargs_params = fake_sdk.credentials.add.call_args.args[4]
        assert kwargs_params['headers'] == {'Cookie': 'session=abc=='}

    def test_webauth_rejects_bad_header_format(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'add', 'credential', 'webauth',
            '-k', '#webapplication#https://app.example.com',
            '-l', 'Bad',
            '-H', 'no-equals-sign',
        ])
        assert result.exit_code != 0
        assert 'key=value' in result.output

    def test_webauth_requires_at_least_one_header(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'add', 'credential', 'webauth',
            '-k', '#webapplication#https://app.example.com',
            '-l', 'No headers',
        ])
        assert result.exit_code != 0
        assert '-H' in result.output or '--header' in result.output


class TestDeleteCredential:
    def test_delete_credential_generic_calls_sdk(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'delete', 'credential', 'generic', 'cred-abc-123',
            '-r', '#asset#example.com#1.2.3.4',
            '-t', 'active-directory',
        ])
        assert result.exit_code == 0, result.output
        fake_sdk.credentials.delete.assert_called_once_with(
            'cred-abc-123',
            '#asset#example.com#1.2.3.4',
            'active-directory',
        )

    def test_delete_credential_webauth_bakes_in_type(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'delete', 'credential', 'webauth', 'cred-abc-123',
            '-k', '#webapplication#https://app.example.com',
        ])
        assert result.exit_code == 0, result.output
        fake_sdk.credentials.delete.assert_called_once_with(
            'cred-abc-123',
            '#webapplication#https://app.example.com',
            'web-auth',
        )


class TestGetCredentialCLI:
    """Credential selection is forwarded to the backend handler unchanged."""

    def test_supplied_credential_id_passes_through(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'get', 'credential', 'cred-abc-123', '--type', 'aws',
        ])
        assert result.exit_code == 0, result.output
        fake_sdk.credentials.get.assert_called_once_with(
            'cred-abc-123', 'env-integration', 'aws', ['token'], resource_key=None,
        )

    def test_resource_key_without_credential_id(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'get', 'credential', '--type', 'aws',
            '--resource-key', '#asset#example.com#1.2.3.4',
        ])
        assert result.exit_code == 0, result.output
        fake_sdk.credentials.get.assert_called_once_with(
            '', 'env-integration', 'aws', ['token'],
            resource_key='#asset#example.com#1.2.3.4',
        )

    def test_web_auth_parameters_without_credential_id(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'get', 'credential', '--type', 'web-auth',
            '--resource-key', '#webapplication#https://app.example.com/',
            '--parameters', 'web-auth-mode', 'specific',
            '--parameters', 'web-auth-credential-id', 'selected-id',
        ])
        assert result.exit_code == 0, result.output
        fake_sdk.credentials.get.assert_called_once_with(
            '', 'env-integration', 'web-auth', ['token'],
            resource_key='#webapplication#https://app.example.com/',
            **{'web-auth-mode': 'specific', 'web-auth-credential-id': 'selected-id'},
        )

    def test_id_resource_key_parameters_and_format_pass_through(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'get', 'credential', 'selected-id', '--type', 'web-auth',
            '--category', 'env-integration', '--format', 'env',
            '--resource-key', '#webapplication#https://app.example.com/',
            '--parameters', 'web-auth-mode', 'none',
        ])
        assert result.exit_code == 0, result.output
        fake_sdk.credentials.get.assert_called_once_with(
            'selected-id', 'env-integration', 'web-auth', ['env'],
            resource_key='#webapplication#https://app.example.com/',
            **{'web-auth-mode': 'none'},
        )
        fake_sdk.credentials.format_output.assert_called_once_with(
            fake_sdk.credentials.get.return_value,
        )

    def test_selection_validation_is_delegated_to_backend(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, ['get', 'credential', '--type', 'aws'])
        assert result.exit_code == 0, result.output
        fake_sdk.credentials.get.assert_called_once_with(
            '', 'env-integration', 'aws', ['token'], resource_key=None,
        )

    def test_removed_resolution_option_is_rejected(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'get', 'credential', 'cred-abc-123', '--resolution', 'by-target',
        ])
        assert result.exit_code != 0
        assert 'No such option' in result.output
        assert '--resolution' in result.output
        fake_sdk.credentials.get.assert_not_called()

    def test_help_describes_handler_owned_selection(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, ['get', 'credential', '--help'])
        assert result.exit_code == 0, result.output
        assert '--resolution' not in result.output
        assert 'from-parent' not in result.output
        assert 'by-target' not in result.output
        assert 'backend' in result.output.lower()


class TestUpdateAssetSecret:
    def test_update_asset_with_secret_passes_through(self, runner, fake_sdk):
        result = _invoke(runner, fake_sdk, [
            'update', 'asset', '#webapplication#https://app.example.com',
            '--secret', 'cred-abc-123',
        ])
        assert result.exit_code == 0, result.output
        fake_sdk.assets.update.assert_called_once_with(
            '#webapplication#https://app.example.com',
            None,         # status
            '',           # surface (default)
            secret='cred-abc-123',
        )
