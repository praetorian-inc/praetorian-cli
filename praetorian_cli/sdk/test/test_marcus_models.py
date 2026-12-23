import re
from io import StringIO
from itertools import repeat
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
import requests
from click.testing import CliRunner
from prompt_toolkit import PromptSession
from prompt_toolkit.application import create_app_session, get_app
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.data_structures import Size
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import to_formatted_text
from prompt_toolkit.formatted_text.utils import fragment_list_to_text
from prompt_toolkit.input import DummyInput, create_pipe_input
from prompt_toolkit.output import DummyOutput

from praetorian_cli.handlers import agent, cli_decorators
from praetorian_cli.sdk.chariot import Chariot
from praetorian_cli.sdk.exceptions import AuthenticationError
from praetorian_cli.sdk.keychain import Keychain
from praetorian_cli.sdk.test.http_responses import response
from praetorian_cli.ui.console.commands import marcus
from praetorian_cli.ui.console.console import GuardConsole


OPUS = {'id': 'tier:a', 'shortName': 'opus', 'name': 'Claude Opus 4.6', 'description': 'Complex work'}
GPT = {'id': 'tier:b', 'shortName': 'gpt', 'name': 'GPT-5.4', 'description': 'General work'}
DEFAULT = dict(OPUS, id='default', shortName='default', description='Use the account default')
STANDARD = [DEFAULT, OPUS, GPT]
RESTRICTED = {'id': 'tier:c', 'shortName': 'c1', 'name': 'C1', 'description': 'Restricted'}
DENIED = {'code': 'request_denied', 'error': 'Access denied.'}
ACCOUNT = 'tenant@example.test'
CHAT = 'chat-1'
MODELS = 'https://api.invalid/planner/models'
PLANNER = 'https://api.invalid/planner'
RECOVERY = 'Use /model to choose another.'
UNAVAILABLE = {'code': 'selection_unavailable', 'error': (
    'GPT-5.4 is unavailable because its provider is turned off. ' + RECOVERY
)}
FAILED = 'This request could not be completed.'
AI_DISABLED = {'error': 'AI inference features are disabled for this account'}


def catalog(current='default', rows=STANDARD):
    return response(body={'models': rows, 'current': current})


def writes(chat):
    return [req for req in chat.request.call_args_list if req.args[0] != 'GET']


def suggestions(completer, text):
    if not completer:
        return []
    return list(completer.get_completions(Document(text), CompleteEvent(text_inserted=True)))


def invoke_console(sdk, monkeypatch, commands, account):
    monkeypatch.setattr(cli_decorators, '_check_for_update', lambda: None)
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        pipe.send_text(commands + 'exit\r')
        result = CliRunner().invoke(agent.console, ['--account', account] if account else [], obj=sdk)
    assert result.exit_code == 0, result.output
    return result


