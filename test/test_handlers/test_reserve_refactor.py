from unittest.mock import AsyncMock, MagicMock
import asyncio
from datetime import datetime, timezone

import pytest
from telegram import (
    Bot, CallbackQuery, Chat, Message, MessageEntity, Update, User,
)
from telegram.ext import (
    CallbackQueryHandler, CommandHandler, ConversationHandler, MessageHandler,
)
from telegram.warnings import PTBUserWarning

from conv_hl.reserve_conv_hl import (
    _handle_email_confirmation,
    _handle_email_input,
    _handle_ticket_selection,
    reserve_conv_hl,
)
from handlers.common_hl import validate_phone_or_request
from handlers import reserve_hl, reserve_admin_hl, ticket_hl
from handlers.reserve.choice import choice_mode
from handlers.reserve.input import get_phone, _update_children as input_update_children
from handlers.reserve.common import _update_children, send_msg_get_child
from handlers.reserve.payment import show_reservation_summary
from setup_bot_handlers import _add_conversation_handlers
from settings.settings import COMMAND_DICT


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


def test_reserve_admin_reenters_the_shared_reservation_conversation():
    admin_command = COMMAND_DICT['RESERVE_ADMIN'][0]
    assert reserve_conv_hl.allow_reentry
    assert any(
        isinstance(handler, CommandHandler) and admin_command in handler.commands
        for handler in reserve_conv_hl.entry_points
    )

    application = MagicMock()
    _add_conversation_handlers(application)
    registered_handlers = [
        call.args[0] for call in application.add_handler.call_args_list
    ]
    reservation_conversations = [
        handler for handler in registered_handlers
        if isinstance(handler, ConversationHandler)
        and handler.name in {'reserve', 'reserve_admin'}
    ]

    assert reservation_conversations == [reserve_conv_hl]
    handler_groups = {
        call.args[0].name: call.kwargs.get('group', 0)
        for call in application.add_handler.call_args_list
        if isinstance(call.args[0], ConversationHandler)
    }
    assert handler_groups['reserve'] == 0


