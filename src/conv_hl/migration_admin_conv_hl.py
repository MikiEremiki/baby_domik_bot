from __future__ import annotations

import logging

from sulguk import transform_html
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
)

from conv_hl import (
    F_text_and_no_command,
    build_conversation_handler,
    back_callback_handler,
    cancel_callback_handler,
    common_fallbacks,
    handlers_client_data_selection,
    handlers_event_selection,
    guard_message_handlers,
)
from db import db_postgres
from handlers import migration_admin_hl, reserve_admin_hl, reserve_hl
from handlers.reserve_admin_hl import execute_ticket_migration
from settings.settings import COMMAND_DICT
from utilities.utl_func import clean_context_on_end_handler
from utilities.utl_kbd import add_btn_back_and_cancel
from utilities.utl_ticket import (
    apply_custom_ticket_to_reserve,
    parse_and_create_custom_ticket,
)

migration_admin_conv_logger = logging.getLogger('bot.migration_admin_conv')


async def handle_custom_migration_params(
        update: Update,
        context: ContextTypes.DEFAULT_TYPE
):
    """Обработка индивидуального переноса: админ вводит дети взрослые стоимость."""
    text_input = update.effective_message.text.strip()
    custom_ticket, error_text = await parse_and_create_custom_ticket(context, text_input)
    if custom_ticket is None:
        keyboard = [
            add_btn_back_and_cancel(
                postfix_for_cancel=context.user_data['postfix_for_cancel'] + '|',
                postfix_for_back='TICKET',
                add_back_btn=True
            )
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        res_text = transform_html(error_text)
        await update.effective_chat.send_message(
            text=res_text.text,
            entities=res_text.entities,
            parse_mode=None,
            reply_markup=reply_markup
        )
        return 'CUSTOM_TICKET_PARAMS'

    cost = int(text_input.split()[2])
    apply_custom_ticket_to_reserve(context, custom_ticket, cost)

    # Execute migration with custom ticket
    original_ticket_id = context.user_data['reserve_admin_data']['ticket_id']
    original_ticket = await db_postgres.get_ticket(context.session, original_ticket_id)

    new_ticket_id = await execute_ticket_migration(
        update, context, original_ticket,
        custom_ticket.base_ticket_id, cost,
        reserve_user_data=context.user_data['reserve_user_data'],
    )

    if new_ticket_id is None:
        await clean_context_on_end_handler(migration_admin_conv_logger, context)
        return ConversationHandler.END

    reserve_user_data = context.user_data['reserve_user_data']
    reserve_user_data['ticket_ids'] = [new_ticket_id]
    if context.user_data.get('command') != 'tickets_admin:migration':
        await update.effective_chat.send_message(text='Билет успешно перенесен.')
    await clean_context_on_end_handler(migration_admin_conv_logger, context)
    return ConversationHandler.END


states = {
    0: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command,
                       migration_admin_hl.get_ticket_by_id),
    ],
    1: [
        cancel_callback_handler,
        back_callback_handler,
        CallbackQueryHandler(migration_admin_hl.migration_ticket, pattern='migration'),
        CallbackQueryHandler(reserve_hl.choice_month, pattern='params'),
        CallbackQueryHandler(reserve_admin_hl.enter_event_id, pattern='id'),
    ],
    2: [
        cancel_callback_handler,
        back_callback_handler,
        MessageHandler(F_text_and_no_command,
                       reserve_admin_hl.choice_option_of_reserve),
    ],
    'TICKET': [
        cancel_callback_handler,
        back_callback_handler,
        CallbackQueryHandler(reserve_admin_hl.start_forma_info,
                             pattern='^TICKET'),
    ],
    'CUSTOM_TICKET_PARAMS': [
        cancel_callback_handler,
        back_callback_handler,
        MessageHandler(F_text_and_no_command,
                       handle_custom_migration_params),
    ],
}

for key in handlers_event_selection:
    states[key] = handlers_event_selection[key]
for key in handlers_client_data_selection:
    states[key] = handlers_client_data_selection[key]

states = guard_message_handlers(
    states,
    {
        0: ('migration_admin',),
        2: ('migration_admin',),
        'CUSTOM_TICKET_PARAMS': ('migration_admin',),
        'FORMA': ('migration_admin',),
        'PHONE': ('migration_admin',),
        'CHILDREN': ('migration_admin',),
    },
)


migration_admin_conv_hl = build_conversation_handler(
    entry_points=[
        CommandHandler(COMMAND_DICT['MIGRATION_ADMIN'][0],
                       migration_admin_hl.enter_ticket_id),
    ],
    states=states,
    fallbacks=common_fallbacks,
    name='migration_admin',
    persistent=True,
    allow_reentry=True
)
