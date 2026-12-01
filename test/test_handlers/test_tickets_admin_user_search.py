from unittest.mock import AsyncMock, MagicMock

import pytest

from handlers.tickets_admin.callbacks import cb_search_user
from handlers.tickets_admin.constants import SEARCH_USER
from handlers.tickets_admin.inputs import handle_search_user


@pytest.mark.asyncio
async def test_cb_search_user_saves_prompt_message_id():
    query = MagicMock()
    query.message.message_id = 321
    query.edit_message_text = AsyncMock()
    context = MagicMock()
    context.user_data = {'tickets_admin': {}}

    result = await cb_search_user(query, context)

    assert result == SEARCH_USER
    assert (
        context.user_data['tickets_admin']['search_user_prompt_message_id']
        == 321
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ('user_input', 'expected_query'),
    [
        ('12345', 12345),
        ('@MiKiEremiki', 'mikieremiki'),
    ],
)
async def test_handle_search_user_removes_prompt_keyboard_and_normalizes_input(
        user_input, expected_query):
    update = MagicMock()
    update.effective_message.text = user_input
    update.effective_chat.id = 456
    update.effective_chat.send_message = AsyncMock()
    update.effective_chat.send_message.return_value.message_id = 654
    context = MagicMock()
    context.user_data = {
        'tickets_admin': {'search_user_prompt_message_id': 321},
    }
    context.bot.edit_message_reply_markup = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    context.session.execute = AsyncMock(return_value=result)

    state = await handle_search_user(update, context)

    assert state == SEARCH_USER
    statement = context.session.execute.await_args.args[0]
    assert expected_query in statement.compile().params.values()
    if isinstance(expected_query, str):
        assert 'lower(users.username)' in str(statement).lower()
    context.bot.edit_message_reply_markup.assert_awaited_once_with(
        chat_id=456,
        message_id=321,
        reply_markup=None,
    )
    assert (
        context.user_data['tickets_admin']['search_user_prompt_message_id']
        == 654
    )