"""Marcus AI commands: ask/marcus/read/ingest/do. Mixed into GuardConsole."""

import json
import os
import time
from contextlib import ExitStack, contextmanager
from typing import NamedTuple, Optional

import requests
from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import FormattedText
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Confirm, Prompt

from praetorian_cli.sdk.exceptions import AuthenticationError, ConfigurationError
from praetorian_cli.ui.aegis.theme import PRIMARY_RED, COMPLEMENTARY_GOLD
from praetorian_cli.ui.console.commands.marcus_models import MarcusHistory, prompt_options, select_model
from praetorian_cli.ui.conversation.approvals import (
    APPROVAL_POLL_INTERVAL_SECONDS,
    prompt_endpoint_approval,
    prompt_ephemeral_credentials,
)
from praetorian_cli.ui.conversation.endpoint_status import (
    ENDPOINT_STATUS_POLL_INTERVAL_SECONDS,
    endpoint_status_fingerprint,
    format_endpoint_execution_status,
)


_REQUEST_FAILED = 'This request could not be completed.'
_AUTH_FAILED = 'Authentication failed. Check your credentials and sign in again.'
_NETWORK_FAILED = 'Could not connect to Guard. Check your network connection.'
_NO_MODEL_UI = object()
_RECOVERY = 'Use /model to choose another.'
_UNAVAILABLE = f'This choice is unavailable. {_RECOVERY}'
_PROVIDER_ERRORS = (
    f'Claude Opus 4.6 is unavailable because its provider is turned off. {_RECOVERY}',
    f'GPT-5.4 is unavailable because its provider is turned off. {_RECOVERY}',
)
_AI_DISABLED = {'error': 'AI inference features are disabled for this account'}


class _MarcusContext(NamedTuple):
    identity: tuple
    conversation_id: str | None
    operator: str | None


def _response_body(response):
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


