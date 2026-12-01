import asyncio
from datetime import UTC, datetime
from importlib import import_module
from unittest.mock import AsyncMock, MagicMock

from telegram import Chat, Message, MessageEntity, Update, User
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    DictPersistence,
    MessageHandler,
)

from conv_hl import F_text_and_no_command, guard_text_callback
from conv_hl.reserve_conv_hl import reserve_conv_hl
from conv_hl.tickets_admin_conv_hl import tickets_admin_conv_hl
from handlers import main_hl, reserve_hl
from handlers.tickets_admin.constants import MENU, SEARCH_USER, TICKET_LIST
from settings.settings import COMMAND_DICT
from setup_bot_handlers import _add_conversation_handlers, _add_message_handlers


def test_competing_ticket_workflows_are_registered_in_separate_groups():
    application = MagicMock()

    _add_conversation_handlers(application)

    handler_groups = {
        call.args[0].name: call.kwargs.get('group', 0)
        for call in application.add_handler.call_args_list
        if isinstance(call.args[0], ConversationHandler)
    }

    assert handler_groups['reserve'] == 0
    assert handler_groups['tickets_admin'] == 1
    assert 'migration_admin' not in handler_groups


def test_standalone_migration_command_is_not_registered_or_catalogued():
    application = MagicMock()

    _add_conversation_handlers(application)

    command_names = {
        command
        for call in application.add_handler.call_args_list
        for command in getattr(call.args[0], 'commands', ())
    }
    assert 'migration_admin' not in command_names
    assert 'MIGRATION_ADMIN' not in COMMAND_DICT


def test_unknown_slash_command_is_not_captured_as_feedback():
    application = MagicMock()
    _add_message_handlers(application)
    feedback_handler = next(
        call.args[0]
        for call in application.add_handler.call_args_list
        if call.args[0].callback == main_hl.feedback_send_msg
    )
    chat = Chat(id=123, type=Chat.PRIVATE)
    user = User(id=456, first_name='Tester', is_bot=False)
    command = '/migration_admin'
    command_update = Update(
        update_id=5,
        message=Message(
            message_id=5,
            date=datetime.now(UTC),
            chat=chat,
            from_user=user,
            text=command,
            entities=[MessageEntity(
                type=MessageEntity.BOT_COMMAND,
                offset=0,
                length=len(command),
            )],
        ),
    )
    text_update = Update(
        update_id=6,
        message=Message(
            message_id=6,
            date=datetime.now(UTC),
            chat=chat,
            from_user=user,
            text='Обычное сообщение',
        ),
    )

    assert not feedback_handler.check_update(command_update)
    assert feedback_handler.check_update(text_update)


def test_reserve_list_next_and_persistent_handlers_are_preserved():
    assert any(
        isinstance(handler, CommandHandler)
        and COMMAND_DICT['LIST'][0] in handler.commands
        for handler in reserve_conv_hl.entry_points
    )
    assert any(
        isinstance(handler, CallbackQueryHandler)
        and getattr(handler.pattern, 'pattern', handler.pattern) == 'Next'
        for handler in reserve_conv_hl.states['PAID']
    )
    assert reserve_conv_hl.persistent and reserve_conv_hl.name == 'reserve'
    assert tickets_admin_conv_hl.persistent
    assert tickets_admin_conv_hl.name == 'tickets_admin'




def test_persistent_conversations_restore_after_application_initialization():
    async def run():
        persistence = DictPersistence()
        key = (123, 456)
        await persistence.update_conversation('reserve', key, 'EMAIL')
        await persistence.update_conversation('tickets_admin', key, 'EMAIL')
        await persistence.update_user_data(
            key[1], {'command': 'tickets_admin:create'})

        application = (
            Application.builder()
            .token('123456:TEST')
            .persistence(persistence)
            .build()
        )
        _add_conversation_handlers(application)

        missing = object()
        handlers = (reserve_conv_hl, tickets_admin_conv_hl)
        previous_states = {
            handler: handler._conversations.pop(key, missing)
            for handler in handlers
        }
        try:
            await application._initialize_persistence()
            for handler in handlers:
                await application._add_ch_to_persistence(handler)

            assert reserve_conv_hl._conversations[key] == 'EMAIL'
            assert tickets_admin_conv_hl._conversations[key] == 'EMAIL'
            assert application.user_data[key[1]]['command'] == (
                'tickets_admin:create')
        finally:
            for handler in handlers:
                handler._conversations.pop(key, None)
                if previous_states[handler] is not missing:
                    handler._conversations[key] = previous_states[handler]

    asyncio.run(run())