def test_active_reserve_can_switch_to_admin_and_route_email(monkeypatch):
    async def run():
        class TestBot(Bot):
            async def send_message(self, *args, **kwargs):
                return MagicMock()

            async def edit_message_text(self, *args, **kwargs):
                return MagicMock(id=789)

            async def answer_callback_query(self, *args, **kwargs):
                return True

        bot = TestBot('123456:TEST')
        bot._bot_user = User(
            id=123456, first_name='Test Bot', is_bot=True,
            username='test_bot',
        )

        async def start_reserve(update, context):
            context.user_data['command'] = 'reserve'
            return 'EMAIL'

        async def select_admin_ticket(update, context):
            return 'TICKET'

        async def get_admin_email(update, context):
            return 'CONFIRM_RESERVATION'

        def make_update(update_id, text=None, callback_data=None):
            chat = Chat(id=123, type=Chat.PRIVATE)
            chat.set_bot(bot)
            user = User(id=456, first_name='Tester', is_bot=False)
            entities = []
            if text and text.startswith('/'):
                command = text.split()[0]
                entities = [MessageEntity(
                    type=MessageEntity.BOT_COMMAND,
                    offset=0,
                    length=len(command),
                )]
            message = Message(
                message_id=update_id,
                date=datetime.now(timezone.utc),
                chat=chat,
                from_user=user,
                text=text,
                entities=entities,
                is_topic_message=False,
            )
            message.set_bot(bot)

            if callback_data is None:
                return Update(update_id=update_id, message=message)

            query = CallbackQuery(
                id=str(update_id),
                from_user=user,
                chat_instance='test_chat',
                message=message,
                data=callback_data,
            )
            query.set_bot(bot)
            return Update(update_id=update_id, callback_query=query)

        states = {
            state: handlers.copy()
            for state, handlers in reserve_conv_hl.states.items()
        }
        ticket_id_handler = next(
            handler for handler in states[2]
            if isinstance(handler, MessageHandler)
        )
        states[2] = [
            MessageHandler(ticket_id_handler.filters, select_admin_ticket)
            if handler is ticket_id_handler else handler
            for handler in states[2]
        ]

        entry_points = []
        for handler in reserve_conv_hl.entry_points:
            if (isinstance(handler, CommandHandler)
                    and COMMAND_DICT['RESERVE'][0] in handler.commands):
                entry_points.append(CommandHandler(
                    COMMAND_DICT['RESERVE'][0], start_reserve))
            else:
                entry_points.append(handler)

        with pytest.warns(
            PTBUserWarning,
            match=r"If 'per_message=False', 'CallbackQueryHandler'",
        ):
            conversation = ConversationHandler(
                entry_points=entry_points,
                states=states,
                fallbacks=reserve_conv_hl.fallbacks,
                allow_reentry=reserve_conv_hl.allow_reentry,
                per_message=False,
            )
        assert conversation.per_message is False
        assert any(
            isinstance(handler, CallbackQueryHandler)
            for handler in conversation.entry_points
        )
        assert any(
            isinstance(handler, CallbackQueryHandler)
            for handlers in conversation.states.values()
            for handler in handlers
        )
        assert any(
            isinstance(handler, MessageHandler)
            for handlers in conversation.states.values()
            for handler in handlers
        )
        application = MagicMock()
        context = MagicMock()
        context.user_data = {}

        async def process(update):
            check_result = conversation.check_update(update)
            assert check_result is not None
            await conversation.handle_update(
                update, application, check_result, context)
            return check_result

        monkeypatch.setattr(
            reserve_admin_hl, 'set_back_context', AsyncMock())
        admin_ticket = AsyncMock(return_value='EMAIL')
        admin_email = AsyncMock(side_effect=get_admin_email)
        monkeypatch.setattr(reserve_admin_hl, 'start_forma_info', admin_ticket)
        monkeypatch.setattr(reserve_admin_hl, 'get_email_admin', admin_email)

        await process(make_update(1, text='/reserve'))

        admin_command_result = conversation.check_update(
            make_update(2, text='/reserve_admin'))
        assert admin_command_result is not None
        assert admin_command_result[0] == 'EMAIL'
        await conversation.handle_update(
            make_update(2, text='/reserve_admin'), application,
            admin_command_result, context)

        await process(make_update(3, callback_data='id'))
        await process(make_update(4, text='456'))
        await process(make_update(5, callback_data='TICKET|456'))
        email_result = await process(
            make_update(6, text='parent@example.com'))

        assert email_result[0] == 'EMAIL'
        assert context.user_data['command'] == 'reserve_admin'
        admin_ticket.assert_awaited_once()
        admin_email.assert_awaited_once()
        assert admin_email.await_args.args[0].effective_message.text == (
            'parent@example.com')

    asyncio.run(run())


def test_shared_reservation_handlers_dispatch_by_command(monkeypatch):
    async def run():
        update = MagicMock()
        context = MagicMock()
        context.user_data = {'command': 'reserve_admin'}

        admin_ticket = AsyncMock(return_value='ADMIN_TICKET')
        admin_email_confirm = AsyncMock(return_value='ADMIN_EMAIL_CONFIRM')
        admin_email_input = AsyncMock(return_value='ADMIN_EMAIL_INPUT')
        monkeypatch.setattr(reserve_admin_hl, 'start_forma_info', admin_ticket)
        monkeypatch.setattr(reserve_admin_hl, 'email_confirm', admin_email_confirm)
        monkeypatch.setattr(reserve_admin_hl, 'get_email_admin', admin_email_input)

        assert await _handle_ticket_selection(update, context) == 'ADMIN_TICKET'
        assert await _handle_email_confirmation(update, context) == 'ADMIN_EMAIL_CONFIRM'
        assert await _handle_email_input(update, context) == 'ADMIN_EMAIL_INPUT'

        admin_ticket.assert_awaited_once_with(update, context)
        admin_email_confirm.assert_awaited_once_with(update, context)
        admin_email_input.assert_awaited_once_with(update, context)

        context.user_data = {'command': 'reserve'}
        regular_ticket = AsyncMock(return_value='REGULAR_TICKET')
        regular_email = AsyncMock(return_value='REGULAR_EMAIL')
        monkeypatch.setattr(ticket_hl, 'get_ticket', regular_ticket)
        monkeypatch.setattr(reserve_hl, 'get_email', regular_email)

        assert await _handle_ticket_selection(update, context) == 'REGULAR_TICKET'
        assert await _handle_email_confirmation(update, context) == 'REGULAR_EMAIL'
        assert await _handle_email_input(update, context) == 'REGULAR_EMAIL'

        regular_ticket.assert_awaited_once_with(update, context)
        assert regular_email.await_count == 2

    asyncio.run(run())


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