class MarcusCommands:
    """Marcus AI console commands. Mixed into GuardConsole."""

    def _cmd_ask(self, args):
        if not args:
            self.console.print('[dim]Usage: ask "<question>"[/dim]')
            return

        message = ' '.join(args)
        if message.startswith('--new'):
            self.context.clear_conversation()
            message = ' '.join(args[1:])

        message = self.context.apply_scope_to_message(message)
        response_text = self._send_to_marcus(message)

        if response_text:
            panel_title = f'Marcus @ {self.context.account}' if self.context.account else 'Marcus'
            self.console.print(Panel(
                Markdown(response_text),
                title=panel_title,
                border_style=self.colors['primary'],
            ))

    def _prepare_marcus_account(self):
        try:
            if self.context.operator_chat and self.context.operator_chat != self._marcus_context():
                self.context.clear_conversation()
                self.console.print('The account changed. Start a new conversation.', style='error')
                return False
            if not self.context.account:
                self.context.account = self.sdk.keychain.load().account
        except (AuthenticationError, ConfigurationError):
            self.console.print(_AUTH_FAILED, style='error')
            return False
        if self.context.account != self.sdk.keychain.account:
            self.console.print('The account changed. Select the account again.', style='error')
            return False
        return True

    def _marcus_context(self):
        keychain = self.sdk.keychain
        identity = (
            id(self.sdk), id(self.sdk.session), id(keychain), keychain.profile, keychain.account,
            self.context.account, self.context.scope,
        )
        operator = self.sdk.accounts.login_principal() if self.context.operator_chat else None
        return _MarcusContext(identity, self.context.conversation_id, operator)

    def _marcus_models(self, context):
        if self.context.operator_chat or context != self._marcus_context():
            return None
        if self.context.account and self.context.account != self.sdk.keychain.account:
            return None
        try:
            choices = self.sdk.conversations._chat_models(self.context.conversation_id)
        except Exception:
            return None
        return choices if context == self._marcus_context() else None

    def _model_failure(self, context, current, *, error=None):
        choices = self._marcus_models(context) if current is not _NO_MODEL_UI else None
        message = _REQUEST_FAILED
        if choices:
            message = _UNAVAILABLE
            if error in _PROVIDER_ERRORS:
                message = error
            elif error is None and current and choices.current == current['id']:
                message = f'{choices.find(choices.current)["name"]} could not answer. {_RECOVERY}'
        if context == self._marcus_context():
            self.console.print(message, style='error', markup=False)

    def _confirm_model(self, context, model):
        choices = self._marcus_models(context)
        if not choices:
            return
        if model and choices.current == model:
            name = choices.find(model)['name']
            self.console.print(f'Switched to {name}.', markup=False)
        else:
            self.console.print(f'[error]Could not confirm the change. {_RECOVERY}[/error]')

    def _save_model(self, context, model):
        with self.console.status('Saving…', spinner_style=self.colors['primary']):
            try:
                saved = self.sdk.conversations._save_chat_model(self.context.conversation_id, model)
            except Exception:
                saved = None
        acknowledged = saved and saved.current == model
        self._confirm_model(context, model if acknowledged else None)

    def _pick_model(self, context, pending, args):
        choices = self._marcus_models(context)
        if not choices:
            self.console.print('[dim]Unknown command.[/dim]')
            return pending
        if args:
            row = next((row for row in choices.models if args == [row['shortName']]), None)
            if not row:
                self.console.print('[warning]Use one listed short name.[/warning]')
                return pending
        else:
            row = select_model(
                choices.models, pending or choices.current, lambda: context == self._marcus_context(),
            )
            if not row or context != self._marcus_context():
                return pending
            choices = self._marcus_models(context)
            row = choices.find(row['id']) if choices else None
            if not row:
                self.console.print(_UNAVAILABLE if choices else 'Access denied.', style='error')
                return pending
        if self.context.conversation_id:
            self._save_model(context, row['id'])
            return None
        self.console.print(f'{row["name"]} (pending)', markup=False)
        return row['id']

    def _prompt_marcus(self, context, history, choices, current, pending):
        def is_current():
            return context == self._marcus_context()

        def prompt():
            fragments = FormattedText([(f'fg:{COMPLEMENTARY_GOLD}', 'marcus')])
            if current and is_current():
                suffix = ' (pending)' if pending else ''
                fragments.append(('dim', f' {current["name"]}{suffix}'))
            fragments.append((f'fg:{PRIMARY_RED}', ' > '))
            return fragments

        session = PromptSession(history=history)
        return session.prompt(prompt, **prompt_options(session, choices, is_current)).strip()

    def _cmd_marcus(self, args):
        if args and args[0].lower() == 'read':
            self._marcus_read(args[1:])
            return
        if args and args[0].lower() == 'ingest':
            self._marcus_ingest(args[1:])
            return
        if args and args[0].lower() == 'do':
            self._marcus_do(args[1:])
            return
        if args and args[0].lower() == 'research':
            self._cmd_critfinder(args[1:])
            return

        if args and args[0] == '--new':
            self.context.clear_conversation()
        if args and args[0] == '--query':
            self.context.mode = 'query'

        if not self._prepare_marcus_account():
            return
        self.console.print('[primary]Entering conversation mode[/primary] [dim](type "/back" to return)[/dim]')
        previous = None
        show_help = False
        while True:
            context = self._marcus_context()
            choices = self._marcus_models(context)
            commands = '/back, /new, /query, /agent, /stop'
            if choices:
                commands += ', /model'
            if previous is None:
                self.console.print(f'[dim]Commands: {commands}, or send guidance while Marcus works[/dim]')
                self.console.print(f'[dim]Context: {self.context.summary()}[/dim]')
                if not self.sdk.keychain.account:
                    self.console.print('[warning]No account set -- Marcus will query your personal account. Use "set account <email>" first.[/warning]')
                self.console.print()
            elif show_help:
                self.console.print(f'[dim]Unknown command. Use {commands}[/dim]')
                show_help = False
            if previous != context:
                if previous is None or previous.identity != context.identity or previous.conversation_id:
                    history = MarcusHistory()
                pending = None
            previous = context
            current = choices.find(pending or choices.current) if choices else None
            try:
                user_input = self._prompt_marcus(context, history, choices, current, pending)
            except (KeyboardInterrupt, EOFError):
                break

            if not user_input:
                continue

            command, *arguments = user_input.split()
            if command.lower() in ('/back', '/exit', '/quit'):
                break
            if context != self._marcus_context():
                continue

            if user_input.startswith('/'):
                slash_cmd = command[1:].lower()
                if slash_cmd == 'model' and choices:
                    pending = self._pick_model(context, pending, arguments)
                elif slash_cmd == 'new':
                    pending = None
                    history = MarcusHistory()
                    self.context.clear_conversation()
                    self.console.print('[success]New conversation started[/success]')
                elif slash_cmd in ('query', 'agent'):
                    self.context.mode = slash_cmd
                    self.console.print(f'[success]Switched to {slash_cmd} mode[/success]')
                elif slash_cmd == 'stop':
                    self._stop_marcus()
                else:
                    show_help = True
                continue

            message = self.context.apply_scope_to_message(user_input)
            if pending and not current:
                self.console.print(_UNAVAILABLE if choices else 'Access denied.', style='error')
                continue
            response_text = self._send_to_marcus(
                message, model=pending, current=current if choices else _NO_MODEL_UI,
            )
            if response_text:
                self.console.print(Markdown(response_text))
                self.console.print()

        self.console.print('[dim]Returned to console.[/dim]')

    @contextmanager
    def _operator_scope(self):
        keychain = self.sdk.keychain
        saved_account = keychain.account
        try:
            keychain.account = None
            yield
        finally:
            if keychain.account is None:
                keychain.account = saved_account
            if self.context.operator_chat and self.context.operator_chat != self._marcus_context():
                self.context.clear_conversation()

    @contextmanager
    def _conversation_scope(self):
        with ExitStack() as scopes:
            if self.context.operator_chat:
                scopes.enter_context(self._operator_scope())
            yield scopes

    def _post_marcus(self, payload):
        url = self.sdk.url('/planner')
        with self.console.status('Sending...', spinner='dots', spinner_style=self.colors['primary']):
            return self.sdk.chariot_request('POST', url, json=payload)

    def _send_to_marcus(
        self, message: str, *, model: str | None = None, current=_NO_MODEL_UI,
    ) -> Optional[str]:
        try:
            if not self._prepare_marcus_account():
                return None
            with self._conversation_scope() as scopes:
                return self._send_marcus_turn(message, model, current, scopes)
        except (AuthenticationError, ConfigurationError):
            self.console.print(_AUTH_FAILED, style='error')
        except requests.RequestException:
            self.console.print(_NETWORK_FAILED, style='error')
        except Exception:
            self.console.print(_REQUEST_FAILED, style='error')
        return None

    def _send_marcus_turn(self, message, model, current, scopes):
        context = self._marcus_context()
        payload = {'message': message, 'mode': self.context.mode}
        last_key = ''
        if self.context.conversation_id:
            payload['conversationId'] = self.context.conversation_id
            existing, _ = self.sdk.search.by_key_prefix(
                f'#message#{self.context.conversation_id}#', user=True
            )
            last_key = max((m.get('key', '') for m in existing), default='')
        elif model:
            payload['model'] = model

        if context != self._marcus_context():
            return None
        response = self._post_marcus(payload)
        if context != self._marcus_context():
            return None
        result = _response_body(response)
        owner = None
        if (
            response.status_code == 403 and result == _AI_DISABLED
            and not model and not context.conversation_id
            and self.context.account and self.sdk.is_praetorian_user()
        ):
            login = self.sdk.accounts.login_principal()
            if not login or context != self._marcus_context():
                return None
            self.console.print(f'[dim]AI not enabled on this account -- routing through {login}[/dim]')
            if self.context.account not in message:
                message = f'[Context: querying data for account {self.context.account}] {message}'
            owner = context._replace(operator=login)
            scopes.enter_context(self._operator_scope())
            context = self._marcus_context()
            response = self._post_marcus({**payload, 'message': message})
            if context != self._marcus_context() or login != self.sdk.accounts.login_principal():
                return None
            result = _response_body(response)
            current = _NO_MODEL_UI
        if response.status_code == 409 and result.get('code') == 'selection_unavailable':
            self._model_failure(context, current, error=result.get('error', ''))
            return None
        if response.status_code != 200:
            messages = {401: _AUTH_FAILED, 403: 'Access denied.'}
            self.console.print(messages.get(response.status_code, _REQUEST_FAILED), style='error')
            return None

        if not self.context.conversation_id:
            conversation = result.get('conversation')
            conversation_id = conversation.get('uuid') if isinstance(conversation, dict) else None
            if not isinstance(conversation_id, str) or not conversation_id.strip():
                self.console.print('[error]Could not start the conversation.[/error]')
                return None
            self.context.conversation_id = conversation_id
            if owner:
                self.context.operator_chat = owner._replace(conversation_id=conversation_id)
            context = self._marcus_context()
            if model:
                self._confirm_model(context, model)

        return self._poll_marcus(context, last_key, current)

    def _poll_marcus(self, context, last_key, current):
        deadline = time.monotonic() + 180
        pending_tool = None
        tool_log = []
        seen_tool_keys = set()
        handled_interactions = set()
        next_interaction_poll = time.monotonic()
        next_endpoint_status_poll = time.monotonic()
        last_endpoint_status = None

        acct_label = f' [dim]({self.context.account})[/dim]' if self.context.account else ''
        self.console.print(f'[dim]Thinking...[/dim]{acct_label}', end='')

        while time.monotonic() < deadline:
            if context != self._marcus_context():
                return None
            try:
                messages, _ = self.sdk.search.by_key_prefix(
                    f'#message#{self.context.conversation_id}#', user=True
                )
                if context != self._marcus_context():
                    return None
                new_msgs = sorted(
                    [m for m in messages if m.get('key', '') > last_key],
                    key=lambda x: x.get('key', '')
                )

                for msg in new_msgs:
                    role = msg.get('role', '')
                    content = msg.get('content', '')
                    last_key = msg.get('key', '')

                    if role == 'chariot':
                        if pending_tool:
                            self.console.print()
                        missed = [t for t in tool_log if t['key'] not in seen_tool_keys]
                        if missed:
                            self.console.print()
                            for entry in missed:
                                if entry['role'] == 'tool call':
                                    self.console.print(f'  [dim]->[/dim] [accent]{entry["name"]}[/accent]', end='')
                                elif entry['role'] == 'tool response':
                                    summary = entry.get('summary', '')
                                    if summary:
                                        self.console.print(f' [dim]-- {summary}[/dim]', end='')
                                    self.console.print(f' [success]done[/success]')
                        self._last_tool_log = tool_log
                        if msg.get('status') == 'failed' and content == _REQUEST_FAILED:
                            self.console.print()
                            self._model_failure(context, current)
                            return None
                        return content
                    elif role == 'tool call':
                        tool_name = self._parse_tool_name(content, msg)
                        tool_log.append({'role': role, 'name': tool_name, 'content': content, 'msg': msg, 'key': msg.get('key', '')})
                        if pending_tool:
                            self.console.print(f' [success]done[/success]')
                        self.console.print(f'  [dim]->[/dim] [accent]{tool_name}[/accent]', end='')
                        seen_tool_keys.add(msg.get('key', ''))
                        if self.context.verbose:
                            self.console.print()
                            self._print_verbose_tool_call(content, msg)
                        pending_tool = tool_name
                    elif role == 'tool response':
                        result_summary = self._parse_tool_result(content)
                        inferred = self._infer_tool_from_response(content)
                        tool_log.append({'role': role, 'name': inferred, 'content': content, 'summary': result_summary, 'key': msg.get('key', '')})
                        if inferred and pending_tool == 'tool':
                            self.console.print(f'\r  [dim]->[/dim] [accent]{inferred}[/accent]', end='')
                        if result_summary:
                            self.console.print(f' [dim]-- {result_summary}[/dim]', end='')
                        self.console.print(f' [success]done[/success]')
                        seen_tool_keys.add(msg.get('key', ''))
                        if self.context.verbose:
                            self._print_verbose_tool_response(content)
                        pending_tool = None
            except (AuthenticationError, ConfigurationError, requests.RequestException):
                raise
            except Exception:
                pass

            now = time.monotonic()
            if now >= next_interaction_poll:
                interaction_started = time.monotonic()
                self._handle_pending_interactions(handled_interactions)
                interaction_finished = time.monotonic()
                deadline += interaction_finished - interaction_started
                next_interaction_poll = (
                    interaction_finished + APPROVAL_POLL_INTERVAL_SECONDS
                )

            now = time.monotonic()
            if now >= next_endpoint_status_poll:
                last_endpoint_status = self._show_endpoint_status(
                    last_endpoint_status
                )
                next_endpoint_status_poll = (
                    time.monotonic() + ENDPOINT_STATUS_POLL_INTERVAL_SECONDS
                )
            time.sleep(1)

        self._last_tool_log = tool_log
        self.console.print('\n[warning]Timed out waiting for response[/warning]')
        return None

    def _handle_pending_interactions(self, handled):
        try:
            interactions = self.sdk.conversations.list_interactions(
                self.context.conversation_id,
                status='pending',
                include_descendants=True,
            )
        except Exception:
            return

        for interaction in interactions:
            kind = interaction.get('kind')
            if kind not in ('approval', 'credential'):
                continue
            request_id = interaction.get('requestId')
            if not request_id or request_id in handled:
                continue
            self.console.print()
            try:
                if kind == 'approval':
                    prompt_endpoint_approval(
                        self.sdk,
                        interaction,
                        echo=lambda message: self.console.print(
                            message, markup=False
                        ),
                        confirm=lambda message, default: Confirm.ask(
                            message, default=default, console=self.console
                        ),
                        interactive=True,
                    )
                else:
                    prompt_ephemeral_credentials(
                        self.sdk,
                        interaction,
                        echo=lambda message: self.console.print(
                            message, markup=False
                        ),
                        prompt=lambda field: Prompt.ask(
                            field,
                            password=True,
                            console=self.console,
                        ),
                        interactive=True,
                    )
                handled.add(request_id)
            except Exception as exc:
                self.console.print(
                    f'Operator interaction failed: {exc}',
                    markup=False,
                )

    def _stop_marcus(self):
        if not self.context.conversation_id:
            self.console.print('[warning]No active Marcus conversation[/warning]')
            return
        try:
            if not self._prepare_marcus_account():
                return
            with self._conversation_scope():
                self.sdk.conversations.stop(self.context.conversation_id)
        except Exception:
            self.console.print('[error]Unable to stop Marcus.[/error]')
            return
        self.console.print('[success]Stop requested for Marcus and child work[/success]')

    def _show_endpoint_status(self, previous):
        try:
            status = self.sdk.endpoint_executions.conversation_status(
                self.context.conversation_id
            )
        except Exception:
            return previous
        fingerprint = endpoint_status_fingerprint(status)
        has_endpoint_status = isinstance(status, dict) and (
            status.get('sessions') or status.get('tasks')
        )
        if fingerprint != previous and has_endpoint_status:
            self.console.print()
            self.console.print(
                format_endpoint_execution_status(status),
                markup=False,
            )
        return fingerprint

    def _parse_tool_name(self, content: str, msg: dict = None) -> str:
        """Extract a human-readable tool name from a tool call message."""
        # Try explicit name fields first
        if msg:
            msg_name = msg.get('name', '')
            if msg_name and msg_name not in ('user', 'chariot', 'tool call', 'tool response'):
                return msg_name
            tool_content = msg.get('toolUseContent', '')
        else:
            tool_content = ''

        # Try parsing JSON content for structured tool calls
        for raw in (tool_content, content):
            if not raw:
                continue
            try:
                data = json.loads(raw) if isinstance(raw, str) else raw
                if isinstance(data, dict):
                    name = data.get('name', data.get('tool', data.get('type', '')))
                    if name:
                        inp = data.get('input', data.get('arguments', {}))
                        if isinstance(inp, dict):
                            if 'capability' in inp:
                                return f'{name}({inp["capability"]})'
                            if 'agent' in inp:
                                return f'{name}({inp["agent"]})'
                        return str(name)
            except (json.JSONDecodeError, TypeError, AttributeError):
                continue
        return 'tool'

    def _infer_tool_from_response(self, content: str) -> str:
        """Infer what tool was called based on the response content."""
        try:
            data = json.loads(content) if isinstance(content, str) else content
            if isinstance(data, dict):
                if 'instructions' in data:
                    return 'schema_lookup'
                for key in ('assets', 'risks', 'seeds', 'jobs', 'preseeds'):
                    if key in data:
                        return f'search_{key}'
                if 'status' in data:
                    return 'status_check'
            elif isinstance(data, list) and data:
                first = data[0]
                if isinstance(first, dict):
                    if 'dns' in first or 'source' in first:
                        return 'search_assets'
                    if 'status' in first and 'finding' in str(first):
                        return 'search_risks'
        except (json.JSONDecodeError, TypeError, AttributeError):
            pass
        return ''

    def _parse_tool_result(self, content: str) -> str:
        """Extract a brief summary from a tool response message."""
        try:
            data = json.loads(content) if isinstance(content, str) else content
            if isinstance(data, dict):
                # Count results if it looks like a query response
                for key in ('assets', 'risks', 'data', 'results', 'seeds', 'jobs'):
                    if key in data and isinstance(data[key], list):
                        return f'{len(data[key])} {key}'
                if 'status' in data:
                    return f'status: {data["status"]}'
                if 'error' in data:
                    return f'error: {str(data["error"])[:50]}'
            elif isinstance(data, list):
                return f'{len(data)} results'
        except (json.JSONDecodeError, TypeError, AttributeError):
            pass
        return ''

    def _print_verbose_tool_call(self, content: str, msg: dict):
        """Print expanded tool call details in verbose mode."""
        # Show all message fields except common ones
        extra_keys = {k: v for k, v in msg.items() if k not in ('key', 'role', 'content', 'source') and v}
        if extra_keys:
            self.console.print(f'    [dim]msg fields: {json.dumps(extra_keys, default=str)[:200]}[/dim]')
        # Show the tool call content (input/arguments)
        try:
            data = json.loads(content) if isinstance(content, str) else content
            formatted = json.dumps(data, indent=2, default=str)
            # Truncate to avoid flooding the terminal
            if len(formatted) > 500:
                formatted = formatted[:500] + '\n    ...'
            for line in formatted.split('\n'):
                self.console.print(f'    [dim]{line}[/dim]')
        except (json.JSONDecodeError, TypeError):
            if content:
                self.console.print(f'    [dim]{content[:300]}[/dim]')

    def _print_verbose_tool_response(self, content: str):
        """Print expanded tool response details in verbose mode."""
        try:
            data = json.loads(content) if isinstance(content, str) else content
            formatted = json.dumps(data, indent=2, default=str)
            if len(formatted) > 800:
                formatted = formatted[:800] + '\n    ...'
            for line in formatted.split('\n'):
                self.console.print(f'    [dim]{line}[/dim]')
        except (json.JSONDecodeError, TypeError):
            if content:
                self.console.print(f'    [dim]{content[:400]}[/dim]')

    def _marcus_read(self, args):
        """Have Marcus read and analyze a file."""
        if not args:
            self.console.print('[dim]Usage: marcus read <guard_path> [--local][/dim]')
            self.console.print('[dim]  guard_path: file in Guard storage (e.g., vault/sow.pdf, proofs/screenshot.png)[/dim]')
            self.console.print('[dim]  --local: path is a local file (uploads to Guard first)[/dim]')
            return

        path = args[0]
        is_local = '--local' in args
        instructions = ''
        if '-i' in args:
            idx = args.index('-i')
            if idx + 1 < len(args):
                instructions = ' '.join(args[idx + 1:])

        if is_local:
            if not os.path.exists(path):
                self.console.print(f'[error]Local file not found: {path}[/error]')
                return
            filename = os.path.basename(path)
            guard_path = f'home/{filename}'
            with self.console.status(f'Uploading {path}...', spinner='dots', spinner_style=self.colors['primary']):
                self.sdk.files.add(path, guard_path)
            self.console.print(f'[success]Uploaded to {guard_path}[/success]')
            path = guard_path

        base = f'Read the file at "{path}" using the file_read tool.'
        if instructions:
            message = f'{base} {instructions}'
        else:
            message = (
                f'{base} Analyze its contents and tell me what you found. '
                f'If it contains scope info (domains, IPs, CIDRs), offer to add them as seeds. '
                f'If it contains vulnerability findings, offer to create risks. '
                f'If it contains credentials or secrets, flag them.'
            )

        message = self.context.apply_scope_to_message(message)
        response = self._send_to_marcus(message)
        if response:
            panel_title = f'Marcus @ {self.context.account}' if self.context.account else 'Marcus'
            self.console.print(Panel(Markdown(response), title=panel_title, border_style=self.colors['primary']))

    def _marcus_ingest(self, args):
        """Have Marcus read a file and automatically ingest data into Guard."""
        if not args:
            self.console.print('[dim]Usage: marcus ingest <guard_path> [--scope] [--findings][/dim]')
            return

        path = args[0]
        scope = '--scope' in args
        findings = '--findings' in args

        actions = []
        if scope:
            actions.append('Add any discovered domains, IPs, and CIDRs as seeds using seed_add.')
        if findings:
            actions.append('Create risks for any vulnerability findings you identify.')
        if not actions:
            actions.append('Add scope items as seeds and create risks for any findings.')

        message = (
            f'Read the file at "{path}" using the file_read tool. '
            f'Analyze its contents thoroughly. {" ".join(actions)} '
            f'Take action automatically -- do not ask for confirmation. '
            f'Report what you created when done.'
        )

        message = self.context.apply_scope_to_message(message)
        self.console.print(f'[info]Marcus is reading and ingesting {path}...[/info]')
        response = self._send_to_marcus(message)
        if response:
            panel_title = f'Marcus @ {self.context.account} -- Ingestion Complete' if self.context.account else 'Marcus -- Ingestion Complete'
            self.console.print(Panel(Markdown(response), title=panel_title, border_style=self.colors['primary']))

    def _marcus_do(self, args):
        """Give Marcus a direct instruction to execute."""
        if not args:
            self.console.print('[dim]Usage: marcus do "<instruction>"[/dim]')
            self.console.print('[dim]  Examples:[/dim]')
            self.console.print('[dim]    marcus do "add example.com as a seed and start discovery"[/dim]')
            self.console.print('[dim]    marcus do "run nuclei on all assets with port 443"[/dim]')
            self.console.print('[dim]    marcus do "generate an executive summary"[/dim]')
            return

        instruction = ' '.join(args)
        message = self.context.apply_scope_to_message(instruction)
        response = self._send_to_marcus(message)
        if response:
            panel_title = f'Marcus @ {self.context.account}' if self.context.account else 'Marcus'
            self.console.print(Panel(Markdown(response), title=panel_title, border_style=self.colors['primary']))

    def _cmd_critfinder(self, args):
        """Run CritFinder adversarial vulnerability research pipeline."""
        from praetorian_cli.handlers.critfinder import _build_research_message, _stream_research, _colorize_progress
        import shlex

        # Parse args
        tokens = shlex.split(' '.join(args)) if args else []
        target = None
        depth = 1
        novel = False
        research_mode = 'offensive'

        i = 0
        while i < len(tokens):
            if tokens[i] == '--depth' and i + 1 < len(tokens):
                try:
                    depth = int(tokens[i + 1])
                except ValueError:
                    self.console.print('[error]--depth must be an integer[/error]')
                    return
                i += 2
            elif tokens[i] == '--novel':
                novel = True
                i += 1
            elif tokens[i] == '--mode' and i + 1 < len(tokens):
                research_mode = tokens[i + 1]
                if research_mode not in ('offensive', 'knowledge'):
                    self.console.print('[error]--mode must be "offensive" or "knowledge"[/error]')
                    return
                i += 2
            elif tokens[i] == '--help':
                self.console.print('[dim]Usage: critfinder [target] [--depth N] [--novel] [--mode offensive|knowledge][/dim]')
                self.console.print('[dim]  Run CritFinder adversarial vulnerability research pipeline.[/dim]')
                self.console.print('[dim]  Aliases: critfinder, research, hunt[/dim]')
                self.console.print()
                self.console.print('[dim]  Examples:[/dim]')
                self.console.print('[dim]    critfinder                          # full engagement scan[/dim]')
                self.console.print('[dim]    critfinder k8s.client.com           # scoped to target[/dim]')
                self.console.print('[dim]    critfinder --depth 3                # iterative deep hunt[/dim]')
                self.console.print('[dim]    critfinder --novel                  # 0day hunting mode[/dim]')
                self.console.print('[dim]    critfinder --mode knowledge CVE-2024-1234[/dim]')
                return
            elif not tokens[i].startswith('-'):
                target = tokens[i]
                i += 1
            else:
                self.console.print(f'[error]Unknown option: {tokens[i]}[/error]')
                return

        message = _build_research_message(target, depth, novel, research_mode)

        # Apply engagement scope context
        message = self.context.apply_scope_to_message(message)

        self.console.print('[bold]CritFinder[/bold] — Adversarial Vulnerability Research Pipeline')
        self.console.print('─' * 60)
        if target:
            self.console.print(f'Target: {target}')
        else:
            self.console.print('Target: full engagement (auto-select)')
        self.console.print(f'Mode: {"novel" if novel else research_mode}')
        self.console.print(f'Depth: {depth} cycle{"s" if depth > 1 else ""}')
        self.console.print('─' * 60)
        self.console.print()

        _stream_research(self.sdk, message)

    def _cmd_research(self, args):
        """Alias for critfinder."""
        self._cmd_critfinder(args)

    def _cmd_hunt(self, args):
        """Alias for critfinder."""
        self._cmd_critfinder(args)
