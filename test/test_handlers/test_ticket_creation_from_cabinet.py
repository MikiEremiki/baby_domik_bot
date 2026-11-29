import asyncio
from importlib import import_module
from unittest.mock import AsyncMock, MagicMock

from telegram.error import BadRequest
from telegram.ext import ConversationHandler, MessageHandler

from conv_hl.reserve_conv_hl import reserve_conv_hl
from handlers.tickets_admin.constants import MENU

ticket_admin_module = import_module('conv_hl.tickets_admin_conv_hl')


def test_tickets_admin_menu_shows_create_for_operation_grant(monkeypatch):
    async def run():
        can_create = AsyncMock(return_value=True)
        monkeypatch.setattr(
            ticket_admin_module, 'can_operation', can_create,
            raising=False,
        )
        monkeypatch.setattr(
            ticket_admin_module, 'init_conv_hl_dialog', AsyncMock())
        monkeypatch.setattr(
            ticket_admin_module, 'set_back_context', AsyncMock())

        update = MagicMock()
        update.effective_user.id = 123
        update.effective_message.message_thread_id = None
        update.effective_chat.send_message = AsyncMock()

        context = MagicMock()
        context.args = []
        context.session = object()
        context.user_data = {}

        result = await ticket_admin_module.enter_tickets_admin(
            update, context)

        assert result == MENU
        can_create.assert_awaited_once_with(
            123, 'reserve_admin', context.session)
        reply_markup = update.effective_chat.send_message.call_args.kwargs[
            'reply_markup']
        assert any(
            button.callback_data == 'ta:create'
            for row in reply_markup.inline_keyboard
            for button in row
        )

    asyncio.run(run())


def test_tickets_admin_menu_hides_create_without_operation_grant(monkeypatch):
    async def run():
        monkeypatch.setattr(
            ticket_admin_module, 'can_operation',
            AsyncMock(return_value=False), raising=False)
        monkeypatch.setattr(
            ticket_admin_module, 'init_conv_hl_dialog', AsyncMock())
        monkeypatch.setattr(
            ticket_admin_module, 'set_back_context', AsyncMock())

        update = MagicMock()
        update.effective_user.id = 123
        update.effective_message.message_thread_id = None
        update.effective_chat.send_message = AsyncMock()
        context = MagicMock()
        context.args = []
        context.session = object()
        context.user_data = {}

        await ticket_admin_module.enter_tickets_admin(update, context)

        reply_markup = update.effective_chat.send_message.call_args.kwargs[
            'reply_markup']
        assert all(
            button.callback_data != 'ta:create'
            for row in reply_markup.inline_keyboard
            for button in row
        )

    asyncio.run(run())


def test_email_guards_reject_foreign_creation_markers():
    async def run():
        public_email = next(
            handler for handler in reserve_conv_hl.states['EMAIL']
            if isinstance(handler, MessageHandler)
        )
        admin_email = next(
            handler for handler in ticket_admin_module.states['EMAIL']
            if isinstance(handler, MessageHandler)
        )

        context = MagicMock()
        context.user_data = {'command': 'reserve_admin'}
        assert await public_email.callback(
            MagicMock(), context) == ConversationHandler.END

        context.user_data = {'command': 'tickets_admin'}
        assert await admin_email.callback(
            MagicMock(), context) == ConversationHandler.END

    asyncio.run(run())


def test_create_callback_starts_existing_flow_with_ticket_admin_marker(monkeypatch):
    async def run():
        start_flow = AsyncMock(return_value='EVENT_SELECTION')
        monkeypatch.setattr(
            ticket_admin_module.reserve_admin_hl,
            'event_selection_option', start_flow,
        )
        update = MagicMock()
        update.callback_query.answer = AsyncMock()
        context = MagicMock()

        result = await ticket_admin_module.start_ticket_creation(
            update, context)

        assert result == 'EVENT_SELECTION'
        update.callback_query.answer.assert_awaited_once()
        start_flow.assert_awaited_once_with(
            update, context, command='tickets_admin:create')

    asyncio.run(run())


