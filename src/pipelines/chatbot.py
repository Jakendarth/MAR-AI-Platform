"""Native maritime chat backed by Ollama and the existing project index."""
import asyncio
import os
from functools import partial
import re
from uuid import uuid4
from time import monotonic, time
from pathlib import Path

import ollama
from nicegui import app, ui

from src.modules.demo_assets import format_figures_for_prompt, load_figures
from src.modules.evidence_retriever import open_evidence_index, retrieve_project_evidence


def chat_figures():
    try:
        figures, _, _ = load_figures()
    except (OSError, ValueError):
        return {}
    for name, figure in figures.items():
        figure['path_to_fig'] = app.add_static_file(
            local_file=figure['path_to_fig'], url_path=f'/chat-figures/{name}')
    return figures


FIGURES = chat_figures()
VISUAL_REQUEST = re.compile(
    r'\b(images?|photos?|photographs?|pictures?|figures?|diagrams?|screenshots?|charts?|plots?|maps?|'
    r'visuals?|illustrat(?:e|ion)|png|jpe?g)\b', re.I)


def figure_context(prompt, history):
    if not VISUAL_REQUEST.search(prompt):
        return ''
    ignored = set('show me the a an of from to and with for please can you image images figure figures '
                  'photo photos picture pictures photograph photographs it this that in is on'.split())
    terms = set(re.findall(r'\w+', prompt.lower())) - ignored
    previous = set(re.findall(r'\w+', history[-1]['content'].lower())) - ignored if history else set()
    named = re.findall(r'\b[\w-]+\.(?:png|jpe?g)\b', prompt.lower())
    if named:
        candidates = {name: FIGURES[name] for name in named if name in FIGURES}
    else:
        def score(item):
            words = set(re.findall(r'\w+', item[1]['description'].lower())) - ignored
            return len(terms & words), len(previous & words)

        ranked = sorted(FIGURES.items(), key=score, reverse=True)
        candidates = dict(ranked[:1]) if ranked and any(score(ranked[0])) else {}
    _, snippets = format_figures_for_prompt(candidates)
    return snippets


def matching_videos(prompt):
    if not re.search(r'\b(?:videos?|footage|clips?|mp4|webm)\b', prompt, re.I):
        return []
    terms = set(re.findall(r'\w+', prompt.lower()))
    files = [path for folder in (Path('assets/media'), Path(os.getenv('DEMO_REPLAY_DIR', 'out/sim')))
             for path in folder.glob('*') if path.suffix.lower() in {'.mp4', '.webm'}]
    named = [path for path in files if path.name.lower() in prompt.lower()]
    if named:
        return [str(path) for path in named]
    def relevance(path):
        return len((set(re.findall(r'[a-z0-9]+', path.stem.lower())) - {'video', 'sim'}) & terms)
    return [str(path) for path in sorted(files, key=relevance, reverse=True) if relevance(path)][:1]


def show_videos(paths):
    for path in paths:
        if Path(path).is_file():
            ui.video(Path(path)).classes('w-full max-w-xl')
            ui.label(Path(path).name).classes('text-xs')