def test_persistent_ticket_transfer_restores_workflow_and_source_ticket():
    async def run():
        persistence = DictPersistence()
        key = (789, 987)
        await persistence.update_conversation('tickets_admin', key, 1)
        await persistence.update_user_data(key[1], {
            'command': 'tickets_admin:migration',
            'tickets_admin': {'ticket_id': 321},
            'reserve_admin_data': {'ticket_id': 321},
            'reserve_user_data': {'client_data': {'phone': '9123456789'}},
        })

        application = (
            Application.builder()
            .token('123456:TEST')
            .persistence(persistence)
            .build()
        )
        _add_conversation_handlers(application)
        missing = object()
        previous_state = tickets_admin_conv_hl._conversations.pop(key, missing)
        try:
            await application._initialize_persistence()
            await application._add_ch_to_persistence(tickets_admin_conv_hl)

            assert tickets_admin_conv_hl._conversations[key] == 1
            restored_data = application.user_data[key[1]]
            assert restored_data['command'] == 'tickets_admin:migration'
            assert restored_data['tickets_admin']['ticket_id'] == 321
            assert restored_data['reserve_admin_data']['ticket_id'] == 321
            assert restored_data['reserve_user_data']['client_data']['phone'] == (
                '9123456789')
        finally:
            tickets_admin_conv_hl._conversations.pop(key, None)
            if previous_state is not missing:
                tickets_admin_conv_hl._conversations[key] = previous_state

    asyncio.run(run())


def test_tickets_admin_entry_point_keeps_direct_ticket_id(monkeypatch):
    async def run():
        module = import_module('handlers.tickets_admin.inputs')
        init_dialog = AsyncMock()
        show_card = AsyncMock(return_value='CARD_STATE')
        monkeypatch.setattr(module, 'init_conv_hl_dialog', init_dialog)
        monkeypatch.setattr(module, 'show_ticket_card', show_card)

        update = MagicMock()
        context = MagicMock()
        context.args = ['456']
        context.user_data = {}

        result = await module.enter_tickets_admin(update, context)

        assert result == 'CARD_STATE'
        init_dialog.assert_awaited_once_with(update, context)
        show_card.assert_awaited_once_with(
            update, context, 456, edit=False)

    asyncio.run(run())


def test_create_callback_routes_through_registered_tickets_admin_group(monkeypatch):
    async def run():
        application = (
            Application.builder()
            .token('123456:TEST')
            .persistence(DictPersistence())
            .build()
        )
        _add_conversation_handlers(application)
        chat = Chat(id=123, type=Chat.PRIVATE)
        user = User(id=456, first_name='Tester', is_bot=False)
        message = Message(
            message_id=4,
            date=datetime.now(UTC),
            chat=chat,
            from_user=user,
            text='Меню управления билетом',
        )
        callback = MagicMock()
        callback.data = 'ta:create'
        callback.from_user = user
        callback.message = message
        callback.answer = AsyncMock()
        update = Update(update_id=4, callback_query=callback)
        key = (chat.id, user.id)
        missing = object()
        reserve_state = reserve_conv_hl._conversations.pop(key, missing)
        tickets_state = tickets_admin_conv_hl._conversations.pop(key, missing)
        tickets_admin_conv_hl._conversations[key] = MENU

        ticket_admin_module = import_module('conv_hl.tickets_admin_conv_hl')
        start_flow = AsyncMock(return_value='TICKET')
        monkeypatch.setattr(
            ticket_admin_module.reserve_admin_hl,
            'event_selection_option', start_flow,
        )
        context = MagicMock()
        context.user_data = {'command': 'tickets_admin'}

        try:
            processed = []
            for _, handlers in sorted(application.handlers.items()):
                for handler in handlers:
                    check_result = handler.check_update(update)
                    if check_result is not None:
                        await handler.handle_update(
                            update, application, check_result, context)
                        processed.append(handler.name)
                        break

            assert processed == ['tickets_admin']
            assert tickets_admin_conv_hl._conversations[key] == 'TICKET'
            start_flow.assert_awaited_once_with(
                update, context, command='tickets_admin:create')
        finally:
            reserve_conv_hl._conversations.pop(key, None)
            tickets_admin_conv_hl._conversations.pop(key, None)
            if reserve_state is not missing:
                reserve_conv_hl._conversations[key] = reserve_state
            if tickets_state is not missing:
                tickets_admin_conv_hl._conversations[key] = tickets_state

    asyncio.run(run())


def test_all_competing_text_handlers_have_command_guards():
    for conversation in (
            reserve_conv_hl,
            tickets_admin_conv_hl):
        for state_handlers in conversation.states.values():
            for handler in state_handlers:
                if (isinstance(handler, MessageHandler)
                        and handler.filters is F_text_and_no_command):
                    assert hasattr(handler.callback, '__wrapped__')


