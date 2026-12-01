import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
)

from conv_hl.reserve_conv_hl import _email_back, _email_input, reserve_conv_hl
from conv_hl.tickets_admin_conv_hl import tickets_admin_conv_hl
from handlers import reserve_admin_hl, reserve_hl
from handlers.common_hl import validate_phone_or_request
from handlers.reserve.choice import choice_mode
from handlers.reserve.common import _update_children, send_msg_get_child
from handlers.reserve.input import _update_children as input_update_children
from handlers.reserve.input import get_phone
from handlers.reserve.payment import show_reservation_summary
from settings.settings import COMMAND_DICT
from utilities.utl_check import is_admin_workflow


def test_validate_phone_or_request_normalizes_phone(monkeypatch):
    async def fake_request_phone_number(update, context):
        raise AssertionError('request_phone_number should not be called for a valid phone')

    monkeypatch.setattr('handlers.common_hl.request_phone_number', fake_request_phone_number)

    phone, message = asyncio.run(
        validate_phone_or_request(None, None, '+7 (999) 111-22-33')
    )

    assert phone == '9991112233'
    assert message is None


def test_validate_phone_or_request_requests_contact_for_invalid_phone(monkeypatch):
    fake_message = object()

    async def fake_request_phone_number(update, context):
        return fake_message

    monkeypatch.setattr('handlers.common_hl.request_phone_number', fake_request_phone_number)

    phone, message = asyncio.run(
        validate_phone_or_request(None, None, '12345')
    )

    assert phone == None
    assert message is fake_message


def test_reserve_hl_reexports_choice_handler():
    assert reserve_hl.choice_mode is choice_mode


def test_reserve_hl_reexports_input_and_payment_handlers():
    assert reserve_hl.get_phone is get_phone
    assert reserve_hl.show_reservation_summary is show_reservation_summary
    assert input_update_children is _update_children


def test_reserve_admin_command_is_removed_from_public_conversation():
    assert 'RESERVE_ADMIN' not in COMMAND_DICT
    assert all(
        not isinstance(handler, CommandHandler)
        or 'reserve_admin' not in handler.commands
        for handler in reserve_conv_hl.entry_points
    )


def test_public_and_admin_creation_have_separate_email_paths():
    public_email_input = next(
        handler for handler in reserve_conv_hl.states['EMAIL']
        if isinstance(handler, MessageHandler)
    )
    admin_email_input = next(
        handler for handler in tickets_admin_conv_hl.states['EMAIL']
        if isinstance(handler, MessageHandler)
    )

    assert public_email_input.callback.__wrapped__ is _email_input
    assert admin_email_input.callback.__wrapped__ is reserve_admin_hl.get_email_admin
    assert any(
        isinstance(handler, CallbackQueryHandler)
        and handler.callback is reserve_admin_hl.email_confirm
        for handler in tickets_admin_conv_hl.states['EMAIL']
    )


def test_public_reservation_uses_only_public_email_callback():
    email_handlers = [
        handler for handler in reserve_conv_hl.states['EMAIL']
        if isinstance(handler, MessageHandler)
    ]

    assert len(email_handlers) == 1
    assert email_handlers[0].callback.__wrapped__ is _email_input
    assert any(
        isinstance(handler, CallbackQueryHandler)
        and handler.callback is _email_back
        for handler in reserve_conv_hl.states['EMAIL']
    )


