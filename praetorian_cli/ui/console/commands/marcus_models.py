from collections.abc import Callable

from prompt_toolkit import Application, PromptSession
from prompt_toolkit.application import get_app, get_app_session
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.data_structures import Point
from prompt_toolkit.filters import Condition, has_completions
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.processors import AfterInput


_REFRESH_INTERVAL = 0.25


def _row(row, width):
    return FormattedText([
        ('', f'{row["shortName"]:<{width}}  {row["name"]}'),
        ('dim', f' · {row["description"]}'),
    ])


class ModelCompleter(Completer):
    def __init__(self, models: list[dict], is_current: Callable[[], bool]):
        self.models = models
        self.is_current = is_current
        self.width = max(len(row['shortName']) for row in models)

    def get_completions(self, document, complete_event):
        if not self.is_current():
            return
        text = document.text_before_cursor.lstrip()
        if text.startswith('/') and '/model'.startswith(text.lower()):
            yield Completion('/model', start_position=-len(text))
        elif text.lower().startswith('/model '):
            prefix = text[len('/model '):].lstrip()
            for row in self.models:
                if not self.is_current():
                    return
                if row['shortName'].startswith(prefix):
                    yield Completion(
                        row['shortName'], start_position=-len(prefix),
                        display=_row(row, self.width),
                    )


def _model_command(text):
    return text.lower().split(maxsplit=1)[:1] == ['/model']


class MarcusHistory(InMemoryHistory):
    def append_string(self, string):
        if not _model_command(string):
            super().append_string(string)


def _hint():
    buffer = get_app().current_buffer
    if buffer.text.lstrip().lower() == '/model ' and buffer.document.is_cursor_at_the_end:
        return '[model]'
    return ''


def prompt_options(session: PromptSession, choices, is_current: Callable[[], bool]) -> dict:
    bindings = KeyBindings()

    @bindings.add('enter', filter=Condition(lambda: _model_command(get_app().current_buffer.text)))
    def submit(event):
        text = event.current_buffer.text
        event.current_buffer.reset()
        event.app.exit(result=text)

    @bindings.add('escape', filter=has_completions)
    def dismiss(event):
        event.current_buffer.cancel_completion()

    def close_stale_prompt(app):
        if not is_current():
            app.current_buffer.reset()
            if not app.is_done:
                app.exit(result='')

    options = {'key_bindings': bindings}
    if choices:
        session.app.before_render += close_stale_prompt
        options.update(
            completer=ModelCompleter(choices.models, is_current),
            input_processors=[AfterInput(lambda: _hint() if is_current() else '', style='dim')],
            refresh_interval=_REFRESH_INTERVAL,
        )
    return options


def select_model(models: list[dict], current: str, is_current: Callable[[], bool]) -> dict | None:
    selected = next((i for i, row in enumerate(models) if row['id'] == current), 0)
    width = max(len(row['shortName']) for row in models)
    bindings = KeyBindings()
    cursor, check = '❯', '✓'
    try:
        (cursor + check).encode(get_app_session().output.encoding())
    except UnicodeEncodeError:
        cursor, check = '>', '[current]'

    @bindings.add('up')
    @bindings.add('down')
    def move(event):
        nonlocal selected
        delta = -1 if event.key_sequence[0].key == 'up' else 1
        selected = max(0, min(selected + delta, len(models) - 1))

    @bindings.add('enter')
    def choose(event):
        event.app.exit(result=models[selected] if is_current() else None)

    @bindings.add('escape')
    @bindings.add('c-c')
    @bindings.add('c-d')
    def cancel(event):
        event.app.exit()

    def close_stale_picker(app):
        if not app.is_done and not is_current():
            app.exit()

    def rows():
        fragments = FormattedText()
        for index, row in enumerate(models):
            if index:
                fragments.append(('', '\n'))
            fragments.append(('bold', cursor if index == selected else ' '))
            fragments.append(('dim', f' {index + 1}. '))
            mark = check if row['id'] == current else ' ' * len(check)
            fragments.append(('fg:ansigreen', mark + ' '))
            fragments.extend(_row(row, width))
        return fragments

    body = FormattedTextControl(
        rows, focusable=True, show_cursor=False,
        get_cursor_position=lambda: Point(x=0, y=selected),
    )
    footer = '↑/↓ to navigate · Enter to save · Esc to cancel'
    picker = HSplit([
        Window(FormattedTextControl('Select model', style='bold'), height=1),
        Window(body, wrap_lines=True, dont_extend_height=True),
        Window(FormattedTextControl(footer, style='dim'), wrap_lines=True, dont_extend_height=True),
    ])
    layout = Layout(ConditionalContainer(picker, filter=Condition(is_current)), focused_element=body)
    return Application(
        layout=layout, key_bindings=bindings, erase_when_done=True,
        refresh_interval=_REFRESH_INTERVAL, before_render=close_stale_picker,
    ).run()
