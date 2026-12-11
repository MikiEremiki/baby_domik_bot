import asyncio
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import InlineKeyboardButton

from handlers import init_conv_hl_dialog
import handlers.reserve.choice as reserve_choice
from utilities.utl_context import clean_context_on_end_handler


def test_init_conv_hl_dialog_clears_stale_select_mode():
    async def run():
        update = MagicMock()
        update.effective_message.text = '/list_wait'
        context = MagicMock()
        context.user_data = {'select_mode': 'DATE'}

        state = await init_conv_hl_dialog(update, context)

        assert state == 'START'
        assert 'select_mode' not in context.user_data

    asyncio.run(run())


def test_clean_context_on_end_handler_removes_transient_data_and_preserves_metadata():
    async def run():
        cleanup_keys = (
            'STATE', 'command', 'postfix_for_cancel', 'common_data',
            'birthday_user_data', 'reserve_user_data', 'reserve_admin_data',
            'editing_auto_sending', 'new_auto_sending', 'select_mode',
            'repertoire_group', 'month_afisha', 'reply_markup',
            'support_message_id', 'theater_event', 'schedule_event',
            'promotion', 'new_promotion', 'message', 'sales',
        )
        user = object()
        last_interaction_time = datetime(2026, 12, 11, 12)
        event_materials_data = 'owned by event materials workflow'
        context = MagicMock()
        context.user_data = {
            **{key: object() for key in cleanup_keys},
            'user': user,
            'last_interaction_time': last_interaction_time,
            'event_materials_file_path': event_materials_data,
        }
        logger = MagicMock()

        await clean_context_on_end_handler(logger, context)

        assert all(key not in context.user_data for key in cleanup_keys)
        assert context.user_data['user'] is user
        assert context.user_data['last_interaction_time'] is last_interaction_time
        assert context.user_data['event_materials_file_path'] == event_materials_data

    asyncio.run(run())