def test_event_selection_sets_creation_marker_after_context_reset(monkeypatch):
    async def run():
        reserve_admin_module = import_module('handlers.reserve_admin_hl')

        async def reset_context(update, context):
            context.user_data.clear()

        monkeypatch.setattr(
            reserve_admin_module, 'init_conv_hl_dialog', reset_context)
        monkeypatch.setattr(
            reserve_admin_module, 'set_back_context', AsyncMock())

        update = MagicMock()
        update.callback_query = None
        update.effective_chat.send_message = AsyncMock()
        update.effective_message.message_thread_id = None
        context = MagicMock()
        context.user_data = {'old_workflow': True}

        result = await reserve_admin_module.event_selection_option(
            update, context, command='tickets_admin:create')

        assert result == 1
        assert context.user_data['command'] == 'tickets_admin:create'
        assert context.user_data['postfix_for_cancel'] == 'tickets_admin:create'

    asyncio.run(run())


def test_event_selection_edits_tickets_admin_message_on_callback(monkeypatch):
    async def run():
        reserve_admin_module = import_module('handlers.reserve_admin_hl')
        monkeypatch.setattr(
            reserve_admin_module, 'init_conv_hl_dialog', AsyncMock())
        monkeypatch.setattr(
            reserve_admin_module, 'set_back_context', AsyncMock())

        update = MagicMock()
        update.callback_query.edit_message_text = AsyncMock()
        update.callback_query.edit_message_reply_markup = AsyncMock()
        update.effective_chat.send_message = AsyncMock()
        update.effective_message.message_thread_id = None
        context = MagicMock()
        context.user_data = {}

        await reserve_admin_module.event_selection_option(
            update, context, command='tickets_admin:create')

        update.callback_query.edit_message_text.assert_awaited_once()
        update.effective_chat.send_message.assert_not_awaited()
        update.callback_query.edit_message_reply_markup.assert_not_awaited()

    asyncio.run(run())


def test_event_selection_fallback_removes_previous_keyboard(monkeypatch):
    async def run():
        reserve_admin_module = import_module('handlers.reserve_admin_hl')
        monkeypatch.setattr(
            reserve_admin_module, 'init_conv_hl_dialog', AsyncMock())
        monkeypatch.setattr(
            reserve_admin_module, 'set_back_context', AsyncMock())

        update = MagicMock()
        update.callback_query.edit_message_text = AsyncMock(
            side_effect=BadRequest('Message cannot be edited'))
        update.callback_query.edit_message_reply_markup = AsyncMock()
        update.effective_chat.send_message = AsyncMock()
        update.effective_message.message_thread_id = None
        context = MagicMock()
        context.user_data = {}

        await reserve_admin_module.event_selection_option(
            update, context, command='tickets_admin:create')

        update.effective_chat.send_message.assert_awaited_once()
        update.callback_query.edit_message_reply_markup.assert_awaited_once_with(
            reply_markup=None)

    asyncio.run(run())


def test_cancel_create_returns_to_tickets_admin_menu(monkeypatch):
    async def run():
        from handlers import main_hl

        update = MagicMock()
        update.callback_query.data = 'Отменить-tickets_admin:create'
        update.callback_query.answer = AsyncMock()
        update.effective_user = object()
        update.effective_chat.id = 123
        update.effective_message.message_thread_id = None

        context = MagicMock()
        context.user_data = {
            'command': 'tickets_admin:create',
            'STATE': 'MONTH',
        }
        context.bot_data = {
            'texts': {
                'description': '',
                'address': '',
                'ask_question': '',
            },
        }

        cancel_common = AsyncMock()
        cleanup = AsyncMock()
        show_menu = AsyncMock(return_value=MENU)
        monkeypatch.setattr(main_hl, 'cancel_common', cancel_common)
        monkeypatch.setattr(
            main_hl, 'clean_context_on_end_handler', cleanup)
        monkeypatch.setattr(
            ticket_admin_module, 'enter_tickets_admin', show_menu)

        result = await main_hl.cancel(update, context)

        assert result == MENU
        cancel_common.assert_awaited_once()
        cleanup.assert_awaited_once()
        show_menu.assert_awaited_once_with(update, context)

    asyncio.run(run())