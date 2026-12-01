import asyncio
from importlib import import_module
from unittest.mock import AsyncMock, MagicMock

from telegram.error import BadRequest
from telegram.ext import CallbackQueryHandler, ConversationHandler, MessageHandler

from conv_hl.reserve_conv_hl import reserve_conv_hl
from handlers.tickets_admin.constants import MENU

ticket_admin_module = import_module('conv_hl.tickets_admin_conv_hl')
ticket_admin_inputs_module = import_module('handlers.tickets_admin.inputs')


def test_tickets_admin_menu_shows_create_for_operation_grant(monkeypatch):
    async def run():
        can_create = AsyncMock(return_value=True)
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'can_operation', can_create,
            raising=False,
        )
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'init_conv_hl_dialog', AsyncMock())
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'set_back_context', AsyncMock())

        update = MagicMock()
        update.callback_query = None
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
            ticket_admin_inputs_module, 'can_operation',
            AsyncMock(return_value=False), raising=False)
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'init_conv_hl_dialog', AsyncMock())
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'set_back_context', AsyncMock())

        update = MagicMock()
        update.callback_query = None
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


def test_tickets_admin_menu_edits_callback_message(monkeypatch):
    async def run():
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'can_operation',
            AsyncMock(return_value=False), raising=False)
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'init_conv_hl_dialog', AsyncMock())
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'set_back_context', AsyncMock())

        update = MagicMock()
        update.callback_query.edit_message_text = AsyncMock()
        update.callback_query.edit_message_reply_markup = AsyncMock()
        update.effective_user.id = 123
        update.effective_message.message_thread_id = None
        update.effective_chat.send_message = AsyncMock()
        context = MagicMock()
        context.args = []
        context.session = object()
        context.user_data = {}

        await ticket_admin_module.enter_tickets_admin(update, context)

        update.callback_query.edit_message_text.assert_awaited_once()
        update.effective_chat.send_message.assert_not_awaited()
        update.callback_query.edit_message_reply_markup.assert_not_awaited()

    asyncio.run(run())


def test_tickets_admin_menu_fallback_removes_callback_keyboard(monkeypatch):
    async def run():
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'can_operation',
            AsyncMock(return_value=False), raising=False)
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'init_conv_hl_dialog', AsyncMock())
        monkeypatch.setattr(
            ticket_admin_inputs_module, 'set_back_context', AsyncMock())

        update = MagicMock()
        update.callback_query.edit_message_text = AsyncMock(
            side_effect=BadRequest('Message cannot be edited'))
        update.callback_query.edit_message_reply_markup = AsyncMock()
        update.effective_user.id = 123
        update.effective_message.message_thread_id = None
        update.effective_chat.send_message = AsyncMock()
        context = MagicMock()
        context.args = []
        context.session = object()
        context.user_data = {}

        await ticket_admin_module.enter_tickets_admin(update, context)

        update.effective_chat.send_message.assert_awaited_once()
        update.callback_query.edit_message_reply_markup.assert_awaited_once_with(
            reply_markup=None)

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


def test_cancel_create_does_not_reopen_tickets_admin_menu(monkeypatch):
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

        assert result == ConversationHandler.END
        cancel_common.assert_awaited_once()
        cleanup.assert_awaited_once()
        show_menu.assert_not_awaited()

    asyncio.run(run())


def test_admin_creation_suppresses_final_chat_message(monkeypatch):
    async def run():
        from handlers.reserve import payment

        for handler_name, progress_text in (
            ('confirm_admin_without_payment', 'Создаю новые билеты в бд...'),
            ('confirm_admin_reserved', 'Резервирую места в бд...'),
        ):
            update = MagicMock()
            update.callback_query.answer = AsyncMock()
            update.effective_chat.send_action = AsyncMock()
            context = MagicMock()
            context.session = object()
            context.config.sheets.sheet_id_domik = 'sheet-id'
            context.user_data = {
                'command': 'tickets_admin:create',
                'reserve_user_data': {
                    'chose_base_ticket_id': 5,
                    'choose_schedule_event_id': 10,
                    'client_data': {},
                },
            }
            status_message = MagicMock()
            status_message.edit_text = AsyncMock()
            update.effective_chat.send_message = AsyncMock(
                return_value=status_message)

            monkeypatch.setattr(
                payment.db_postgres, 'get_base_ticket',
                AsyncMock(return_value=MagicMock()))
            monkeypatch.setattr(
                payment, 'get_schedule_event_ids_studio',
                AsyncMock(return_value=[10]))

            async def create_tickets(*args, _context=context):
                _context.user_data['reserve_user_data']['ticket_ids'] = [42]
                return [42]

            monkeypatch.setattr(
                payment, 'create_tickets_and_people', create_tickets)
            monkeypatch.setattr(
                payment, 'publish_write_client_reserve', AsyncMock())
            monkeypatch.setattr(
                payment, 'decrease_free_seat', AsyncMock(return_value=True))
            monkeypatch.setattr(
                payment, 'processing_successful_payment', AsyncMock())

            result = await getattr(payment, handler_name)(update, context)

            assert result == ConversationHandler.END
            update.effective_chat.send_message.assert_awaited_once_with(
                progress_text)
            if handler_name == 'confirm_admin_without_payment':
                status_message.edit_text.assert_awaited_with(
                    'Билеты успешно созданы')

    asyncio.run(run())