def test_foreign_command_ends_old_handler_without_touching_target_context():
    async def run():
        context = MagicMock()
        context.user_data = {
            'command': 'tickets_admin:migration',
            'tickets_admin': {'ticket_id': 123},
        }
        callback = MagicMock()

        async def target_callback(update, context):
            callback(update, context)
            return 'TARGET_STATE'

        guarded = guard_text_callback(
            target_callback,
            allowed_commands={'reserve', 'studio'},
        )

        result = await guarded(MagicMock(), context)

        assert result == ConversationHandler.END
        callback.assert_not_called()
        assert context.user_data == {
            'command': 'tickets_admin:migration',
            'tickets_admin': {'ticket_id': 123},
        }

    asyncio.run(run())


def test_email_guard_passes_unknown_mode_but_stops_known_foreign_mode():
    async def run():
        context = MagicMock()
        callback = MagicMock()

        async def target_callback(update, context):
            callback(update, context)
            return 'EMAIL_STATE'

        guarded = guard_text_callback(
            target_callback,
            allowed_commands={'reserve', 'studio', 'reserve_admin'},
            allow_unrecognized=True,
        )

        context.user_data = {'command': None}
        assert await guarded(MagicMock(), context) == 'EMAIL_STATE'
        callback.assert_called_once()

        for marker in (
                'tickets_admin', 'migration_admin', 'tickets_admin:create',
                'tickets_admin:migration'):
            callback.reset_mock()
            context.user_data = {'command': marker}
            assert await guarded(MagicMock(), context) == ConversationHandler.END
            callback.assert_not_called()

    asyncio.run(run())


def test_exact_supported_workflow_markers_are_accepted():
    async def run():
        for marker in (
                'reserve', 'studio', 'list', 'reserve_admin', 'tickets_admin',
                'tickets_admin:create', 'tickets_admin:migration'):
            callback = MagicMock()

            async def target_callback(update, context, callback=callback):
                callback()
                return 'STATE'

            context = MagicMock()
            context.user_data = {'command': marker}
            guarded = guard_text_callback(target_callback, {marker})

            assert await guarded(MagicMock(), context) == 'STATE'
            callback.assert_called_once()

        callback = MagicMock()

        async def target_callback(update, context):
            callback()
            return 'STATE'

        context = MagicMock()
        context.user_data = {'command': 'reserve_admin_extra'}
        guarded = guard_text_callback(
            target_callback, {'reserve_admin'})

        assert await guarded(MagicMock(), context) == ConversationHandler.END
        callback.assert_not_called()

    asyncio.run(run())


def test_active_reserve_ends_and_next_application_group_handles_same_text(
        monkeypatch):
    async def run():
        application = (
            Application.builder()
            .token('123456:TEST')
            .persistence(DictPersistence())
            .build()
        )
        _add_conversation_handlers(application)

        chat = Chat(id=123, type=Chat.PRIVATE)
        user = User(id=456, first_name='Tester', is_bot=False)
        update = Update(
            update_id=1,
            message=Message(
                message_id=1,
                date=datetime.now(UTC),
                chat=chat,
                from_user=user,
                text='name@example.com',
            ),
        )
        key = (chat.id, user.id)
        missing = object()
        reserve_state = reserve_conv_hl._conversations.pop(key, missing)
        tickets_state = tickets_admin_conv_hl._conversations.pop(key, missing)
        try:
            target_handler = next(
                handler for handler in tickets_admin_conv_hl.states[SEARCH_USER]
                if isinstance(handler, MessageHandler)
            )
            original_callback = target_handler.callback
            target_callback = MagicMock()

            async def handle_target(update, context):
                target_callback(update, context)
                return TICKET_LIST

            target_handler.callback = handle_target
            public_email = MagicMock()

            async def get_public_email(update, context):
                public_email(update, context)
                return 'PUBLIC_EMAIL_HANDLED'

            monkeypatch.setattr(reserve_hl, 'get_email', get_public_email)
            context = MagicMock()
            context.user_data = {'command': 'tickets_admin'}
            reserve_conv_hl._conversations[key] = 'EMAIL'
            tickets_admin_conv_hl._conversations[key] = SEARCH_USER

            processed = []
            for group, handlers in sorted(application.handlers.items()):
                for handler in handlers:
                    check_result = handler.check_update(update)
                    if check_result is not None:
                        await handler.handle_update(
                            update, application, check_result, context)
                        processed.append(handler.name)
                        break

            assert processed == ['reserve', 'tickets_admin']
            assert key not in reserve_conv_hl._conversations
            assert tickets_admin_conv_hl._conversations[key] == TICKET_LIST
            assert target_callback.call_count == 1
            assert public_email.call_count == 0
        finally:
            if 'target_handler' in locals():
                target_handler.callback = original_callback
            reserve_conv_hl._conversations.pop(key, None)
            tickets_admin_conv_hl._conversations.pop(key, None)
            if reserve_state is not missing:
                reserve_conv_hl._conversations[key] = reserve_state
            if tickets_state is not missing:
                tickets_admin_conv_hl._conversations[key] = tickets_state

    asyncio.run(run())


