import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram.ext import ConversationHandler

from handlers.reserve import input as reserve_input


def _make_message():
    message = MagicMock()
    message.message_id = 42
    message.delete = AsyncMock()
    message.edit_text = AsyncMock(return_value=message)
    return message


def _make_update(callback_data=None):
    update = MagicMock()
    update.callback_query = None
    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        update.callback_query = query

    update.effective_user.id = 456
    update.effective_chat.id = 123
    update.effective_chat.send_message = AsyncMock(
        side_effect=lambda *args, **kwargs: _make_message()
    )
    update.effective_chat.send_action = AsyncMock()
    update.effective_message.text = "buyer@example.com"
    update.effective_message.entities = []
    return update


def _make_context(command):
    context = MagicMock()
    context.session = MagicMock()
    context.session.refresh = AsyncMock()
    context.user_data = {
        "command": command,
        "STATE": "EMAIL",
        "common_data": {},
        "reserve_user_data": {
            "message_id": 9,
            "chose_base_ticket_id": 1,
            "chose_price": 100,
            "text_select_event": "Мероприятие",
            "choose_schedule_event_id": 2,
        },
    }
    context.bot.edit_message_reply_markup = AsyncMock()
    return context


def _mock_email_flow_dependencies(monkeypatch):
    ticket = MagicMock(name="base_ticket")
    ticket.name = "Билет"
    schedule_event = MagicMock(
        theater_event_id=3,
        type_event_id=4,
    )
    type_event = MagicMock(name="type_event")
    brief_message = MagicMock(message_id=55)

    update_user = AsyncMock()
    monkeypatch.setattr(reserve_input.db_postgres, "update_user", update_user)
    monkeypatch.setattr(
        reserve_input.db_postgres,
        "get_base_ticket",
        AsyncMock(return_value=ticket),
    )
    monkeypatch.setattr(
        reserve_input.db_postgres,
        "get_schedule_event",
        AsyncMock(return_value=schedule_event),
    )
    monkeypatch.setattr(
        reserve_input.db_postgres,
        "get_theater_event",
        AsyncMock(return_value=MagicMock()),
    )
    monkeypatch.setattr(
        reserve_input.db_postgres,
        "get_type_event",
        AsyncMock(return_value=type_event),
    )
    check_seats = MagicMock(return_value=True)
    monkeypatch.setattr(
        reserve_input, "check_available_ticket_by_free_seat", check_seats
    )
    monkeypatch.setattr(
        reserve_input,
        "send_breaf_message",
        AsyncMock(return_value=brief_message),
    )
    return update_user, check_seats, ticket, schedule_event, type_event


@pytest.mark.parametrize(
    ("command", "only_child"),
    [("reserve", False), ("studio", True)],
)
@pytest.mark.parametrize("use_callback", [False, True])
def test_get_email_supports_public_modes_for_message_and_confirmation(
    monkeypatch, command, only_child, use_callback
):
    async def run():
        callback_data = (
            "intent|email_confirm|buyer@example.com" if use_callback else None
        )
        update = _make_update(callback_data)
        context = _make_context(command)
        dependencies = _mock_email_flow_dependencies(monkeypatch)
        update_user, check_seats, ticket, schedule_event, type_event = dependencies

        result = await reserve_input.get_email(update, context)

        assert result == "FORMA"
        check_seats.assert_called_once_with(
            schedule_event, type_event, ticket, only_child
        )
        assert context.user_data["reserve_user_data"]["buyer_email"] == (
            "buyer@example.com"
        )
        if use_callback:
            update.callback_query.answer.assert_awaited_once()
            update_user.assert_not_awaited()
        else:
            update_user.assert_awaited_once_with(
                session=context.session,
                user_id=update.effective_user.id,
                email="buyer@example.com",
            )

    asyncio.run(run())


@pytest.mark.parametrize(
    ("command", "include_command"),
    [(None, True), ("unsupported_workflow", True), (None, False)],
    ids=["none", "unknown", "missing"],
)
def test_get_email_fails_closed_for_missing_or_unknown_mode(
    monkeypatch, command, include_command
):
    async def run():
        update = _make_update()
        context = _make_context(command)
        if not include_command:
            context.user_data.pop("command")
        _mock_email_flow_dependencies(monkeypatch)
        monkeypatch.setattr(
            reserve_input,
            "transform_html",
            lambda text: MagicMock(text="formatted", entities=[]),
        )
        database_calls = {}
        for name in (
            "get_email",
            "update_user",
            "get_base_ticket",
            "get_schedule_event",
            "get_theater_event",
            "get_type_event",
        ):
            mock = AsyncMock()
            monkeypatch.setattr(reserve_input.db_postgres, name, mock)
            database_calls[name] = mock

        result = await reserve_input.get_email(update, context)

        assert result == ConversationHandler.END
        assert len(update.effective_chat.send_message.await_args_list) == 1
        sent_text = update.effective_chat.send_message.await_args.args[0]
        assert "режим" in sent_text.lower()
        assert context.user_data == {}
        for mock in database_calls.values():
            mock.assert_not_awaited()
        update.effective_chat.send_action.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize(
    "command",
    ["tickets_admin", "tickets_admin:create", "tickets_admin:migration"],
)
def test_get_email_ends_foreign_workflow_without_cleanup_or_side_effects(command):
    async def run():
        update = _make_update("intent|email_confirm|buyer@example.com")
        context = _make_context(command)
        context.user_data = {"command": command, "STATE": "EMAIL"}
        original_user_data = context.user_data.copy()

        result = await reserve_input.get_email(update, context)

        assert result == ConversationHandler.END
        assert context.user_data == original_user_data
        update.effective_chat.send_message.assert_not_awaited()
        context.bot.edit_message_reply_markup.assert_not_awaited()

    asyncio.run(run())
