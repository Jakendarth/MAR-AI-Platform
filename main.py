#!/usr/bin/env python3
import os
from pathlib import Path
from secrets import token_hex

from nicegui import ui

import src.pipelines.chatbot
import src.pipelines.help
import src.pipelines.report_from_logs


@ui.page('/')
def welcome_screen():
    with ui.column().classes('w-full min-h-screen items-center justify-between py-10 px-4 text-center relative bg-white'):
        # Header & Logo Section
        with ui.column().classes('items-center justify-center gap-2 w-full max-w-3xl mx-auto'):
            with ui.element('div').classes('relative mb-6').style('width: 220px; height: 220px;'):
                ui.element('div').classes('absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full border-[3px] animate-spin opacity-50 pointer-events-none').style(
        'width: 220px; height: 220px; border-color: #0ea5e9 transparent #0ea5e9 transparent; animation-duration: 7s;'
                )
                # Inner reverse spinning circle (Magenta)
                ui.element('div').classes('absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full border-y-[4px] border-x-transparent opacity-60 pointer-events-none').style(
                    'width: 195px; height: 195px; border-color: #d946ef; animation: spin 4s linear infinite reverse;'
                )
                # Pulsing glow effect (Magenta accent)
                ui.element('div').classes('absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full animate-pulse pointer-events-none').style(
                    'width: 170px; height: 170px; background: radial-gradient(circle, rgba(217,70,239,0.15) 0%, rgba(255,255,255,0) 70%); animation-duration: 2s;'
                )
                # Logo with matching magenta shadow
                ui.image('assets/media/mar_ai_logo.png').classes('absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full object-cover z-10 border border-gray-100 shadow-[0_0_20px_rgba(217,70,239,0.25)]').style(
                    'width: 160px; height: 160px;'
                )

            ui.label("Hi, I'm MAR(AI). I can help you explain and reason over maritime documents.").classes('text-2xl font-bold text-gray-800 mb-2')
            ui.label('Mara Maritime AI Workspace — Select an operational module to launch:').classes('text-sm font-medium text-gray-600 mb-6')
        
        # Module Action Buttons
        with ui.row().classes('gap-4 flex-wrap justify-center items-center my-4'):
            ui.button('Chat', on_click=lambda: ui.navigate.to('/chat'), icon='chat').classes('px-6 py-3 bg-blue-600 text-white font-semibold rounded-xl shadow-md hover:bg-blue-700')
            ui.button('Run Investigation', on_click=lambda: ui.navigate.to('/report'), icon='assessment').classes('px-6 py-3 bg-gray-900 text-white font-semibold rounded-xl shadow-md hover:bg-gray-800')
            ui.button('About', on_click=lambda: ui.navigate.to('/help'), icon='help').classes('px-6 py-3 bg-gray-100 text-gray-800 font-semibold rounded-xl shadow-md hover:bg-gray-200')

        # Footer & Disclaimers
        with ui.column().classes('items-center justify-center gap-1 w-full max-w-xl mx-auto mt-6'):
            ui.label('The research leading to this software has received funding from the AI Port Center, based in Delft, the Netherlands.').classes('text-xs font-normal text-gray-500 mb-1')
            ui.label('Disclaimer: This tool heavily relies on AI. AI can make mistakes! Please use carefully.').classes('text-xs italic text-red-500')


def start():
    secret_path = Path('.nicegui/session.key')
    secret_path.parent.mkdir(exist_ok=True)
    try:
        fd = os.open(secret_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        secret = secret_path.read_text()
    else:
        secret = token_hex(32)
        with os.fdopen(fd, 'w') as stream:
            stream.write(secret)
    ui.run(storage_secret=secret, host='0.0.0.0',port=8080,title="Maritime AI Labs | Safe-NET", show=False, reload=os.getenv("NICEGUI_RELOAD", "1") == "1")

if __name__ in {"__main__", "__mp_main__"}:
    start()