def test_admin_reserve_event_selection_saves_event_text(monkeypatch):
    async def run():
        message = MagicMock()
        message.edit_text = AsyncMock()
        update = MagicMock()
        update.effective_chat.id = 123
        update.effective_chat.send_message = AsyncMock(return_value=message)
        update.effective_message.text = '456'

        schedule_event = MagicMock(
            id=456, qty_adult_free_seat=2, qty_child_free_seat=3)
        theater_event = MagicMock(id=789)
        monkeypatch.setattr(
            reserve_admin_hl, 'get_schedule_theater_base_tickets',
            AsyncMock(return_value=([], schedule_event, theater_event, None)))
        monkeypatch.setattr(
            reserve_admin_hl, 'create_str_info_by_schedule_event_id',
            AsyncMock(return_value='Информация о событии'))
        monkeypatch.setattr(
            reserve_admin_hl, 'create_kbd_and_text_tickets_for_choice',
            AsyncMock(return_value=([], 'Текст выбора')))
        monkeypatch.setattr(
            reserve_admin_hl, 'create_replay_markup',
            AsyncMock(return_value=MagicMock()))
        monkeypatch.setattr(
            reserve_admin_hl, 'transform_html',
            lambda text: MagicMock(text=text, entities=[]))

        context = MagicMock()
        context.bot.delete_message = AsyncMock()
        context.user_data = {
            'message': 1,
            'postfix_for_cancel': 'reserve_admin',
            'reserve_user_data': {},
        }

        state = await reserve_admin_hl.choice_option_of_reserve(update, context)

        assert state == 'TICKET'
        assert context.user_data['reserve_user_data']['text_select_event'] == (
            'Информация о событии')

    asyncio.run(run())


def test_tickets_admin_create_lists_available_event_ids(monkeypatch):
    async def run():
        message = MagicMock(id=42)
        query = MagicMock()
        query.data = 'id'
        query.edit_message_text = AsyncMock(return_value=message)
        query.answer = AsyncMock()

        update = MagicMock()
        update.callback_query = query
        update.effective_user = MagicMock()

        event = MagicMock(
            id=456,
            theater_event=MagicMock(name='Колобок'),
            datetime_event=datetime(2030, 1, 1, 15, 0, tzinfo=timezone.utc),
        )
        get_events = AsyncMock(return_value=[event])
        monkeypatch.setattr(
            reserve_admin_hl.db_postgres,
            'get_schedule_events_filtered',
            get_events,
        )
        set_back_context = AsyncMock()
        monkeypatch.setattr(
            reserve_admin_hl, 'set_back_context', set_back_context)

        context = MagicMock()
        context.session = object()
        context.user_data = {
            'STATE': 1,
            'postfix_for_cancel': 'tickets_admin',
            'command': 'tickets_admin:create',
        }

        state = await reserve_admin_hl.enter_event_id(update, context)

        assert state == 2
        text = query.edit_message_text.call_args.kwargs['text']
        assert 'Введите id события' in text
        assert 'ID 456' in text
        assert 'Колобок' in text
        get_events.assert_awaited_once()
        query.answer.assert_awaited_once()

        filters = get_events.call_args.kwargs
        assert filters['actual_only'] is False
        assert filters['flag_turn_in_bot'] == 'true'
        assert filters['populate_seats'] is False

    asyncio.run(run())


def test_update_children_modes(monkeypatch):
    async def run():
        mock_search = AsyncMock(return_value=[("Имя1", 3, 1)])
        mock_phone = AsyncMock(return_value=[("Имя2", 4, 2)])
        mock_my = AsyncMock(return_value=[("Имя3", 5, 3)])
        mock_can = AsyncMock(return_value=False)  # Not admin

        monkeypatch.setattr('handlers.reserve.common.db_postgres.search_children', mock_search)
        monkeypatch.setattr('handlers.reserve.common.db_postgres.get_children_by_phone', mock_phone)
        monkeypatch.setattr('handlers.reserve.common.db_postgres.get_children', mock_my)
        monkeypatch.setattr('handlers.reserve.common.can_or_false', mock_can)

        update = MagicMock()
        update.effective_user.id = 12345
        context = MagicMock()
        context.session = MagicMock()

        # 1. SEARCH_NAME
        context.user_data = {
            'command': 'reserve',
            'reserve_user_data': {
                'child_filter_mode': 'SEARCH_NAME',
                'child_search_name': 'Тест'
            }
        }
        res = await _update_children(update, context)
        assert res == [("Имя1", 3, 1)]
        mock_search.assert_awaited_with(
            context.session, name_query='Тест', user_id=12345, admin_mode=False
        )

        # 2. SEARCH_AGE
        context.user_data = {
            'command': 'reserve',
            'reserve_user_data': {
                'child_filter_mode': 'SEARCH_AGE',
                'child_search_age': 4
            }
        }
        res = await _update_children(update, context)
        assert res == [("Имя1", 3, 1)]
        mock_search.assert_awaited_with(
            context.session, age_query=4, user_id=12345, admin_mode=False
        )

        # 3. PHONE with results
        context.user_data = {
            'command': 'reserve',
            'reserve_user_data': {
                'child_filter_mode': 'PHONE',
                'client_data': {'phone': '9991112233'}
            }
        }
        res = await _update_children(update, context)
        assert res == [("Имя2", 4, 2)]
        mock_phone.assert_awaited_with(
            context.session, '9991112233', user_id=12345, admin_mode=False
        )

        # 4. PHONE empty fallback to MY for non-admin
        mock_phone.return_value = []
        context.user_data = {
            'command': 'reserve',
            'reserve_user_data': {
                'child_filter_mode': 'PHONE',
                'client_data': {'phone': '9991112233'}
            }
        }
        res = await _update_children(update, context)
        assert res == [("Имя3", 5, 3)]
        assert context.user_data['reserve_user_data']['child_filter_mode'] == 'MY'
        mock_my.assert_awaited_with(context.session, 12345)

        # 5. Fallback MY
        context.user_data = {
            'command': 'reserve',
            'reserve_user_data': {
                'child_filter_mode': 'MY'
            }
        }
        res = await _update_children(update, context)
        assert res == [("Имя3", 5, 3)]

    asyncio.run(run())