@pytest.fixture
def chat(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    sdk = Chariot(Keychain(account='previous@example.test', filepath=tmp_path / 'keychain.ini'))
    sdk.keychain.base_url = lambda: 'https://api.invalid'
    sdk.keychain.username = lambda: 'operator@praetorian.com'
    transport = Mock(return_value=catalog())
    output = StringIO()
    prompts, completers, accounts = [], [], []
    with create_app_session(input=DummyInput(), output=DummyOutput()):
        console = GuardConsole(sdk, account=ACCOUNT)
        console.context.conversation_id = CHAT
        console.console.file = output
        console.console.width = 160

        def run(*commands):
            lines = iter((*commands, '/back'))

            def prompt(session, message, **kwargs):
                prompts.append(fragment_list_to_text(to_formatted_text(message)))
                completers.append(kwargs.get('completer', session.completer))
                line = next(lines)
                return line() if callable(line) else line

            monkeypatch.setattr(PromptSession, 'prompt', prompt)
            output.seek(0)
            output.truncate()
            prompts.clear()
            completers.clear()
            console._cmd_marcus([])
            return output.getvalue()

        def request(*args, **kwargs):
            accounts.append(sdk.keychain.account)
            return transport(*args, **kwargs)

        sdk.chariot_request = request
        yield SimpleNamespace(
            run=run, sdk=sdk, console=console, context=console.context,
            request=transport, prompts=prompts, completers=completers,
            output=output, accounts=accounts,
        )


def test_visibility_console_account_applies_before_marcus(chat, monkeypatch):
    chat.request.return_value = response(body={})
    invoke_console(chat.sdk, monkeypatch, 'assets\r', 'chosen@example.test')

    assert chat.accounts == ['chosen@example.test']


@pytest.mark.parametrize('account, current, rows, name', [
    (ACCOUNT, 'tier:b', STANDARD, 'GPT-5.4'),
    (None, 'default', [dict(DEFAULT, name='GPT-5.4'), GPT], 'GPT-5.4'),
    (ACCOUNT, 'tier:c', STANDARD + [RESTRICTED], 'C1'),
    (ACCOUNT, '', STANDARD, None),
], ids=['override', 'sdk-account', 'server-granted', 'unavailable'])
def test_visibility_follows_server_for_active_account(chat, account, current, rows, name):
    chat.context.account = account
    if account is None:
        chat.sdk.keychain.account = 'previous@example.test'
    chat.request.return_value = catalog(current, rows)

    output = chat.run('/unknown')

    assert chat.request.call_args_list == [
        call('GET', MODELS, params={'conversationId': CHAT})
    ] * len(chat.prompts)
    assert chat.accounts == [account or 'previous@example.test'] * len(chat.prompts)
    assert output.count('/model') == 2
    assert len(chat.prompts) == 2
    for prompt in chat.prompts:
        if name:
            assert name in prompt
        else:
            assert all(row['name'] not in prompt for row in rows)


@pytest.mark.parametrize('reply', [
    response(403, DENIED),
    response(500, {'error': 'raw provider details /model GPT-5.4'}),
    TimeoutError('raw provider details /model GPT-5.4'),
    response(body={'models': STANDARD}),
    catalog('absent'),
    catalog(rows=[]),
    catalog(rows=[OPUS, DEFAULT]),
    catalog(rows=[DEFAULT, OPUS, dict(GPT, id=OPUS['id'])]),
    catalog(rows=[DEFAULT, OPUS, dict(GPT, shortName='opus')]),
    catalog(rows=[DEFAULT, dict(OPUS, description=None)]),
], ids=['denied', 'lookup-error', 'network', 'missing-current', 'unknown-current',
        'empty-list', 'no-default-first', 'duplicate-id', 'duplicate-alias', 'invalid-row'])
def test_visibility_unverified_never_offers_selection(chat, reply):
    chat.request.side_effect = repeat(reply)

    output = chat.run('/unknown', '/query')

    assert chat.request.called
    assert '/query' in output and chat.context.mode == 'query'
    assert 'raw provider details' not in output
    assert '/model' not in output
    assert all(row['name'] not in output + ''.join(chat.prompts) for row in STANDARD)
    assert all(not suggestions(c, '/model ') for c in chat.completers)


@pytest.mark.parametrize('change', ['account', 'conversation', 'session', 'keychain'])
def test_visibility_stale_lookup_discarded(chat, change):
    def delayed_get(*args, **kwargs):
        if change == 'account':
            chat.context.account = 'other@example.test'
        elif change == 'conversation':
            chat.context.conversation_id = 'other-chat'
        elif change == 'session':
            chat.sdk.session = object()
        else:
            chat.sdk.keychain = Keychain(account=ACCOUNT)
        chat.request.side_effect = None
        chat.request.return_value = response(403, DENIED)
        return catalog('tier:b')

    chat.request.side_effect = delayed_get
    output = chat.run()

    assert chat.request.called
    assert '/model' not in output
    assert 'GPT-5.4' not in output + ''.join(chat.prompts)


@pytest.mark.parametrize('command', ['/model', '/model gpt', '/unknown'])
def test_visibility_revoked_during_prompt_suppresses_selection(chat, command):
    chat.context.conversation_id = None

    def revoke():
        chat.output.seek(0)
        chat.output.truncate()
        chat.request.return_value = response(403, DENIED)
        return command

    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        pipe.send_text('\r')
        output = chat.run(revoke)

    assert 'Claude Opus 4.6' in chat.prompts[0]
    assert 'Claude Opus 4.6' not in chat.prompts[-1]
    assert not suggestions(chat.completers[-1], '/model ')
    if command == '/unknown':
        assert 'Unknown command' in output and '/query' in output and '/back' in output
    assert '/model' not in output
    assert 'pending' not in output.lower() and 'GPT-5.4' not in output
    assert not writes(chat)


@pytest.mark.parametrize('extra', [[], [RESTRICTED]], ids=['api-key', 'server-granted'])
def test_picker_space_shows_allowed_rows_only(chat, extra):
    chat.sdk.keychain.has_api_key = lambda: not extra
    chat.sdk.keychain.username = lambda: None
    rows = STANDARD + extra
    chat.request.return_value = catalog(rows=rows)

    chat.run()

    completer = chat.completers[0]
    assert '/model' in [item.text for item in suggestions(completer, '/mo')]
    options = suggestions(completer, '/model ')
    assert [item.text for item in options] == [row['shortName'] for row in rows]
    for item, row in zip(options, rows):
        label = item.display_text + ' ' + item.display_meta_text
        assert row['shortName'] in label
        assert f"{row['name']} · {row['description']}" in label
        assert '✓' not in label
    assert not suggestions(chat.console.session.completer, '/mo')


@pytest.mark.parametrize('current, keys, picked', [
    ('tier:a', '\x1b[B\x1b[A\x1b[B\r', 'tier:b'),
    ('tier:a', '\x1b[A\r', 'default'),
    ('tier:a', '\x1b', None),
    ('', '\r', 'default'),
], ids=['down-up-down-enter', 'up-enter', 'cancel', 'empty-current'])
def test_picker_keyboard_and_current(chat, current, keys, picked):
    terminal = DummyOutput()
    screen = StringIO()
    terminal.write = screen.write
    chat.request.return_value = catalog(current)
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=terminal):
        pipe.send_text(keys)
        chat.run('/model')

    display = screen.getvalue()
    assert 'Select model' in display
    assert display.index('default') < display.index('opus') < display.index('gpt')
    assert 'effort' not in display.lower() and 'new sessions' not in display.lower()
    if current:
        assert re.search(r'❯\s+2\.\s+✓\s+opus\s+Claude Opus 4\.6\s+·', display)
    else:
        assert '✓' not in display and re.search(r'❯\s+1\.\s+default', display)
    assert 'Enter to save' in display and 'Esc to cancel' in display
    assert writes(chat) == ([] if not picked else [
        call('PUT', MODELS, json={'conversationId': CHAT, 'model': picked})
    ])


