from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import ReplyKeyboardMarkup
from telegram.error import BadRequest
from telegram.ext import ConversationHandler

from conv_hl.event_materials_conv_hl import event_materials_conv_hl
from handlers import event_materials_hl


@pytest.mark.anyio
async def test_safe_edit_message_text_converts_html_for_telegram():
    query = MagicMock()
    query.edit_message_text = AsyncMock()

    await event_materials_hl._safe_edit_message_text(
        query,
        '<b>Материалы</b><br>Описание',
    )

    kwargs = query.edit_message_text.call_args.kwargs
    assert kwargs['text'] == 'Материалы\nОписание'
    assert kwargs['entities']
    assert kwargs['parse_mode'] is None


@pytest.mark.anyio
async def test_safe_edit_message_text_converts_html_for_fallback_send():
    query = MagicMock()
    query.edit_message_text = AsyncMock(
        side_effect=BadRequest('Message to edit not found')
    )
    query.delete_message = AsyncMock()
    query.message.chat.send_message = AsyncMock()

    await event_materials_hl._safe_edit_message_text(
        query,
        '<b>Материалы</b><br>Описание',
    )

    kwargs = query.message.chat.send_message.call_args.kwargs
    assert kwargs['text'] == 'Материалы\nОписание'
    assert kwargs['entities']
    assert kwargs['parse_mode'] is None


def test_materials_text_escapes_database_values():
    event = SimpleNamespace(name='<b>Название</b>')
    material = SimpleNamespace(id=12, title='<i>Подпись</i>')

    text = event_materials_hl._build_materials_text(event, [material])

    assert '&lt;b&gt;Название&lt;/b&gt;' in text
    assert '&lt;i&gt;Подпись&lt;/i&gt;' in text


def test_materials_keyboard_keeps_delete_buttons_in_order():
    materials = [SimpleNamespace(id=material_id) for material_id in range(1, 6)]

    keyboard = event_materials_hl._build_materials_keyboard(7, materials)

    delete_rows = [
        [button.callback_data for button in row]
        for row in keyboard.inline_keyboard
        if row[0].callback_data.startswith('event_materials_delete_')
    ]
    assert delete_rows == [
        ['event_materials_delete_1', 'event_materials_delete_2'],
        ['event_materials_delete_3', 'event_materials_delete_4'],
        ['event_materials_delete_5'],
    ]


@pytest.mark.anyio
async def test_receive_photo_creates_missing_storage_directory(tmp_path, monkeypatch):
    storage_dir = tmp_path / 'not-created-yet'
    monkeypatch.setattr(event_materials_hl, 'STATIC_EVENT_MATERIALS_DIR', storage_dir)
    update = MagicMock()
    update.effective_message.photo = [SimpleNamespace(file_id='telegram-file-id')]
    update.effective_chat.send_message = AsyncMock()
    downloaded_file = MagicMock()
    downloaded_file.download_to_drive = AsyncMock()
    context = MagicMock()
    context.user_data = {'event_materials_theater_event_id': 7}
    context.bot.get_file = AsyncMock(return_value=downloaded_file)

    await event_materials_hl.receive_photo(update, context)

    assert storage_dir.is_dir()


@pytest.mark.anyio
async def test_receive_photo_uses_reply_keyboard_for_optional_title(tmp_path, monkeypatch):
    monkeypatch.setattr(event_materials_hl, 'STATIC_EVENT_MATERIALS_DIR', tmp_path)
    update = MagicMock()
    update.effective_message.photo = [SimpleNamespace(file_id='telegram-file-id')]
    update.effective_chat.send_message = AsyncMock()
    downloaded_file = MagicMock()
    downloaded_file.download_to_drive = AsyncMock()
    context = MagicMock()
    context.user_data = {'event_materials_theater_event_id': 7}
    context.bot.get_file = AsyncMock(return_value=downloaded_file)

    state = await event_materials_hl.receive_photo(update, context)

    reply_markup = update.effective_chat.send_message.call_args.kwargs['reply_markup']
    assert state == event_materials_hl.TITLE
    assert isinstance(reply_markup, ReplyKeyboardMarkup)


@pytest.mark.anyio
async def test_receive_description_preserves_telegram_html_without_1000_char_limit(monkeypatch):
    text = 'длинный текст ' * 100
    message = SimpleNamespace(
        text=text,
        text_html=f'<b>{text}</b>\n<i>вторая строка</i>',
    )
    update = MagicMock()
    update.effective_message = message
    update.effective_chat.send_message = AsyncMock()
    context = MagicMock()
    context.user_data = {'event_materials_theater_event_id': 7}
    saved_data = {}

    async def capture_saved_description(_update, ctx):
        saved_data['description'] = ctx.user_data['event_materials_description']

    monkeypatch.setattr(
        event_materials_hl, '_save_material_to_db', capture_saved_description)

    state = await event_materials_hl.receive_description(update, context)

    assert state == ConversationHandler.END
    assert saved_data['description'] == f'<b>{text}</b><br><i>вторая строка</i>'
    update.effective_chat.send_message.assert_not_awaited()