def test_ticket_transfer_uses_operation_grant_for_admin_child_search(monkeypatch):
    async def run():
        user_id = 12345
        update = MagicMock()
        update.effective_user.id = user_id
        context = MagicMock()
        context.session = MagicMock()

        assert is_admin_workflow('tickets_admin:migration')
        assert not is_admin_workflow('migration_admin')

        for has_grant in (True, False):
            search = AsyncMock(return_value=[('Child', 8, 1)])
            can_operation = AsyncMock(return_value=has_grant)
            monkeypatch.setattr(
                'handlers.reserve.common.db_postgres.search_children', search)
            monkeypatch.setattr(
                'handlers.reserve.common.can_operation', can_operation)
            context.user_data = {
                'command': 'tickets_admin:migration',
                'reserve_user_data': {
                    'child_filter_mode': 'SEARCH_NAME',
                    'child_search_name': 'Child',
                },
            }

            result = await _update_children(update, context)

            assert result == [('Child', 8, 1)]
            can_operation.assert_awaited_once_with(
                user_id, 'migration_admin', context.session)
            search.assert_awaited_once_with(
                context.session,
                name_query='Child',
                user_id=None if has_grant else user_id,
                admin_mode=has_grant,
            )

    asyncio.run(run())


def test_send_msg_get_child(monkeypatch):
    async def run():
        mock_ticket = MagicMock()
        mock_ticket.quality_of_children = 1
        mock_ticket_get = AsyncMock(return_value=mock_ticket)
        mock_update_chld = AsyncMock(return_value=[("Ребенок", 3, 10)])
        mock_back = AsyncMock()

        monkeypatch.setattr('handlers.reserve.common.db_postgres.get_base_ticket', mock_ticket_get)
        monkeypatch.setattr('handlers.reserve.common._update_children', mock_update_chld)
        monkeypatch.setattr('handlers.reserve.common.set_back_context', mock_back)
        monkeypatch.setattr('handlers.reserve.common.db_postgres.count_adult_phones', AsyncMock(return_value=1))

        update = MagicMock()
        update.effective_user.id = 555
        update.effective_chat.send_message = AsyncMock(return_value=MagicMock(message_id=99))
        context = MagicMock()
        context.session = MagicMock()
        context.user_data = {
            'command': 'reserve',
            'postfix_for_cancel': 'canc',
            'reserve_user_data': {
                'chose_base_ticket_id': 1,
            }
        }

        msg = await send_msg_get_child(update, context)
        assert msg.message_id == 99
        assert context.user_data['reserve_user_data']['children'] == [("Ребенок", 3, 10)]
        mock_ticket_get.assert_awaited_once_with(context.session, 1)
        mock_update_chld.assert_awaited_once_with(update, context)
        update.effective_chat.send_message.assert_awaited_once()
        mock_back.assert_awaited_once()

    asyncio.run(run())