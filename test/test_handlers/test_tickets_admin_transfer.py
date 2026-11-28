import asyncio
import importlib
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram.ext import ConversationHandler

from db.enum import TicketStatus
from handlers.tickets_admin.constants import MENU
from handlers.tickets_admin.transfer import (
    cb_custom_ticket_params,
    cb_ticket_selected,
    cb_transfer_back,
)


@pytest.mark.parametrize(
    ('user_data', 'expected_ticket_id'),
    [
        ({'tickets_admin': {'ticket_id': 101}}, 101),
        ({'tickets_admin': {'current_ticket_id': 102}}, 102),
        ({'reserve_admin_data': {'ticket_id': 103}}, 103),
        ({'tickets_admin': {}}, None),
    ],
)
def test_cb_transfer_back_finds_ticket_id_safely(
    monkeypatch, user_data, expected_ticket_id,
):
    async def run():
        update = MagicMock()
        context = MagicMock()
        context.user_data = user_data
        show_ticket_card = AsyncMock(return_value='TICKET_CARD')
        monkeypatch.setattr(
            'handlers.tickets_admin.display.show_ticket_card', show_ticket_card)

        result = await cb_transfer_back(update, context)

        if expected_ticket_id is None:
            assert result == MENU
            show_ticket_card.assert_not_awaited()
        else:
            assert result == 'TICKET_CARD'
            show_ticket_card.assert_awaited_once_with(
                update, context, expected_ticket_id, edit=False)

    asyncio.run(run())


@pytest.mark.parametrize('transfer_handler', [
    cb_ticket_selected,
    cb_custom_ticket_params,
])
def test_transfer_completion_uses_new_ticket_and_shows_results_in_order(
    monkeypatch, transfer_handler,
):
    async def run():
        events = []
        update = MagicMock()
        update.callback_query = None
        update.effective_message.message_thread_id = 12
        update.effective_chat.send_message = AsyncMock(
            side_effect=lambda **kwargs: events.append(('confirmation', kwargs)))
        context = MagicMock()
        context.user_data = {
            'command': 'tickets_admin:migration',
            'tickets_admin': {'ticket_id': 10, 'transfer_result_ticket_id': 20},
        }
        context.session = MagicMock()

        async def show_buyer(update_arg, context_arg, ticket_id):
            events.append(('buyer', ticket_id))
            return 'BUYER_CARD'

        async def show_ticket(update_arg, context_arg, ticket_id, *, edit=True):
            events.append(('ticket', ticket_id, edit))
            return 'TICKET_CARD'

        monkeypatch.setattr(
            'handlers.tickets_admin.buyer.show_buyer_card', show_buyer)
        monkeypatch.setattr(
            'handlers.tickets_admin.display.show_ticket_card', show_ticket)
        monkeypatch.setattr(
            'handlers.tickets_admin.transfer.db_postgres.get_ticket',
            AsyncMock(return_value=MagicMock(status=TicketStatus.CREATED)),
        )

        if transfer_handler is cb_ticket_selected:
            monkeypatch.setattr(
                'handlers.reserve_admin_hl.start_forma_info',
                AsyncMock(return_value=ConversationHandler.END),
            )
        else:
            migration_module = importlib.import_module(
                'conv_hl.migration_admin_conv_hl')
            monkeypatch.setattr(
                migration_module, 'handle_custom_migration_params',
                AsyncMock(return_value=ConversationHandler.END),
            )

        result = await transfer_handler(update, context)

        assert result == 'TICKET_CARD'
        assert [event[0] for event in events] == ['confirmation', 'buyer', 'ticket']
        assert '20' in events[0][1]['text']
        assert events[1] == ('buyer', 20)
        assert events[2] == ('ticket', 20, False)

    asyncio.run(run())