def rendered_text(app):
    screen = app.renderer.last_rendered_screen
    return '\n'.join(''.join(line[x].char for x in sorted(line)) for line in screen.data_buffer.values())


def test_picker_open_prompt_hides_hint_label_and_completions_on_session_change(chat, monkeypatch):
    monkeypatch.setenv('TERM', 'xterm-256color')
    frames = []
    terminal = DummyOutput()

    def render():
        app = get_app()
        if app.is_done or not app.renderer.last_rendered_screen:
            return
        if not frames and app.current_buffer.text != '/model ':
            return
        completer = app.current_buffer.completer
        options = suggestions(completer, '/mo') + suggestions(completer, '/model ')
        frames.append((rendered_text(app), [item.text for item in options]))
        if len(frames) == 1:
            chat.sdk.session = object()
            chat.request.return_value = response(403, DENIED)
            app.invalidate()
        elif len(frames) == 2:
            pipe.send_text('\x15/back\r')

    terminal.flush = render
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=terminal):
        pipe.send_text('/model ')
        chat.console._cmd_marcus([])

    before, options = frames[0]
    assert OPUS['name'] in before and '[model]' in before
    assert '/model' in options and 'gpt' in options
    after, options = frames[1]
    assert not options
    assert '[model]' not in after and OPUS['name'] not in after and GPT['name'] not in after
    assert not writes(chat)


def picker_down_enter(chat, *, size=None, on_open=None):
    frames = []
    terminal = DummyOutput()
    if size:
        terminal.get_size = lambda: size

    def render():
        app = get_app()
        if app.is_done or not app.renderer.last_rendered_screen:
            return
        frames.append(rendered_text(app))
        if len(frames) == 1:
            if on_open:
                on_open()
            pipe.send_text('\x1b[B')
        else:
            pipe.send_text('\r')

    terminal.flush = render
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=terminal):
        output = chat.run('/model')
    return frames, output


@pytest.mark.parametrize('columns, rows', [(44, 16), (80, 16), (44, 6)])
def test_picker_navigation_at_terminal_size(chat, columns, rows):
    chat.request.return_value = catalog('tier:a', [
        DEFAULT, dict(OPUS, description='Complex reasoning and analysis'),
        dict(GPT, description='Detailed answers and coding'),
    ])

    frames, _ = picker_down_enter(chat, size=Size(rows=rows, columns=columns))
    before, after = frames[:2]

    assert writes(chat) == [call('PUT', MODELS, json={'conversationId': CHAT, 'model': 'tier:b'})]
    assert '❯ 2. ✓ opus' in before and '❯ 3.   gpt' in after
    assert 'Esc to cancel' in before and 'Esc to cancel' in after
    if rows == 16:
        assert '2. ✓ opus' in after
        if columns == 44:
            assert re.search(r'Complex *\n {16}reasoning and analysis', after)
            assert re.search(r'Detailed answers *\n {16}and coding', after)
        else:
            assert 'Claude Opus 4.6 · Complex reasoning and analysis' in after
            assert 'GPT-5.4 · Detailed answers and coding' in after
            assert '↑/↓ to navigate · Enter to save · Esc to cancel' in after