@pytest.mark.anyio
async def test_receive_materials_footer_text_saves_telegram_html(monkeypatch):
    update_event = AsyncMock()
    monkeypatch.setattr(event_materials_hl.db_postgres, 'update_theater_event', update_event)
    update = MagicMock()
    update.effective_message = SimpleNamespace(
        text='нижняя строка',
        text_html='<b>нижняя строка</b>\n<a href="https://example.com">ссылка</a>',
    )
    update.effective_chat.send_message = AsyncMock()
    context = MagicMock()
    context.user_data = {'event_materials_theater_event_id': 7}

    state = await event_materials_hl.receive_materials_footer_text(update, context)

    assert state == ConversationHandler.END
    update_event.assert_awaited_once_with(
        context.session,
        7,
        materials_footer_text=(
            '<b>нижняя строка</b><br>'
            '<a href="https://example.com">ссылка</a>'
        ),
    )


def test_materials_footer_edit_and_clear_callbacks_are_registered():
    callbacks = [handler.callback for handler in event_materials_conv_hl.entry_points]

    assert event_materials_hl.edit_materials_footer_start in callbacks
    assert event_materials_hl.clear_materials_footer in callbacks
    assert event_materials_hl.FOOTER_TEXT in event_materials_conv_hl.states


def test_safe_delete_file_rejects_sibling_directory_with_matching_prefix(tmp_path):
    base_dir = tmp_path / 'event-materials'
    sibling_dir = tmp_path / 'event-materials-other'
    base_dir.mkdir()
    sibling_dir.mkdir()
    image_path = sibling_dir / 'image.jpg'
    image_path.touch()

    event_materials_hl._safe_delete_file(image_path, base_dir)

    assert image_path.exists()


@pytest.mark.anyio
async def test_back_to_materials_list_cleans_temporary_upload(tmp_path, monkeypatch):
    static_dir = tmp_path / 'static' / 'img' / 'event-materials'
    static_dir.mkdir(parents=True)
    image_path = static_dir / '7_upload.jpg'
    image_path.touch()
    monkeypatch.setattr(event_materials_hl, 'BASE_DIR', tmp_path)
    monkeypatch.setattr(event_materials_hl, 'STATIC_EVENT_MATERIALS_DIR', static_dir)
    monkeypatch.setattr(
        event_materials_hl.db_postgres,
        'get_theater_event',
        AsyncMock(return_value=SimpleNamespace(name='Спектакль')),
    )
    monkeypatch.setattr(
        event_materials_hl.db_postgres,
        'get_event_materials',
        AsyncMock(return_value=[]),
    )
    query = MagicMock()
    query.data = 'event_materials_list_7'
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    update = MagicMock()
    update.callback_query = query
    context = MagicMock()
    context.user_data = {
        'event_materials_theater_event_id': 7,
        'event_materials_file_path': 'static/img/event-materials/7_upload.jpg',
    }

    state = await event_materials_hl.back_to_materials_list(update, context)

    assert state == ConversationHandler.END
    assert context.user_data == {'STATE': 3}
    assert not image_path.exists()


@pytest.mark.anyio
async def test_database_failure_rolls_back_and_removes_uploaded_file(tmp_path, monkeypatch):
    static_dir = tmp_path / 'static' / 'img' / 'event-materials'
    static_dir.mkdir(parents=True)
    image_path = static_dir / '7_upload.jpg'
    image_path.touch()
    monkeypatch.setattr(event_materials_hl, 'BASE_DIR', tmp_path)
    monkeypatch.setattr(event_materials_hl, 'STATIC_EVENT_MATERIALS_DIR', static_dir)
    monkeypatch.setattr(
        event_materials_hl.db_postgres,
        'create_event_material',
        AsyncMock(side_effect=RuntimeError('database unavailable')),
    )
    update = MagicMock()
    update.effective_chat.send_message = AsyncMock()
    context = MagicMock()
    context.user_data = {
        'event_materials_theater_event_id': 7,
        'event_materials_file_path': 'static/img/event-materials/7_upload.jpg',
    }
    context.session.rollback = AsyncMock()

    await event_materials_hl._save_material_to_db(update, context)

    context.session.rollback.assert_awaited_once()
    assert not image_path.exists()


@pytest.mark.anyio
async def test_cancel_material_upload_removes_file_and_delegates_cancel(tmp_path, monkeypatch):
    static_dir = tmp_path / 'static' / 'img' / 'event-materials'
    static_dir.mkdir(parents=True)
    image_path = static_dir / '7_upload.jpg'
    image_path.touch()
    monkeypatch.setattr(event_materials_hl, 'BASE_DIR', tmp_path)
    monkeypatch.setattr(event_materials_hl, 'STATIC_EVENT_MATERIALS_DIR', static_dir)
    main_cancel = AsyncMock(return_value=ConversationHandler.END)
    monkeypatch.setattr(event_materials_hl, 'main_cancel', main_cancel)
    update = MagicMock()
    context = MagicMock()
    context.user_data = {
        'event_materials_theater_event_id': 7,
        'event_materials_file_path': 'static/img/event-materials/7_upload.jpg',
    }

    state = await event_materials_hl.cancel_material_upload(update, context)

    assert state == ConversationHandler.END
    main_cancel.assert_awaited_once_with(update, context)
    assert not image_path.exists()
    assert 'event_materials_theater_event_id' not in context.user_data


def test_back_and_cancel_callbacks_are_registered_for_each_upload_state():
    for state in (
        event_materials_hl.PHOTO,
        event_materials_hl.TITLE,
        event_materials_hl.DESCRIPTION,
    ):
        callbacks = [
            handler.callback
            for handler in event_materials_conv_hl.states[state]
            if hasattr(handler, 'callback')
        ]
        assert event_materials_hl.back_to_materials_list in callbacks
        assert event_materials_hl.cancel_material_upload in callbacks