def test_canceled_transfer_warns_without_buyer_text(monkeypatch):
    async def run():
        update = MagicMock()
        update.callback_query = None
        update.effective_message.message_thread_id = 12
        update.effective_chat.send_message = AsyncMock()
        context = MagicMock()
        context.user_data = {
            'command': 'tickets_admin:migration',
            'tickets_admin': {'ticket_id': 10, 'transfer_result_ticket_id': 20},
        }
        context.session = MagicMock()
        buyer = AsyncMock()
        card = AsyncMock(return_value='TICKET_CARD')

        monkeypatch.setattr(
            'handlers.tickets_admin.buyer.show_buyer_card', buyer)
        monkeypatch.setattr(
            'handlers.tickets_admin.display.show_ticket_card', card)
        monkeypatch.setattr(
            'handlers.tickets_admin.transfer.db_postgres.get_ticket',
            AsyncMock(return_value=MagicMock(status=TicketStatus.CANCELED)),
        )
        monkeypatch.setattr(
            'handlers.reserve_admin_hl.start_forma_info',
            AsyncMock(return_value=ConversationHandler.END),
        )

        result = await cb_ticket_selected(update, context)

        assert result == 'TICKET_CARD'
        buyer.assert_not_awaited()
        update.effective_chat.send_message.assert_awaited_once()
        assert 'ручн' in update.effective_chat.send_message.await_args.kwargs['text'].lower()
        card.assert_awaited_once_with(update, context, 20, edit=False)

    asyncio.run(run())


def test_unverifiable_transfer_status_requires_manual_check(monkeypatch):
    async def run():
        update = MagicMock()
        update.callback_query = None
        update.effective_message.message_thread_id = 12
        update.effective_chat.send_message = AsyncMock()
        context = MagicMock()
        context.user_data = {
            'command': 'tickets_admin:migration',
            'tickets_admin': {'ticket_id': 10, 'transfer_result_ticket_id': 20},
        }
        context.session = MagicMock()
        buyer = AsyncMock()
        card = AsyncMock(return_value='TICKET_CARD')

        async def fail_to_load_ticket(*args):
            raise RuntimeError('database unavailable')

        monkeypatch.setattr(
            'handlers.tickets_admin.buyer.show_buyer_card', buyer)
        monkeypatch.setattr(
            'handlers.tickets_admin.display.show_ticket_card', card)
        monkeypatch.setattr(
            'handlers.tickets_admin.transfer.db_postgres.get_ticket',
            fail_to_load_ticket,
        )
        monkeypatch.setattr(
            'handlers.reserve_admin_hl.start_forma_info',
            AsyncMock(return_value=ConversationHandler.END),
        )

        result = await cb_ticket_selected(update, context)

        assert result == 'TICKET_CARD'
        buyer.assert_not_awaited()
        warning = update.effective_chat.send_message.await_args.kwargs['text'].lower()
        assert 'ручн' in warning
        assert 'не повторяйте' in warning
        card.assert_awaited_once_with(update, context, 20, edit=False)

    asyncio.run(run())


@pytest.mark.parametrize('failed_action', ['confirmation', 'buyer', 'ticket'])
def test_transfer_completion_continues_after_ui_delivery_failure(
    monkeypatch, caplog, failed_action,
):
    async def run():
        events = []
        update = MagicMock()
        update.callback_query = None
        update.effective_message.message_thread_id = 12

        async def send_confirmation(**kwargs):
            events.append('confirmation')
            if failed_action == 'confirmation':
                raise RuntimeError('confirmation delivery failed')

        update.effective_chat.send_message = AsyncMock(side_effect=send_confirmation)
        context = MagicMock()
        context.user_data = {
            'command': 'tickets_admin:migration',
            'tickets_admin': {'ticket_id': 10, 'transfer_result_ticket_id': 20},
        }
        context.session = MagicMock()

        async def show_buyer(*args):
            events.append('buyer')
            if failed_action == 'buyer':
                raise RuntimeError('buyer card delivery failed')

        async def show_ticket(*args, **kwargs):
            events.append('ticket')
            if failed_action == 'ticket':
                raise RuntimeError('ticket card delivery failed')
            return 'TICKET_CARD'

        monkeypatch.setattr(
            'handlers.tickets_admin.buyer.show_buyer_card', show_buyer)
        monkeypatch.setattr(
            'handlers.tickets_admin.display.show_ticket_card', show_ticket)
        monkeypatch.setattr(
            'handlers.tickets_admin.transfer.db_postgres.get_ticket',
            AsyncMock(return_value=MagicMock(status=TicketStatus.CREATED)),
        )
        monkeypatch.setattr(
            'handlers.reserve_admin_hl.start_forma_info',
            AsyncMock(return_value=ConversationHandler.END),
        )

        with caplog.at_level('ERROR'):
            await cb_ticket_selected(update, context)

        assert events == ['confirmation', 'buyer', 'ticket']
        assert 'delivery failed' in caplog.text

    asyncio.run(run())