def test_picker_session_change_before_enter_discards_choice(chat):
    def change_session():
        chat.sdk.session = object()
        chat.request.return_value = response(403, DENIED)

    frames, output = picker_down_enter(chat, on_open=change_session)

    assert 'Select model' in frames[0] and GPT['name'] in frames[0]
    for text in ('Select model', OPUS['name'], GPT['name'], 'Enter to save'):
        assert text not in ''.join(frames[1:])
    assert not writes(chat) and 'Switched' not in output
    assert 'Claude Opus 4.6' not in chat.prompts[-1]


def test_picker_rejects_extra_or_unknown_arguments_before_saving(chat):
    output = chat.run('/model c1', '/model opus extra', '/modelx gpt', '/model gpt')

    assert output.lower().count('short name') == 2
    assert 'Unknown command' in output
    assert writes(chat) == [
        call('PUT', MODELS, json={'conversationId': CHAT, 'model': 'tier:b'})
    ]


@pytest.fixture
def prompt_history(monkeypatch):
    history = SimpleNamespace(before=[], remembered=[])
    prompt = PromptSession.prompt

    def record_history(session, *args, **kwargs):
        history.before.append(session.history.get_strings())
        line = prompt(session, *args, **kwargs)
        history.remembered.extend(session.history.get_strings())
        return line

    monkeypatch.setattr(PromptSession, 'prompt', record_history)
    return history


@pytest.mark.parametrize('staff', [True, False], ids=['staff', 'customer'])
@pytest.mark.parametrize('term', ['dumb', 'xterm-256color'])
def test_picker_commands_never_reach_history_or_chat(chat, monkeypatch, tmp_path, staff, term, prompt_history):
    monkeypatch.setenv('TERM', term)
    remembered = prompt_history.remembered
    if not staff:
        chat.request.return_value = response(403, DENIED)
    result = invoke_console(chat.sdk, monkeypatch, 'marcus\r/model gpt\r/query\r/agent\r/back\r', ACCOUNT)

    assert 'Switched to query mode' in result.output
    assert 'Switched to agent mode' in result.output
    history = (tmp_path / '.praetorian' / 'console_history').read_text()
    assert 'marcus' in history and '/model' not in history and 'gpt' not in history
    assert 'marcus' in remembered and '/model gpt' not in remembered
    assert all(req.args == ('GET', MODELS) for req in chat.request.call_args_list)
    assert set(chat.accounts) == {ACCOUNT}
    if staff:
        assert '/model' in result.output and 'GPT-5.4' in result.output
    else:
        assert 'Unknown command' in result.output
        assert '/model' not in result.output and 'gpt' not in result.output.lower()


@pytest.fixture
def planner(chat, monkeypatch):
    state = SimpleNamespace(
        lookup=catalog(), put=Mock(), post=Mock(),
        before_write=[], messages=[], reads=[], read_accounts=[],
    )

    def request(method, url, **kwargs):
        if method == 'GET':
            return state.lookup
        state.before_write.append(chat.output.getvalue())
        return {'PUT': state.put, 'POST': state.post}[method]()

    def read_messages(prefix, **kwargs):
        state.reads.append((prefix, state.post.call_count))
        state.read_accounts.append(chat.sdk.keychain.account)
        return list(state.messages), None

    chat.request.side_effect = request
    chat.sdk.search.by_key_prefix = read_messages
    monkeypatch.setattr(marcus, 'time', SimpleNamespace(
        monotonic=lambda: 0, sleep=lambda _: pytest.fail('Missed immediate response'),
    ))
    return state