def test_active_tickets_admin_ends_and_reserve_handles_same_text():
    async def run():
        application = (
            Application.builder()
            .token('123456:TEST')
            .persistence(DictPersistence())
            .build()
        )
        _add_conversation_handlers(application)
        chat = Chat(id=123, type=Chat.PRIVATE)
        user = User(id=456, first_name='Tester', is_bot=False)
        update = Update(
            update_id=2,
            message=Message(
                message_id=2,
                date=datetime.now(UTC),
                chat=chat,
                from_user=user,
                text='name@example.com',
            ),
        )
        key = (chat.id, user.id)
        missing = object()
        reserve_state = reserve_conv_hl._conversations.pop(key, missing)
        tickets_state = tickets_admin_conv_hl._conversations.pop(key, missing)
        public_email_handler = next(
            handler for handler in reserve_conv_hl.states['EMAIL']
            if isinstance(handler, MessageHandler)
        )
        original_callback = public_email_handler.callback
        try:
            public_email = MagicMock()

            async def get_public_email(update, context):
                public_email(update, context)
                return 'EMAIL'

            public_email_handler.callback = guard_text_callback(
                get_public_email, {'reserve', 'studio'})
            context = MagicMock()
            context.user_data = {'command': 'reserve'}
            reserve_conv_hl._conversations[key] = 'EMAIL'
            tickets_admin_conv_hl._conversations[key] = SEARCH_USER

            processed = []
            for group, handlers in sorted(application.handlers.items()):
                for handler in handlers:
                    check_result = handler.check_update(update)
                    if check_result is not None:
                        await handler.handle_update(
                            update, application, check_result, context)
                        processed.append(handler.name)
                        break

            assert processed == ['reserve', 'tickets_admin']
            assert reserve_conv_hl._conversations[key] == 'EMAIL'
            assert key not in tickets_admin_conv_hl._conversations
            assert public_email.call_count == 1
        finally:
            public_email_handler.callback = original_callback
            reserve_conv_hl._conversations.pop(key, None)
            tickets_admin_conv_hl._conversations.pop(key, None)
            if reserve_state is not missing:
                reserve_conv_hl._conversations[key] = reserve_state
            if tickets_state is not missing:
                tickets_admin_conv_hl._conversations[key] = tickets_state

    asyncio.run(run())


def test_unregistered_standalone_migration_does_not_handle_text():
    async def run():
        application = (
            Application.builder()
            .token('123456:TEST')
            .persistence(DictPersistence())
            .build()
        )
        _add_conversation_handlers(application)
        chat = Chat(id=123, type=Chat.PRIVATE)
        user = User(id=456, first_name='Tester', is_bot=False)
        update = Update(
            update_id=3,
            message=Message(
                message_id=3,
                date=datetime.now(UTC),
                chat=chat,
                from_user=user,
                text='1',
            ),
        )
        key = (chat.id, user.id)
        missing = object()
        tickets_state = tickets_admin_conv_hl._conversations.pop(key, missing)
        target_handler = next(
            handler for handler in tickets_admin_conv_hl.states[2]
            if isinstance(handler, MessageHandler)
        )
        original_callback = target_handler.callback
        target_calls = MagicMock()

        async def handle_target(update, context):
            target_calls(update, context)
            return TICKET_LIST

        target_handler.callback = guard_text_callback(
            handle_target, {'tickets_admin:migration'})
        context = MagicMock()
        context.user_data = {'command': 'tickets_admin:migration'}
        tickets_admin_conv_hl._conversations[key] = 2

        try:
            processed = []
            for group, handlers in sorted(application.handlers.items()):
                for handler in handlers:
                    check_result = handler.check_update(update)
                    if check_result is not None:
                        await handler.handle_update(
                            update, application, check_result, context)
                        processed.append(handler.name)
                        break

            assert processed == ['tickets_admin']
            assert tickets_admin_conv_hl._conversations[key] == TICKET_LIST
            assert target_calls.call_count == 1
        finally:
            target_handler.callback = original_callback
            tickets_admin_conv_hl._conversations.pop(key, None)
            if tickets_state is not missing:
                tickets_admin_conv_hl._conversations[key] = tickets_state

    asyncio.run(run())