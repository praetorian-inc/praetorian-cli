"""Offline tests for publishing file references only after a successful S3 upload."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from praetorian_cli.sdk.chariot import Chariot
from praetorian_cli.sdk.model.globals import DEFAULT_HTTP_TIMEOUT


@pytest.fixture
def upload_client(tmp_path):
    path = tmp_path / 'fixture.txt'
    path.write_bytes(b'synthetic upload contents')
    keychain = SimpleNamespace(base_url=lambda: 'https://api.example.test', headers=lambda: {})
    return Chariot(keychain), path


def response(status=200, body=None):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(body).encode() if body is not None else b''
    return result


@pytest.mark.parametrize('private', [False, True])
def test_upload_registers_after_s3_accepts_contents(upload_client, monkeypatch, private):
    client, path = upload_client
    api_requests = []
    s3_response = response()
    signed_url = 'https://s3.example.test/upload'
    signed_headers = {'X-Amz-Tagging': 'ttl=7d'}
    transferred = False

    def api_request(method, url, **kwargs):
        api_requests.append((method, url, kwargs))
        if method == 'PUT':
            return response(body={'url': signed_url, 'headers': signed_headers})
        assert method == 'PATCH'
        assert transferred, 'a file must not be registered before its contents are stored'
        return response()

    def put(url, **kwargs):
        nonlocal transferred
        assert url == signed_url
        assert kwargs['data'].read() == b'synthetic upload contents'
        assert kwargs['headers'] == signed_headers
        assert kwargs['timeout'] == DEFAULT_HTTP_TIMEOUT
        transferred = True
        return s3_response

    monkeypatch.setattr(client.session, 'request', api_request)
    monkeypatch.setattr(requests, 'put', put)

    result = client.files.add(str(path), 'home/shared-by/fixture.txt', praetorian=private)

    params = {'name': 'home/shared-by/fixture.txt'}
    if private:
        params['praetorian'] = 'true'
    assert [(method, url, kwargs['params']) for method, url, kwargs in api_requests] == [
        ('PUT', 'https://api.example.test/file', params | {'pending': 'true'}),
        ('PATCH', 'https://api.example.test/file', params),
    ]
    assert result is s3_response, 'preserve the SDK upload return contract'


@pytest.mark.parametrize('failure', [response(403), requests.ConnectionError('connection interrupted')])
def test_failed_s3_upload_never_registers_file(upload_client, monkeypatch, failure):
    client, path = upload_client
    api = Mock(return_value=response(body={'url': 'https://s3.example.test/upload'}))
    put = Mock(side_effect=failure) if isinstance(failure, Exception) else Mock(return_value=failure)
    monkeypatch.setattr(client.session, 'request', api)
    monkeypatch.setattr(requests, 'put', put)

    with pytest.raises(Exception, match='connection interrupted' if isinstance(failure, Exception) else r'\[403\]'):
        client.files.add(str(path), 'home/shared-by/rejected.txt')

    assert [call.args[0] for call in api.call_args_list] == ['PUT']
    assert put.call_args.kwargs['headers'] == {}


def test_presign_failure_does_not_transfer_or_register(upload_client, monkeypatch):
    client, path = upload_client
    api = Mock(return_value=response(400))
    put = Mock()
    monkeypatch.setattr(client.session, 'request', api)
    monkeypatch.setattr(requests, 'put', put)

    with pytest.raises(Exception, match=r'\[400\]'):
        client.files.add(str(path), 'home/shared-by/rejected.txt')

    assert [call.args[0] for call in api.call_args_list] == ['PUT']
    put.assert_not_called()


def test_registration_failure_is_not_reported_as_upload_success(upload_client, monkeypatch):
    client, path = upload_client
    api = Mock(side_effect=[response(body={'url': 'https://s3.example.test/upload'}), response(500)])
    put = Mock(return_value=response())
    monkeypatch.setattr(client.session, 'request', api)
    monkeypatch.setattr(requests, 'put', put)

    with pytest.raises(Exception, match=r'\[500\]'):
        client.files.add(str(path), 'home/shared-by/unregistered.txt')

    assert [call.args[0] for call in api.call_args_list] == ['PUT', 'PATCH']
    put.assert_called_once()


def test_encrypted_upload_keeps_direct_api_flow(upload_client, monkeypatch):
    client, path = upload_client
    result = response()
    api = Mock(return_value=result)
    put = Mock()
    monkeypatch.setattr(client.session, 'request', api)
    monkeypatch.setattr(requests, 'put', put)

    assert client.files.add(str(path), '_encrypted/fixture.txt') is result

    api.assert_called_once()
    assert api.call_args.args == ('PUT', 'https://api.example.test/encrypted-file')
    assert api.call_args.kwargs['params'] == {'name': '_encrypted/fixture.txt'}
    put.assert_not_called()
