"""Unit tests for how `sdk.jobs.add` sends credentials to the job API."""
from unittest.mock import MagicMock

import pytest

from praetorian_cli.sdk.entities.jobs import Jobs

CREDENTIAL_ID = '11111111-2222-4333-8444-555555555555'
WEB_APPLICATION = '#webapplication#https://app.example.com/'


def add(target_key, config=None, credentials=None):
    api = MagicMock()
    Jobs(api).add(target_key, ['crawler'], config, credentials)
    api.force_add.assert_called_once()
    kind, body = api.force_add.call_args.args
    assert kind == 'job'
    return body


def test_web_application_credential_selects_web_auth_login():
    body = add(WEB_APPLICATION, '{"run-type":"login"}', [CREDENTIAL_ID])

    assert body['config'] == {
        'run-type': 'login',
        'web-auth-mode': 'specific',
        'web-auth-credential-id': CREDENTIAL_ID,
    }
    assert 'credential_ids' not in body


def test_webpage_credential_selects_web_auth_login_without_config():
    body = add('#webpage#https://app.example.com/home', None, (CREDENTIAL_ID,))

    assert body['config'] == {'web-auth-mode': 'specific', 'web-auth-credential-id': CREDENTIAL_ID}
    assert 'credential_ids' not in body


def test_web_auth_credential_id_is_sent_in_canonical_form():
    body = add(WEB_APPLICATION, None, [CREDENTIAL_ID.upper()])

    assert body['config']['web-auth-credential-id'] == CREDENTIAL_ID


def test_other_targets_still_attach_credential_ids():
    body = add('#asset#example.com#1.2.3.4', '{"run-type":"login"}', [CREDENTIAL_ID])

    assert body['credential_ids'] == [CREDENTIAL_ID]
    assert body['config'] == {'run-type': 'login'}


def test_web_application_without_credential_leaves_config_untouched():
    body = add(WEB_APPLICATION, '{"web-auth-mode":"none"}')

    assert body['config'] == {'web-auth-mode': 'none'}
    assert 'credential_ids' not in body


def test_no_config_and_no_credentials_sends_neither():
    body = add(WEB_APPLICATION)

    assert body == {'key': WEB_APPLICATION, 'capabilities': ['crawler']}


@pytest.mark.parametrize(
    'config, credentials, message',
    [
        (None, [CREDENTIAL_ID, '66666666-7777-4888-9999-aaaaaaaaaaaa'], 'one identity'),
        (None, ['Admin login'], 'not a credential ID'),
        ('{"web-auth-mode":"none"}', [CREDENTIAL_ID], 'not both'),
        ('{"web-auth-credential-id":"x"}', [CREDENTIAL_ID], 'not both'),
    ],
)
def test_web_application_rejects_ambiguous_selection(config, credentials, message):
    api = MagicMock()

    with pytest.raises(Exception, match=message):
        Jobs(api).add(WEB_APPLICATION, ['crawler'], config, credentials)

    api.force_add.assert_not_called()