@pytest.mark.parametrize('override', [None, 'override@example.test'], ids=['saved', 'explicit'])
@pytest.mark.parametrize('commands, staff', [
    ('marcus\rHello\r/back\r', True),
    ('marcus\rHello\r/back\r', False),
    ('ask Hello\r', None),
], ids=['staff', 'customer', 'ask'])
def test_visibility_first_input_with_saved_profile(chat, planner, monkeypatch, override, commands, staff):
    monkeypatch.delenv('PRAETORIAN_CLI_API', raising=False)
    keychain = Keychain(profile='saved', data=f'[saved]\napi=https://api.invalid\nclient_id=demo\naccount={ACCOUNT}')
    keychain.token = lambda: 'offline'
    sdk = Chariot(keychain)
    sdk.session.request = chat.request
    sdk.search.by_key_prefix = chat.sdk.search.by_key_prefix
    if not staff:
        planner.lookup = response(403, DENIED)
    planner.post.return_value = response(body={'conversation': {'uuid': CHAT}})
    planner.messages.append({'key': f'#message#{CHAT}#1', 'role': 'chariot', 'content': 'First reply'})

    result = invoke_console(sdk, monkeypatch, commands, override)

    assert [(req.args, req.kwargs['json']) for req in writes(chat)] == [
        (('POST', PLANNER), {'message': 'Hello', 'mode': 'agent'}),
    ]
    assert {req.kwargs['headers']['account'] for req in chat.request.call_args_list} == {override or ACCOUNT}
    assert planner.reads == [(f'#message#{CHAT}#', 1)]
    assert result.output.count('First reply') == 1
    assert ('/model' in result.output) == bool(staff)


def test_persistence_immediate_save_reopen_and_reset(chat, planner):
    acknowledgments = iter([catalog('tier:b'), catalog()])

    def save():
        planner.lookup = next(acknowledgments)
        return planner.lookup

    planner.put.side_effect = save
    output = chat.run('/model gpt')

    assert writes(chat) == [call('PUT', MODELS, json={'conversationId': CHAT, 'model': 'tier:b'})]
    assert 'Switched to' not in planner.before_write[0]
    assert output.count('Switched to GPT-5.4.') == 1
    assert 'Claude Opus 4.6' in chat.prompts[0] and 'GPT-5.4' in chat.prompts[1]

    reopened = chat.run()
    assert 'GPT-5.4' in chat.prompts[0] and 'Switched' not in reopened
    chat.context.conversation_id = 'chat-2'
    planner.lookup = catalog()
    chat.run()
    assert 'Claude Opus 4.6' in chat.prompts[0]
    assert chat.request.call_args == call('GET', MODELS, params={'conversationId': 'chat-2'})
    chat.context.conversation_id = CHAT
    planner.lookup = catalog('tier:b')

    chat.run('/model default')
    assert writes(chat)[1:] == [call('PUT', MODELS, json={'conversationId': CHAT, 'model': 'default'})]
    assert 'GPT-5.4' in chat.prompts[0] and 'Claude Opus 4.6' in chat.prompts[-1]


@pytest.mark.parametrize('reply', [
    response(503, {'error': 'private diagnostics'}),
    catalog('tier:a'),
    TimeoutError('private diagnostics'),
], ids=['unavailable', 'wrong-ack', 'network'])
def test_persistence_rejected_put_preserves_prior_selection(chat, planner, reply):
    planner.put.side_effect = [reply]
    output = chat.run('/model gpt')

    assert writes(chat) == [call('PUT', MODELS, json={'conversationId': CHAT, 'model': 'tier:b'})]
    assert RECOVERY in output
    assert 'Switched' not in output and 'private diagnostics' not in output
    assert 'Claude Opus 4.6' in chat.prompts[-1]


@pytest.mark.parametrize('change', ['user', 'account', 'conversation', 'revoked'])
def test_persistence_late_ack_is_private(chat, planner, change):
    def change_before_ack():
        if change == 'user':
            chat.sdk.keychain.profile = 'customer'
        elif change == 'account':
            chat.context.account = 'someone@example.test'
        elif change == 'conversation':
            chat.context.conversation_id = 'different-chat'
        planner.lookup = response(403, DENIED)
        return catalog('tier:b')

    planner.put.side_effect = change_before_ack
    output = chat.run('/model gpt', '/model gpt')

    assert len(writes(chat)) == 1
    assert 'Switched' not in output and 'GPT-5.4' not in output
    assert 'GPT-5.4' not in chat.prompts[-1]
    assert not suggestions(chat.completers[-1], '/model ')


@pytest.fixture
def new_chat(chat, planner):
    chat.context.conversation_id = None

    def accept():
        planner.lookup = catalog('tier:b')
        planner.messages.append({
            'key': f'#message#{CHAT}#{planner.post.call_count}',
            'role': 'chariot', 'content': f'Reply {planner.post.call_count}',
        })
        return response(body={'conversation': {'uuid': CHAT}})

    planner.post.side_effect = accept
    return accept


