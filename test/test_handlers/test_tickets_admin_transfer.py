import asyncio
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram.ext import ConversationHandler

from db.enum import AgeType, TicketStatus
from handlers import main_hl
from handlers.tickets_admin.callbacks import tickets_admin_callback
from handlers.tickets_admin.constants import MENU
from handlers.tickets_admin.transfer import (
    cb_custom_ticket_params,
    cb_ticket_selected,
    cb_transfer_back,
    cb_transfer_start,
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


def test_ticket_card_transfer_callback_routes_ticket_id(monkeypatch):
    async def run():
        update = MagicMock()
        update.callback_query.data = 'ta:transfer:321'
        update.callback_query.answer = AsyncMock()
        context = MagicMock()
        start_transfer = AsyncMock(return_value='TRANSFER_PICK')
        monkeypatch.setattr(
            'handlers.tickets_admin.callbacks.cb_transfer_start',
            start_transfer,
        )

        result = await tickets_admin_callback(update, context)

        assert result == 'TRANSFER_PICK'
        start_transfer.assert_awaited_once_with(update, context, 321)

    asyncio.run(run())


def test_transfer_start_copies_source_ticket_contacts(monkeypatch):
    async def run():
        adult = SimpleNamespace(
            age_type=AgeType.adult, adult=object(), name='Adult Name')
        child = SimpleNamespace(
            age_type=AgeType.child,
            child=SimpleNamespace(age=8),
            name='Child Name',
        )
        ticket = SimpleNamespace(
            people=[adult, child], phone=79991234567)
        update = MagicMock()
        context = MagicMock()
        context.session = MagicMock()
        context.user_data = {
            'tickets_admin': {
                'transfer_result_ticket_id': 9,
                'transfer_result_uncertain': True,
                'transfer_candidate_ticket_id': 9,
            },
            'reserve_admin_data': {},
            'reserve_user_data': {'client_data': {'old': 'data'}},
        }
        migration_ticket = AsyncMock(return_value='TRANSFER_PICK')
        migration_module = importlib.import_module('handlers.migration_admin_hl')
        monkeypatch.setattr(
            'handlers.tickets_admin.transfer.db_postgres.get_ticket',
            AsyncMock(return_value=ticket),
        )
        monkeypatch.setattr(
            migration_module, 'migration_ticket', migration_ticket)

        result = await cb_transfer_start(update, context, 321)

        assert result == 'TRANSFER_PICK'
        assert context.user_data['command'] == 'tickets_admin:migration'
        assert context.user_data['postfix_for_cancel'] == 'tickets_admin'
        assert context.user_data['tickets_admin'] == {'ticket_id': 321}
        assert context.user_data['reserve_admin_data']['ticket_id'] == 321
        assert context.user_data['reserve_user_data']['client_data'] == {
            'name_adult': 'Adult Name',
            'phone': 79991234567,
            'data_children': [['Child Name', '8']],
        }
        migration_ticket.assert_awaited_once_with(update, context)

    asyncio.run(run())


def test_canceling_transfer_returns_to_tickets_admin_menu(monkeypatch):
    async def run():
        update = MagicMock()
        update.callback_query.data = 'Отменить-tickets_admin'
        update.callback_query.answer = AsyncMock()
        context = MagicMock()
        context.user_data = {
            'command': 'tickets_admin:migration',
            'STATE': 'TRANSFER_PICK',
        }
        context.bot_data = {'texts': {
            'description': '', 'address': '', 'ask_question': '',
        }}
        enter_menu = AsyncMock(return_value=MENU)
        tickets_admin_module = importlib.import_module(
            'conv_hl.tickets_admin_conv_hl')

        cancel_common = AsyncMock()
        monkeypatch.setattr(
            'handlers.main_hl.cancel_common', cancel_common)
        monkeypatch.setattr(
            'handlers.main_hl.clean_context_on_end_handler', AsyncMock())
        monkeypatch.setattr(
            tickets_admin_module, 'enter_tickets_admin', enter_menu)

        result = await main_hl.cancel(update, context)

        assert result == ConversationHandler.END
        cancel_common.assert_awaited_once()
        enter_menu.assert_not_awaited()

    asyncio.run(run())


def test_migrated_source_ticket_stops_before_database_and_sheets(monkeypatch):
    migration_module = importlib.import_module('handlers.reserve_admin_hl')

    async def run():
        update = MagicMock()
        context = MagicMock()
        context.user_data = {'command': 'tickets_admin:migration'}
        context.session = MagicMock()
        source_ticket = MagicMock(status=TicketStatus.MIGRATED)
        send_status = AsyncMock()
        migrate_db = AsyncMock()
        sync_sheets = AsyncMock()
        monkeypatch.setattr(migration_module, '_migrate_ticket_db', migrate_db)
        monkeypatch.setattr(
            migration_module, '_sync_gspread_migration', sync_sheets)

        result = await migration_module.execute_ticket_migration(
            update,
            context,
            source_ticket,
            5,
            1000,
            reserve_user_data={},
            send_status=send_status,
        )

        assert result is None
        send_status.assert_awaited_once_with('Билет уже перенесён')
        migrate_db.assert_not_awaited()
        sync_sheets.assert_not_awaited()

    asyncio.run(run())


def test_custom_transfer_progress_updates_one_message(monkeypatch):
    migration_module = importlib.import_module('handlers.reserve_admin_hl')

    async def run():
        status_message = MagicMock()
        status_message.edit_text = AsyncMock(return_value=status_message)
        update = MagicMock()
        update.effective_message.message_thread_id = 77
        update.effective_chat.send_message = AsyncMock(
            return_value=status_message)
        context = MagicMock()
        context.session = MagicMock()
        context.user_data = {'command': 'tickets_admin:migration'}
        source_ticket = MagicMock(status=TicketStatus.CREATED, id=10)
        new_ticket = MagicMock(id=20)

        monkeypatch.setattr(
            migration_module, '_migrate_ticket_db',
            AsyncMock(return_value=new_ticket))

        async def sync_sheets(*args):
            send_status = args[-1]
            await send_status('Обновляю клиентскую базу...')
            await send_status(
                'Обновляю клиентскую базу...\nВозвращаю места...')
            return new_ticket.id

        monkeypatch.setattr(
            migration_module, '_sync_gspread_migration', sync_sheets)

        result = await migration_module.execute_ticket_migration(
            update, context, source_ticket, 5, 3000,
            reserve_user_data={},
        )

        assert result == 20
        update.effective_chat.send_message.assert_awaited_once_with(
            text='Обновляю клиентскую базу...', message_thread_id=77)
        status_message.edit_text.assert_awaited_once_with(
            'Обновляю клиентскую базу...\nВозвращаю места...')

    asyncio.run(run())


@pytest.mark.parametrize('transfer_handler', [
    cb_ticket_selected,
    cb_custom_ticket_params,
])
def test_transfer_completion_opens_new_ticket_without_extra_messages(
    monkeypatch, transfer_handler,
):
    async def run():
        events = []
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

        async def show_ticket(update_arg, context_arg, ticket_id, *, edit=True):
            events.append(('ticket', ticket_id, edit))
            return 'TICKET_CARD'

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
        assert events == [('ticket', 20, False)]
        update.effective_chat.send_message.assert_not_awaited()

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


def test_transfer_completion_continues_after_ticket_card_delivery_failure(
    monkeypatch, caplog,
):
    async def run():
        events = []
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

        async def show_ticket(*args, **kwargs):
            events.append('ticket')
            raise RuntimeError('ticket card delivery failed')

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

        assert events == ['ticket']
        update.effective_chat.send_message.assert_not_awaited()
        assert 'ticket card delivery failed' in caplog.text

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
        assert events == ['ticket']
        update.effective_chat.send_message.assert_not_awaited()

    asyncio.run(run())