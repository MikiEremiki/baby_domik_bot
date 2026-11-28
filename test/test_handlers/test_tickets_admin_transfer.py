import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from handlers.tickets_admin.constants import MENU
from handlers.tickets_admin.transfer import cb_transfer_back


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