def test_persistence_history_survives_creation_until_new(chat, new_chat, prompt_history):
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        pipe.send_text('/model gpt\rFirst\r/new\r/back\r')
        chat.console._cmd_marcus([])

    assert 'Reply 1' in chat.output.getvalue()
    assert 'First' in prompt_history.before[2]
    assert 'First' not in prompt_history.before[3]
    assert '/model gpt' not in prompt_history.remembered


@pytest.mark.parametrize('mode', ['agent', 'query'])
def test_persistence_pending_submitted_once_on_creation(chat, planner, mode, new_chat):
    output = chat.run(f'/{mode}', '/model gpt', 'First', 'Second')

    assert chat.request.call_args_list[0] == call('GET', MODELS, params={})
    assert writes(chat) == [
        call('POST', PLANNER, json={'message': 'First', 'mode': mode, 'model': 'tier:b'}),
        call('POST', PLANNER, json={'message': 'Second', 'mode': mode, 'conversationId': CHAT}),
    ]
    assert set(chat.accounts) == {ACCOUNT}
    assert 'pending' in chat.prompts[2].lower() and 'GPT-5.4' in chat.prompts[2]
    assert 'Switched to GPT-5.4' not in planner.before_write[0]
    assert output.count('Switched to GPT-5.4.') == 1
    assert 'GPT-5.4' in chat.prompts[-1] and 'pending' not in chat.prompts[-1].lower()
    assert 'Reply 1' in output and 'Reply 2' in output
    assert 'tier:b' not in output
    assert 'GPT-5.4' not in output.split('Reply 1', 1)[1].split('Thinking')[0]


@pytest.mark.parametrize('clear', ['new', 'back', 'session', 'user'])
def test_persistence_unsent_choice_does_not_follow_next_chat(chat, planner, clear):
    chat.context.conversation_id = None
    if clear == 'back':
        chat.run('/model gpt')
        assert 'pending' in chat.prompts[-1].lower()
        chat.run()
    else:
        def clear_context():
            if clear == 'user':
                chat.sdk.keychain.profile = 'other'
            elif clear == 'session':
                chat.sdk.session = object()
            return '/new' if clear == 'new' else 'do not send under new credentials'

        chat.run('/model gpt', clear_context)
        assert 'pending' in chat.prompts[1].lower()

    assert 'Claude Opus 4.6' in chat.prompts[-1]
    assert 'pending' not in chat.prompts[-1].lower()
    assert not writes(chat)


@pytest.mark.parametrize('conversation, reply', [
    (CHAT, response(403, DENIED)),
    (CHAT, response(403, AI_DISABLED)),
    (None, response(403, DENIED)),
    (None, response(403, {'error': 'private diagnostics /model GPT-5.4'})),
    (CHAT, response(409, UNAVAILABLE)),
    (CHAT, response(500, {'error': 'private diagnostics /model GPT-5.4'})),
], ids=['denied', 'disabled-existing', 'new-denied', 'new-ambiguous', 'stale-detail', 'server-error'])
def test_failure_no_account_fallback_or_disclosure(chat, planner, conversation, reply):
    chat.context.conversation_id = conversation
    planner.lookup = response(403, DENIED)
    planner.post.return_value = reply

    output = chat.run('/model', '/model gpt', 'Hello')

    body = {'message': 'Hello', 'mode': 'agent'}
    if conversation:
        body['conversationId'] = conversation
    assert writes(chat) == [call('POST', PLANNER, json=body)]
    assert set(chat.accounts) == {ACCOUNT}
    assert chat.context.conversation_id == conversation
    assert all(count == 0 for _, count in planner.reads)
    assert 'Access denied.' in output or FAILED in output
    assert all(token not in output for token in (
        '/model', 'GPT', 'private diagnostics', 'routing through', 'Select model', 'tier:b',
    ))


