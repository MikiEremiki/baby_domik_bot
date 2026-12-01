from __future__ import annotations

import logging

from sulguk import transform_html
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes, ConversationHandler

from db import db_postgres
from handlers.reserve_admin_hl import execute_ticket_migration
from utilities.utl_func import clean_context_on_end_handler
from utilities.utl_kbd import add_btn_back_and_cancel
from utilities.utl_ticket import (
    apply_custom_ticket_to_reserve,
    parse_and_create_custom_ticket,
)

transfer_logger = logging.getLogger("bot.tickets_admin.transfer")


async def handle_custom_migration_params(
    update: Update, context: ContextTypes.DEFAULT_TYPE
):
    """Обработка индивидуального переноса: админ вводит дети взрослые стоимость."""
    text_input = update.effective_message.text.strip()
    custom_ticket, error_text = await parse_and_create_custom_ticket(
        context, text_input
    )
    if custom_ticket is None:
        keyboard = [
            add_btn_back_and_cancel(
                postfix_for_cancel=context.user_data["postfix_for_cancel"] + "|",
                postfix_for_back="TICKET",
                add_back_btn=True,
            )
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        res_text = transform_html(error_text)
        await update.effective_chat.send_message(
            text=res_text.text,
            entities=res_text.entities,
            parse_mode=None,
            reply_markup=reply_markup,
        )
        return "CUSTOM_TICKET_PARAMS"

    cost = int(text_input.split()[2])
    apply_custom_ticket_to_reserve(context, custom_ticket, cost)

    # Execute migration with custom ticket
    original_ticket_id = context.user_data["reserve_admin_data"]["ticket_id"]
    original_ticket = await db_postgres.get_ticket(context.session, original_ticket_id)

    new_ticket_id = await execute_ticket_migration(
        update,
        context,
        original_ticket,
        custom_ticket.base_ticket_id,
        cost,
        reserve_user_data=context.user_data["reserve_user_data"],
    )

    if new_ticket_id is None:
        await clean_context_on_end_handler(transfer_logger, context)
        return ConversationHandler.END

    reserve_user_data = context.user_data["reserve_user_data"]
    reserve_user_data["ticket_ids"] = [new_ticket_id]
    if context.user_data.get("command") != "tickets_admin:migration":
        await update.effective_chat.send_message(text="Билет успешно перенесен.")
    await clean_context_on_end_handler(transfer_logger, context)
    return ConversationHandler.END


__all__ = ("handle_custom_migration_params",)


# Reusable callback only; no standalone ConversationHandler is registered.