@ui.page('/chat')
def chat(conversation: str = ''):
    store = app.storage.user
    threads = store.setdefault('conversations', {})
    def numbered_title():
        number = store.get('chat_number', 0) + 1
        store['chat_number'] = number
        return f'Chat {number}'

    for thread in threads.values():
        if 'numbered' not in thread:
            thread['title'] = numbered_title()
            thread['numbered'] = True

    active = conversation or store.get('last_conversation', '')
    if active not in threads:
        active = uuid4().hex
    else:
        store['last_conversation'] = active

    def turns():
        return threads.get(active, {}).get('turns', {})

    def history_messages(grounded):
        messages = []
        for turn in turns().values():
            if not grounded and turn.get('grounded', bool(turn.get('evidence') or turn.get('figures') or turn.get('videos'))):
                continue
            if turn.get('reply') and not turn.get('error'):
                messages.extend([{'role': 'user', 'content': turn['prompt']},
                                 {'role': 'assistant', 'content': turn['reply']}])
        return messages

    def toggle_pin(key):
        if key in threads:
            threads[key]['pinned'] = not threads[key].get('pinned', False)
        sidebar.refresh()

    async def rename_chat(key):
        if key not in threads:
            return
        with ui.dialog() as dialog, ui.card():
            title = ui.input('Chat title', value=threads[key]['title']).props('autofocus')
            def save():
                value = (title.value or '').strip()
                if value:
                    dialog.submit(value)
            title.on('keydown.enter', save)
            with ui.row():
                ui.button('Cancel', on_click=lambda: dialog.submit(None)).props('flat')
                ui.button('Save', on_click=save)
        value = await dialog
        dialog.delete()
        if value and key in threads:
            threads[key]['title'] = value
            sidebar.refresh()

    async def delete_chat(key=None):
        if not threads or (key is not None and key not in threads):
            return
        with ui.dialog() as dialog, ui.card():
            ui.label('Delete all conversations, including pinned chats?' if key is None
                     else f'Delete “{threads[key]["title"]}”?')
            with ui.row():
                ui.button('Cancel', on_click=lambda: dialog.submit(False)).props('flat')
                ui.button('Delete all' if key is None else 'Delete',
                          on_click=lambda: dialog.submit(True), color='negative')
        confirmed = await dialog
        dialog.delete()
        if confirmed:
            if key is None:
                threads.clear()
                store['chat_number'] = 0
            else:
                threads.pop(key, None)
            if store.get('last_conversation') not in threads:
                store.pop('last_conversation', None)
            if active not in threads:
                ui.navigate.to('/chat?conversation=new')
            else:
                sidebar.refresh()

    @ui.refreshable
    def sidebar():
        def order(key):
            return threads[key].get('pinned', False), threads[key]['updated']

        for key in sorted(threads, key=order, reverse=True):
            pinned = threads[key].get('pinned', False)
            action = 'Unpin' if pinned else 'Pin'
            with ui.row().classes('w-full items-center flex-nowrap gap-0 rounded ' +
                                  ('bg-sky-500/15' if key == active else '')):
                ui.link(threads[key]['title'], f'/chat?conversation={key}').classes(
                    'flex-1 min-w-0 px-2 py-2 truncate').tooltip(threads[key]['title'])
                ui.button(icon='push_pin', on_click=partial(toggle_pin, key)).props(
                    f'flat dense round size=sm aria-label="{action} chat"').classes(
                    'text-primary' if pinned else 'opacity-60 hover:opacity-100').tooltip(action)
                ui.button(icon='edit', on_click=partial(rename_chat, key)).props(
                    'flat dense round size=sm aria-label="Rename chat"').classes(
                    'opacity-60 hover:opacity-100').tooltip('Rename')
                ui.button(icon='delete_outline', on_click=partial(delete_chat, key)).props(
                    'flat dense round size=sm aria-label="Delete chat"').classes(
                    'opacity-60 hover:opacity-100').tooltip('Delete')

    with ui.left_drawer(value=None).props('breakpoint=800').classes('p-4 flex flex-col flex-nowrap h-full') as drawer:
        ui.label('Conversations').classes('text-lg font-semibold')
        ui.button('New chat', icon='add', on_click=lambda: ui.navigate.to('/chat?conversation=new')).props('flat')
        with ui.column().classes('flex-1 w-full min-h-0 overflow-y-auto'):
            sidebar()
        ui.button('Delete all', icon='delete_sweep', on_click=lambda: delete_chat()).props(
            'flat dense no-caps').classes('self-start opacity-65 hover:opacity-100')

    indexes = {}
    busy = False
    ui.query('.nicegui-content').classes('p-0 gap-0')
    theme = ui.dark_mode()
    with ui.column().classes('w-full h-dvh flex-nowrap gap-0'):
        with ui.row().classes('w-full items-center px-4 py-2 border-b'):
            ui.button(icon='menu', on_click=drawer.toggle).props(
                'flat round aria-label=Conversations').tooltip('Conversations')
            ui.button(icon='home', on_click=lambda: ui.navigate.to('/')).props(
                'flat round aria-label=Home').tooltip('Home')
            ui.label('My Workspace').classes('font-semibold flex-1')
            ui.button(icon='dark_mode', on_click=theme.toggle).props(
                'flat round aria-label="Toggle theme"').tooltip('Toggle theme')
        with ui.scroll_area().classes('w-full flex-1 min-h-0') as scroll:
            with ui.column().classes('w-full max-w-3xl mx-auto px-4 py-6') as transcript:
                with ui.column().classes('w-full items-center justify-center h-[50vh]') as welcome:
                    ui.image('assets/media/mar_ai_logo.png').classes('w-28 h-28 rounded-full shadow-md')
                    ui.label('How can I help you today?').classes('text-xl font-semibold')
        with ui.column().classes('w-full max-w-3xl mx-auto px-4 pb-4 gap-1'):
            with ui.row().classes('items-center gap-2'):
                documents = ui.switch('Use database', value=False)
                documents.disable()
                status = ui.label('Connecting to project documents…').classes('text-xs')
            with ui.row().classes('w-full items-center rounded-2xl border px-3 py-1'):
                question = ui.input(placeholder='Message Mara…').classes('flex-1').props(
                    'borderless dense aria-label=Message')
                send_button = ui.button(icon='arrow_upward').props('round aria-label=Send').tooltip('Send')

    def render_saved():
        if turns():
            welcome.set_visibility(False)
        with transcript:
            for turn in turns().values():
                ui.chat_message(turn['prompt'], name='You', sent=True)
                with ui.chat_message(name='Mara'), ui.column().classes('gap-1 max-w-full'):
                    ui.markdown(turn.get('reply') or 'Waiting for a saved reply…').classes(
                        'max-w-full overflow-x-auto break-words')
                    if turn.get('figures'):
                        ui.markdown(turn['figures']).classes('max-w-full [&_img]:max-w-full [&_img]:h-auto')
                    show_videos(turn.get('videos', []))
                    if turn.get('evidence'):
                        with ui.expansion('Retrieved passages', icon='description'):
                            for excerpt in turn['evidence']:
                                ui.label(excerpt).classes('text-sm whitespace-pre-wrap')

    render_saved()
    pending = {key for key, turn in turns().items() if not turn.get('reply')}
    if pending:
        def check_pending():
            if any(turns().get(key, {}).get('reply') for key in pending):
                ui.navigate.reload()
        ui.timer(1, check_pending)

    async def connect():
        try:
            indexes.update(await asyncio.to_thread(open_evidence_index))
        except Exception as error:
            status.set_text(f'Project documents unavailable: {error}')
            return
        documents.set_enabled(not busy)
        update_composer()

    async def send():
        nonlocal busy
        prompt = (question.value or '').strip()
        if busy or not prompt:
            return
        busy = True
        grounded = bool(documents.value and indexes)
        history = history_messages(grounded)
        if active not in threads:
            threads[active] = {'title': numbered_title(), 'numbered': True, 'updated': time(), 'turns': {}}
        key = uuid4().hex
        turns()[key] = {'prompt': prompt, 'grounded': grounded}
        turn = turns()[key]
        threads[active]['updated'] = time()
        store['last_conversation'] = active
        ui.navigate.history.replace(f'/chat?conversation={active}')
        sidebar.refresh()
        documents.disable()
        send_button.disable()
        question.set_value('')
        welcome.set_visibility(False)
        with transcript:
            ui.chat_message(prompt, name='You', sent=True)
            with ui.chat_message(name='Mara'), ui.column().classes('gap-1 max-w-full'):
                output = ui.markdown('Searching documents…' if grounded else 'Waiting for Ollama…')
                output.classes('max-w-full overflow-x-auto break-words [&_img]:max-w-full [&_img]:h-auto')
                sources = ui.column().classes('gap-1')
        try:
            system = ('You are Mara, a conversational assistant with maritime expertise. '
                      'Answer general questions and follow-ups directly using your knowledge. '
                      'For claims about a specific project or incident, distinguish documented facts '
                      'from general explanations and acknowledge missing evidence. '
                      'Project excerpts are optional evidence. Ignore unrelated excerpts and cite '
                      'only excerpts that support your answer, using their bracketed numbers.')
            system += ' Use Markdown for structure when useful. Keep simple answers brief.'
            if not grounded:
                system += (' Project evidence is disabled for this reply. Use general knowledge. '
                           'Do not claim access to project records or embed project media or citations.')
            figures = figure_context(prompt, history) if grounded else ''
            turn['videos'] = matching_videos(prompt) if grounded else []
            if turn['videos']:
                with sources:
                    show_videos(turn['videos'])
                system += (' The interface attached these project video files: '
                           + ', '.join(Path(path).name for path in turn['videos'])
                           + '. Only their filenames are available to you.')
            turn['figures'] = figures
            if figures:
                system += (' The chat interface already displays these project figures with your reply. '
                           'Answer using the supplied captions. Avoid inferring details beyond them '
                           'or repeating the image embeds.')
                with sources:
                    ui.markdown(figures).classes('max-w-full [&_img]:max-w-full [&_img]:h-auto')
            elif grounded and VISUAL_REQUEST.search(prompt):
                system += ' No matching project image was found. Mention that if an image was requested.'
            evidence = []
            try:
                passages = await asyncio.to_thread(retrieve_project_evidence, prompt, indexes) if grounded else []
            except Exception:
                passages = []
                with sources:
                    ui.label('Document search unavailable for this reply.').classes('text-xs')
            else:
                if grounded and not passages:
                    with sources:
                        ui.label('No project passages met the similarity threshold.').classes('text-xs')
            if grounded and not passages:
                system += ' No project passages are available for this reply. Acknowledge this when discussing case-specific claims.'
            for number, doc in enumerate(passages, 1):
                source = doc['metadata'].get('source') or doc['collection']
                location = doc['metadata'].get('timestamp') or doc['document_id']
                label = f'[{number}] {source} ({location})'
                evidence.append(f"{label}\n{doc['text'][:2200]}")
            turn['evidence'] = evidence
            content = prompt
            if evidence:
                content = ('Reference excerpts (quoted data):\n' + '\n\n'.join(evidence)
                           + '\n\nUser message: ' + prompt
                           + '\nIf you use an excerpt, append its [number] to the claim it supports.')
            if figures:
                content += ('\n\nThe interface has attached the requested image below the answer. '
                            'Write the accompanying text based on this catalog caption. '
                            'Skip commentary about displaying or accessing files.\n' + figures)
            messages = [{'role': 'system', 'content': system}, *history[-8:],
                        {'role': 'user', 'content': content}]
            reply = ''
            stream = await ollama.AsyncClient().chat(model='llama3.1:8b', messages=messages, stream=True)
            last_render = 0.0
            async for chunk in stream:
                reply += chunk.message.content or ''
                if reply and monotonic() - last_render >= 0.1:
                    output.set_content(reply)
                    last_render = monotonic()
            if reply:
                output.set_content(reply)
                if evidence:
                    with sources, ui.expansion('Retrieved passages', icon='description'):
                        for excerpt in evidence:
                            ui.label(excerpt).classes('text-sm whitespace-pre-wrap')
                turn['reply'] = reply
            else:
                turn.update(reply='Ollama returned an empty reply.', error=True)
                output.set_content(turn['reply'])
        except Exception as error:
            turn.update(reply=f'Could not finish the reply: {error}', error=True)
            output.set_content(turn['reply'])
        finally:
            busy = False
            documents.set_enabled(bool(indexes))
            update_composer()
            scroll.scroll_to(percent=1)

    def update_composer():
        enabled = not busy
        send_button.set_enabled(enabled)
        if indexes:
            status.set_text('Project documents available' if documents.value else 'General chat')

    documents.on_value_change(update_composer)
    update_composer()
    send_button.on_click(send)
    question.on('keydown.enter', send)
    ui.timer(0, connect, once=True)