@pytest.mark.parametrize('permission', [
    'staff', 'reopened', 'revoked', 'changed-account', 'malformed', 'restricted',
])
def test_failure_details_require_fresh_same_account_authorization(chat, planner, permission):
    reopened = permission in ('reopened', 'malformed', 'restricted')
    planner.lookup = catalog('', [DEFAULT, OPUS]) if reopened else catalog('tier:b')

    def refuse():
        if permission == 'revoked':
            planner.lookup = response(403, DENIED)
        else:
            planner.lookup = catalog('', [DEFAULT, OPUS])
        if permission == 'changed-account':
            chat.context.account = 'other@example.test'
        if permission == 'malformed':
            return response(409, dict(UNAVAILABLE, error='Private diagnostics [beryl] /model c1'))
        if permission == 'restricted':
            return response(409, dict(UNAVAILABLE, error=UNAVAILABLE['error'].replace('GPT-5.4', 'C1')))
        return response(409, UNAVAILABLE)

    planner.post.side_effect = refuse
    output = chat.run('Hello')
    after = output[len(planner.before_write[0]):]

    assert len(writes(chat)) == 1 and all(count == 0 for _, count in planner.reads)
    assert 'GPT-5.4' not in chat.prompts[-1]
    if permission in ('staff', 'reopened'):
        assert UNAVAILABLE['error'] in after
    elif permission in ('malformed', 'restricted'):
        assert RECOVERY in after
        assert 'diagnostics' not in after and 'c1' not in after.lower()
    else:
        assert 'GPT-5.4' not in after and '/model' not in after


@pytest.mark.parametrize('error', [DENIED, AI_DISABLED], ids=['denied', 'disabled'])
def test_failure_rejected_staged_selection_never_retries_as_default(chat, planner, error):
    chat.context.conversation_id = None
    planner.post.return_value = response(403, error)
    output = chat.run('/model gpt', 'First')

    assert writes(chat) == [call('POST', PLANNER, json={
        'message': 'First', 'mode': 'agent', 'model': 'tier:b',
    })]
    assert chat.context.conversation_id is None and not planner.reads
    assert set(chat.accounts) == {ACCOUNT}
    assert 'Switched to GPT-5.4' not in output


@pytest.mark.parametrize('access, status, content', [
    ('staff', 'failed', FAILED),
    ('customer', 'failed', FAILED),
    ('revoked', 'failed', FAILED),
    ('staff', 'completed', FAILED),
    ('staff', 'failed', 'Other failure'),
    ('staff', 'completed', 'Ordinary reply'),
    ('customer', 'completed', 'Ordinary reply'),
], ids=['staff', 'denied', 'revoked', 'ordinary-same-text', 'different-error', 'staff-answer', 'customer-answer'])
def test_failure_immediate_terminal_event_or_ordinary_reply(chat, planner, access, status, content):
    planner.lookup = response(403, DENIED) if access == 'customer' else catalog('tier:b')
    planner.messages.append({'key': f'#message#{CHAT}#1', 'role': 'chariot', 'content': 'Old answer'})

    def finish():
        if access == 'revoked':
            planner.lookup = response(403, DENIED)
        planner.messages.extend([
            {'key': f'#message#{CHAT}#2', 'role': 'user', 'content': FAILED, 'status': 'failed'},
            {'key': f'#message#{CHAT}#3', 'role': 'chariot', 'content': content, 'status': status},
        ])
        return response(body={'conversation': {'uuid': CHAT}})

    planner.post.side_effect = finish
    output = chat.run('/query', 'Hello')

    assert writes(chat) == [call('POST', PLANNER, json={
        'conversationId': CHAT, 'message': 'Hello', 'mode': 'query',
    })]
    assert 'Old answer' not in output and 'Timed out' not in output
    if access == 'staff' and status == 'completed':
        assert 'GPT-5.4' in chat.prompts[-1]
        assert 'GPT-5.4' in chat.prompts[-2]
        assert 'GPT-5.4' not in output.split(content, 1)[-1]
    assert set(chat.accounts) == {ACCOUNT}
    if access == 'staff' and status == 'failed' and content == FAILED:
        assert 'GPT-5.4 could not answer.' in output and RECOVERY in output
    else:
        assert content in output and RECOVERY not in output
    if access == 'customer':
        assert '/model' not in output and 'GPT-5.4' not in output + ''.join(chat.prompts)
    if access == 'revoked':
        assert 'GPT-5.4' in chat.prompts[-2] and 'GPT-5.4' not in chat.prompts[-1]
        assert 'GPT-5.4' not in output[len(planner.before_write[0]):]