def test_ticket_creation_completion_opens_new_ticket_card(monkeypatch):
    async def run():
        update = MagicMock()
        context = MagicMock()
        context.user_data = {
            'command': 'tickets_admin:create',
            'reserve_user_data': {'ticket_ids': [42]},
        }
        show_card = AsyncMock(return_value='TICKET_CARD')
        monkeypatch.setattr(ticket_admin_module, 'show_ticket_card', show_card)

        for wrapper_name, completion_name in (
            ('_confirm_admin_without_payment', 'confirm_admin_without_payment'),
            ('_confirm_admin_reserved', 'confirm_admin_reserved'),
        ):
            context.user_data['command'] = 'tickets_admin:create'
            completion = AsyncMock(return_value=ConversationHandler.END)
            monkeypatch.setattr(
                ticket_admin_module.reserve_hl, completion_name, completion)

            result = await getattr(ticket_admin_module, wrapper_name)(
                update, context)

            assert result == 'TICKET_CARD'
            completion.assert_awaited_once_with(update, context)
            show_card.assert_awaited_with(update, context, 42)
            assert context.user_data['command'] == 'tickets_admin'
            assert context.user_data['postfix_for_cancel'] == 'tickets_admin'
            show_card.reset_mock()

    asyncio.run(run())


def test_tickets_admin_continue_button_starts_payment_flow():
    pay_handlers = [
        handler
        for handler in ticket_admin_module.states['CONFIRM_RESERVATION']
        if isinstance(handler, CallbackQueryHandler)
        and getattr(handler.pattern, 'pattern', handler.pattern) == '^PAY$'
    ]

    assert len(pay_handlers) == 1
    assert pay_handlers[0].callback is ticket_admin_module._confirm_admin_go_pay


def test_admin_continue_delegates_to_existing_payment_flow(monkeypatch):
    update = MagicMock()
    context = MagicMock()
    context.user_data = {'command': 'tickets_admin:create'}
    start_payment = AsyncMock(return_value='PAID')
    monkeypatch.setattr(
        ticket_admin_module.reserve_hl, 'confirm_go_pay', start_payment)

    result = asyncio.run(
        ticket_admin_module._confirm_admin_go_pay(update, context))

    assert result == 'PAID'
    start_payment.assert_awaited_once_with(update, context)


def test_public_reserve_does_not_handle_admin_continue_callback(monkeypatch):
    async def run():
        pay_handler = next(
            handler
            for handler in reserve_conv_hl.states['CONFIRM_RESERVATION']
            if isinstance(handler, CallbackQueryHandler)
            and getattr(handler.pattern, 'pattern', handler.pattern) == '^PAY$'
        )
        confirm_payment = AsyncMock()
        monkeypatch.setattr(
            ticket_admin_module.reserve_hl, 'confirm_go_pay', confirm_payment)
        context = MagicMock()
        context.user_data = {'command': 'tickets_admin:create'}

        result = await pay_handler.callback(MagicMock(), context)

        assert result == ConversationHandler.END
        confirm_payment.assert_not_awaited()

    asyncio.run(run())


def test_tickets_admin_registers_payment_follow_up_states():
    assert {'PROMOCODE_INPUT', 'PAID', 'WAIT_RECEIPT', 'WAIT_DOCUMENT'} <= set(
        ticket_admin_module.states)


def test_public_reserve_next_entrypoint_ignores_admin_payment(monkeypatch):
    next_handler = next(
        handler
        for handler in reserve_conv_hl.entry_points
        if isinstance(handler, CallbackQueryHandler)
        and getattr(handler.pattern, 'pattern', handler.pattern) == 'Next'
    )
    notification = AsyncMock()
    monkeypatch.setattr(
        ticket_admin_module.reserve_hl,
        'processing_successful_notification', notification)
    context = MagicMock()
    context.user_data = {'command': 'tickets_admin:create'}

    result = asyncio.run(next_handler.callback(MagicMock(), context))

    assert result == ConversationHandler.END
    notification.assert_not_awaited()