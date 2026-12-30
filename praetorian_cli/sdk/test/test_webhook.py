"""Offline checks for retirement of account-specific inbound webhooks."""
from unittest.mock import Mock

import pytest

from praetorian_cli.handlers.add import add
from praetorian_cli.handlers.delete import delete
from praetorian_cli.handlers.get import get
from praetorian_cli.sdk.chariot import Chariot
from praetorian_cli.sdk.mcp_server import MCPServer


@pytest.mark.parametrize('group', [add, get, delete])
def test_inbound_webhook_commands_removed(group):
    assert 'webhook' not in group.commands


def test_sdk_has_no_webhook_tools():
    sdk = Chariot(keychain=Mock())
    assert not hasattr(sdk, 'webhook')
    allowed = [
        'assets_get',
        'webhook_get_url',
        'webhook_get_record',
        'webhook_webhook_url',
        'webhook_upsert',
        'webhook_delete',
    ]
    assert set(MCPServer(sdk, allowed).discovered_tools) == {'assets_get'}


def test_integrations_list_hides_retired_links_and_keeps_outbound_webhooks():
    sdk = Chariot(keychain=Mock())
    outgoing = {'member': 'webhook', 'name': 'alerts'}
    sdk.search.by_key_prefix = Mock(return_value=([{'member': 'hook'}, outgoing], 'more'))

    assert sdk.integrations.list() == ([outgoing], 'more')