@pytest.mark.parametrize('failure', ['terminal', '409'])
def test_failure_ask_keeps_model_errors_generic(chat, planner, failure):
    def fail():
        if failure == '409':
            return response(409, UNAVAILABLE)
        planner.messages.append({
            'key': f'#message#{CHAT}#1', 'role': 'chariot', 'status': 'failed', 'content': FAILED,
        })
        return response(body={'conversation': {'uuid': CHAT}})

    planner.post.side_effect = fail
    chat.console._cmd_ask(['Hello'])
    output = chat.output.getvalue()

    assert writes(chat) == [call('POST', PLANNER, json={
        'conversationId': CHAT, 'message': 'Hello', 'mode': 'agent',
    })]
    assert chat.context.conversation_id == CHAT
    assert any(count for _, count in planner.reads) == (failure == 'terminal')
    assert FAILED in output
    assert all(text not in output for text in ('/model', 'GPT-5.4', 'provider', 'unavailable'))


@pytest.mark.parametrize('reply, category', [
    (AuthenticationError('private /model GPT-5.4'), r'authenticat|credential|sign in|log in'),
    (response(401, {'error': 'private /model GPT-5.4'}), r'authenticat|credential|sign in|log in'),
    (requests.ConnectionError('private /model GPT-5.4'), r'connect|network|transport'),
], ids=['credentials', '401', 'connection'])
def test_failure_ask_distinguishes_safe_errors(chat, planner, reply, category):
    planner.post.side_effect = [reply]
    chat.console._cmd_ask(['Hello'])
    output = chat.output.getvalue()

    assert len(writes(chat)) == 1 and chat.context.conversation_id == CHAT
    assert all(text not in output for text in ('private', '/model', 'GPT-5.4'))
    assert re.search(category, output, re.I)


@pytest.mark.parametrize('change', ['none', 'profile', 'account'])
def test_failure_successful_fallback_scopes_followup(chat, planner, new_chat, change):
    def post():
        if planner.post.call_count == 1:
            return response(403, AI_DISABLED)
        if planner.post.call_count > 2 and change != 'none':
            return response(403, DENIED)
        return new_chat()

    planner.post.side_effect = post
    chat.console._cmd_ask(['First'])
    assert chat.context.conversation_id == CHAT and 'Reply 2' in chat.output.getvalue()
    assert chat.sdk.keychain.account == ACCOUNT
    first_reads = len(planner.reads)
    if change == 'profile':
        chat.sdk.keychain.profile = 'different'
    elif change == 'account':
        chat.context.account = chat.sdk.keychain.account = 'other@example.test'
    chat.console._cmd_ask(['Second'])

    posts = [(account, req.kwargs['json']) for account, req in zip(chat.accounts, chat.request.call_args_list)
             if req.args[0] == 'POST']
    assert [account for account, _ in posts[:2]] == [ACCOUNT, None]
    if change == 'none':
        assert len(posts) == 3 and posts[2][0] is None
        assert posts[2][1]['conversationId'] == CHAT and 'Second' in posts[2][1]['message']
        assert 'Reply 3' in chat.output.getvalue() and chat.sdk.keychain.account == ACCOUNT
    else:
        assert all(account and 'conversationId' not in body for account, body in posts[2:])
        assert not planner.reads[first_reads:]
    assert all(account is None for account in planner.read_accounts)


def test_failure_explicit_ai_disabled_preserves_ordinary_new_chat_fallback(chat, planner):
    chat.context.conversation_id = None
    planner.lookup = response(403, DENIED)
    planner.post.side_effect = [response(403, AI_DISABLED), response(403, DENIED)]

    output = chat.run('Hello')

    assert len(writes(chat)) == 2
    assert [account for account, req in zip(chat.accounts, chat.request.call_args_list)
            if req.args[0] == 'POST'] == [ACCOUNT, None]
    assert all('model' not in req.kwargs['json'] for req in writes(chat))
    assert chat.sdk.keychain.account == ACCOUNT
    assert '/model' not in output and 'Access denied.' in output


@pytest.mark.parametrize('staff', [True, False], ids=['removed', 'revoked'])
def test_failure_unavailable_pending_choice_never_sends_unselected(chat, planner, staff):
    chat.context.conversation_id = None

    def lose_choice():
        planner.lookup = catalog(rows=[DEFAULT, OPUS]) if staff else response(403, DENIED)
        return '/query'

    output = chat.run('/model gpt', lose_choice, 'Hello')
    after = output.split('Switched to query mode')[-1]

    assert 'pending' in chat.prompts[1].lower()
    assert 'GPT-5.4' not in ''.join(chat.prompts[2:]) + after
    assert not writes(chat)
    if staff:
        assert RECOVERY in after
    else:
        assert 'Access denied.' in after and '/model' not in after
