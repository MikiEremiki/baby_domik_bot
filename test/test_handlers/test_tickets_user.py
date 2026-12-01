import asyncio
from unittest.mock import AsyncMock, MagicMock

from telegram import CallbackQuery, Update

from conv_hl.tickets_conv_hl import tickets_conv_hl
from handlers import tickets_user


def test_show_tickets_resets_stale_reserve_command_on_entry(monkeypatch):
    async def run():
        update = MagicMock()
        update.callback_query = None
        update.effective_message.text = '/tickets'
        update.effective_user.id = 123
        update.effective_chat.id = 123
        update.effective_chat.send_action = AsyncMock()

        context = MagicMock()
        context.user_data = {
            'command': 'reserve',
            'reserve_user_data': {'stale_booking': True},
        }
        context.session = MagicMock()
        context.config.bot.developer_chat_id = 456

        monkeypatch.setattr(
            tickets_user.db_postgres,
            'get_user',
            AsyncMock(return_value=None),
        )
        monkeypatch.setattr(
            tickets_user,
            '_filter_tickets',
            AsyncMock(return_value=[]),
        )
        show_empty_list = AsyncMock(return_value=tickets_user.TICKETS_MENU)
        monkeypatch.setattr(tickets_user, '_show_empty_tickets_list', show_empty_list)

        result = await tickets_user.show_tickets(update, context)

        assert result == tickets_user.TICKETS_MENU
        assert context.user_data['command'] == 'tickets'
        show_empty_list.assert_awaited_once_with(update, context, 'tickets', True)

    asyncio.run(run())


def test_tickets_back_callback_is_handled_in_menu_state():
    update = MagicMock(spec=Update)
    query = MagicMock(spec=CallbackQuery)
    query.data = 'Назад-TICKETS_MENU'
    update.callback_query = query

    handlers = tickets_conv_hl.states[tickets_user.TICKETS_MENU]

    assert any(handler.check_update(update) for handler in handlers)