def test_custom_transfer_keeps_new_id_after_context_cleanup(monkeypatch):
    migration_module = importlib.import_module(
        'conv_hl.migration_admin_conv_hl')

    async def run():
        update = MagicMock()
        update.effective_message.text = '1 2 3000'
        update.effective_chat.send_message = AsyncMock()
        context = MagicMock()
        context.session = MagicMock()
        context.user_data = {
            'command': 'tickets_admin:migration',
            'tickets_admin': {'ticket_id': 10},
            'reserve_admin_data': {'ticket_id': 10},
            'reserve_user_data': {},
        }
        custom_ticket = MagicMock(base_ticket_id=5)

        monkeypatch.setattr(
            migration_module, 'parse_and_create_custom_ticket',
            AsyncMock(return_value=(custom_ticket, None)),
        )
        monkeypatch.setattr(
            migration_module, 'apply_custom_ticket_to_reserve', MagicMock())
        monkeypatch.setattr(
            migration_module.db_postgres, 'get_ticket',
            AsyncMock(return_value=MagicMock(id=10)),
        )

        async def execute_migration(*args, **kwargs):
            context.user_data['tickets_admin'][
                'transfer_result_ticket_id'] = 20
            return 20

        monkeypatch.setattr(
            migration_module, 'execute_ticket_migration', execute_migration)

        result = await migration_module.handle_custom_migration_params(
            update, context)

        assert result == ConversationHandler.END
        assert context.user_data['tickets_admin']['transfer_result_ticket_id'] == 20
        assert 'reserve_admin_data' not in context.user_data
        assert 'reserve_user_data' not in context.user_data
        update.effective_chat.send_message.assert_not_awaited()

    asyncio.run(run())


def test_post_commit_error_still_finishes_transfer_when_new_id_is_saved(monkeypatch):
    async def run():
        events = []
        update = MagicMock()
        update.callback_query = None
        update.effective_message.message_thread_id = 12
        update.effective_chat.send_message = AsyncMock(
            side_effect=lambda **kwargs: events.append('confirmation'))
        context = MagicMock()
        context.user_data = {
            'command': 'tickets_admin:migration',
            'tickets_admin': {'ticket_id': 10, 'transfer_result_ticket_id': 20},
        }
        context.session = MagicMock()

        async def show_buyer(*args):
            events.append('buyer')

        async def show_ticket(*args, **kwargs):
            events.append('ticket')
            return 'TICKET_CARD'

        monkeypatch.setattr(
            'handlers.tickets_admin.buyer.show_buyer_card', show_buyer)
        monkeypatch.setattr(
            'handlers.tickets_admin.display.show_ticket_card', show_ticket)
        monkeypatch.setattr(
            'handlers.tickets_admin.transfer.db_postgres.get_ticket',
            AsyncMock(return_value=MagicMock(status=TicketStatus.CREATED)),
        )
        monkeypatch.setattr(
            'handlers.reserve_admin_hl.start_forma_info',
            AsyncMock(side_effect=RuntimeError('post-commit sync failed')),
        )

        result = await cb_ticket_selected(update, context)

        assert result == 'TICKET_CARD'
        assert events == ['confirmation', 'buyer', 'ticket']

    asyncio.run(run())