@pytest.fixture(params=[False, True], ids=['without_afisha', 'with_afisha'])
def list_wait_scenario(monkeypatch, request):
    has_afisha = request.param
    schedule_event = SimpleNamespace(
        id=42,
        theater_event_id=7,
        datetime_event=datetime(2026, 12, 12, 12),
        qty_child_free_seat=1,
        qty_adult_free_seat=2,
    )
    theater_event = SimpleNamespace(id=7, name='Мероприятие')
    place = SimpleNamespace(id=1, name='Зал')
    afisha = SimpleNamespace(file_id='afisha-file-id') if has_afisha else None

    monkeypatch.setattr(
        reserve_choice, '_guard_effective_message', AsyncMock(return_value=None))
    monkeypatch.setattr(
        reserve_choice, 'get_type_event_ids_by_command', AsyncMock(return_value=[1]))
    monkeypatch.setattr(
        reserve_choice.db_postgres, 'get_schedule_events_by_type_actual',
        AsyncMock(return_value=[schedule_event]))
    monkeypatch.setattr(
        reserve_choice, 'filter_schedule_event_by_active',
        AsyncMock(return_value=[schedule_event]))
    monkeypatch.setattr(reserve_choice, 'get_unique_months', lambda events: [12])
    monkeypatch.setattr(
        reserve_choice, 'clean_replay_kb_and_send_typing_action',
        AsyncMock(return_value=SimpleNamespace(message_id=100)))
    monkeypatch.setattr(
        reserve_choice, 'create_kbd_with_months',
        AsyncMock(return_value=[InlineKeyboardButton('Декабрь', callback_data='12')]))
    monkeypatch.setattr(reserve_choice, 'set_back_context', AsyncMock())

    monkeypatch.setattr(
        reserve_choice.db_postgres, 'get_schedule_events_by_ids',
        AsyncMock(return_value=[schedule_event]))
    monkeypatch.setattr(
        reserve_choice, 'get_theater_and_schedule_events_by_month',
        AsyncMock(return_value=(((1, theater_event),), [schedule_event])))
    monkeypatch.setattr(
        reserve_choice, 'create_event_names_text', AsyncMock(return_value='Список'))
    monkeypatch.setattr(
        reserve_choice, 'create_kbd_schedule',
        AsyncMock(return_value=[InlineKeyboardButton('Мероприятие', callback_data='7')]))
    monkeypatch.setattr(
        reserve_choice, 'create_kbd_unique_dates',
        AsyncMock(return_value=[InlineKeyboardButton('12.12', callback_data='2026-12-12')]))
    monkeypatch.setattr(
        reserve_choice.db_postgres, 'get_afisha', AsyncMock(return_value=afisha))

    monkeypatch.setattr(
        reserve_choice.db_postgres, 'get_theater_event',
        AsyncMock(return_value=theater_event))
    monkeypatch.setattr(
        reserve_choice.db_postgres, 'get_schedule_events_by_ids_and_theater',
        AsyncMock(return_value=[schedule_event]))
    monkeypatch.setattr(
        reserve_choice.db_postgres, 'get_default_place',
        AsyncMock(return_value=place))
    monkeypatch.setattr(
        reserve_choice, 'effective_place', lambda event, default_place: place)
    monkeypatch.setattr(
        reserve_choice, 'unique_events_group_by_date',
        AsyncMock(return_value=({date(2026, 12, 12): [schedule_event]}, ['12:00'])))
    monkeypatch.setattr(
        reserve_choice, 'create_kbd_for_date_in_reserve',
        AsyncMock(return_value=[InlineKeyboardButton('12.12', callback_data='12')]))
    monkeypatch.setattr(
        reserve_choice, 'get_text_for_reserve',
        AsyncMock(return_value=('Мероприятие', 'Описание')))

    update = MagicMock()
    update.callback_query = None
    update.effective_message.text = '/list_wait'
    update.effective_message.is_topic_message = False
    update.effective_message.message_thread_id = None
    update.effective_message.message_id = 99
    update.effective_message.photo = []
    update.effective_chat.id = 123
    update.effective_chat.type = 'private'
    update.effective_chat.send_message = AsyncMock()
    update.effective_chat.send_photo = AsyncMock()
    update.effective_user = MagicMock()

    context = MagicMock()
    context.user_data = {'select_mode': 'DATE'}
    context.bot_data = {'texts': {'text_legend': ''}}
    context.bot.delete_message = AsyncMock()
    context.session = MagicMock()

    query = MagicMock()
    query.data = 'MONTH|12'
    query.answer = AsyncMock()
    query.delete_message = AsyncMock()
    query.edit_message_text = AsyncMock()

    return SimpleNamespace(
        has_afisha=has_afisha,
        update=update,
        context=context,
        query=query,
    )


def test_list_wait_routes_show_selection_to_list_wait(list_wait_scenario):
    async def run():
        has_afisha = list_wait_scenario.has_afisha
        update = list_wait_scenario.update
        context = list_wait_scenario.context
        query = list_wait_scenario.query

        month_state = await reserve_choice.choice_month(update, context)
        assert month_state == 'MONTH'

        update.callback_query = query
        show_state = await reserve_choice.choice_show(update, context)

        assert show_state == 'SHOW'
        assert bool(update.effective_chat.send_photo.await_count) is has_afisha
        show_markup = (
            update.effective_chat.send_photo.call_args.kwargs['reply_markup']
            if has_afisha
            else update.effective_chat.send_message.call_args.kwargs['reply_markup']
        )
        show_callbacks = [
            button.callback_data
            for row in show_markup.inline_keyboard
            for button in row
        ]
        assert any(callback.startswith('SHOW|') for callback in show_callbacks)
        assert not any(callback.startswith('DATE|') for callback in show_callbacks)

        query.data = 'SHOW|7'
        update.effective_message.photo = [object()] if has_afisha else []

        list_wait_state = await reserve_choice.choice_date(update, context)

        assert list_wait_state == 'LIST_WAIT'
        assert context.user_data['STATE'] == 'LIST_WAIT'
        list_wait_markup = (
            update.effective_chat.send_message.call_args.kwargs['reply_markup']
            if has_afisha
            else query.edit_message_text.call_args.kwargs['reply_markup']
        )
        list_wait_callbacks = [
            button.callback_data
            for row in list_wait_markup.inline_keyboard
            for button in row
        ]
        assert any(callback.startswith('LIST_WAIT|') for callback in list_wait_callbacks)

    asyncio.run(run())