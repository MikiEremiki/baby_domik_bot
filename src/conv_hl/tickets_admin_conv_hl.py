"""Conversation handler for /tickets_admin — админское меню управления билетом."""
from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from conv_hl import (
    F_text_and_no_command,
    build_conversation_handler,
    cancel_callback_handler,
    common_fallbacks,
    guard_message_handlers,
    handlers_client_data_selection,
    handlers_event_selection,
)
from handlers import reserve_admin_hl, reserve_hl
from handlers.main_hl import back as main_back
from handlers.receipt_hl import receipt_send_callback
from handlers.tickets_admin import (
    BUYER_CARD,
    BUYER_TICKETS,
    INPUT_BASE_TICKET,
    INPUT_EMAIL,
    INPUT_NOTES,
    INPUT_PHONE,
    MENU,
    NOTES_MODE,
    SEARCH_CONTACT_EMAIL,
    SEARCH_CONTACT_PHONE,
    SEARCH_TICKET_ID,
    SEARCH_USER,
    STATUS_PICK,
    TICKET_CARD,
    TICKET_LIST,
    TRANSFER_PICK,
    cb_custom_ticket_params,
    cb_ticket_selected,
    handle_base_ticket_input,
    handle_email_input,
    handle_notes_input,
    handle_phone_input,
    handle_search_contact_email,
    handle_search_contact_phone,
    handle_search_ticket_id,
    handle_search_user,
    show_ticket_card,
    tickets_admin_callback,
)
from handlers.tickets_admin.inputs import enter_tickets_admin
from settings.settings import COMMAND_DICT

tickets_admin_logger = logging.getLogger(__name__)


async def start_ticket_creation(
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
) -> int:
    await update.callback_query.answer()
    return await reserve_admin_hl.event_selection_option(
        update, context, command='tickets_admin:create')


async def _handle_ticket_selection(update, context):
    if context.user_data.get('command') == 'tickets_admin:create':
        return await reserve_admin_hl.start_forma_info(update, context)
    return await cb_ticket_selected(update, context)


async def _handle_custom_ticket_params(update, context):
    if context.user_data.get('command') == 'tickets_admin:create':
        return await reserve_admin_hl.handle_custom_ticket_params(
            update, context)
    return await cb_custom_ticket_params(update, context)


async def _finish_ticket_creation(update, context, handler):
    result = await handler(update, context)
    if (result != ConversationHandler.END
            or context.user_data.get('command') != 'tickets_admin:create'):
        return result

    ticket_ids = context.user_data.get('reserve_user_data', {}).get(
        'ticket_ids', [])
    if not ticket_ids:
        return result
    context.user_data['command'] = 'tickets_admin'
    context.user_data['postfix_for_cancel'] = 'tickets_admin'
    return await show_ticket_card(update, context, ticket_ids[0])


async def _confirm_admin_reserved(update, context):
    return await _finish_ticket_creation(
        update, context, reserve_hl.confirm_admin_reserved)


async def _confirm_admin_without_payment(update, context):
    return await _finish_ticket_creation(
        update, context, reserve_hl.confirm_admin_without_payment)


async def _handle_admin_creation_payment(update, context, handler_name):
    if context.user_data.get('command') != 'tickets_admin:create':
        return ConversationHandler.END
    return await _finish_ticket_creation(
        update, context, getattr(reserve_hl, handler_name))


async def _confirm_admin_go_pay(update, context):
    return await _handle_admin_creation_payment(
        update, context, 'confirm_go_pay')


async def _retry_admin_payment(update, context):
    return await _handle_admin_creation_payment(
        update, context, 'retry_payment')


async def _confirm_admin_payment(update, context):
    return await _handle_admin_creation_payment(
        update, context, 'confirm_payment')


async def _confirm_admin_payment_notification(update, context):
    return await _handle_admin_creation_payment(
        update, context, 'processing_successful_notification')


async def _handle_admin_paid_file(update, context):
    return await _handle_admin_creation_payment(
        update, context, 'forward_photo_or_file')


async def _handle_admin_receipt_file(update, context):
    return await _handle_admin_creation_payment(
        update, context, 'handle_receipt_file')


async def _handle_admin_certificate_file(update, context):
    return await _handle_admin_creation_payment(
        update, context, 'handle_certificate_file')


# ── State machine ───────────────────────────────────────────────────────────

states = {
    MENU: [
        cancel_callback_handler,
        CallbackQueryHandler(start_ticket_creation, pattern='^ta:create$'),
        CallbackQueryHandler(tickets_admin_callback, pattern='^ta:'),
    ],
    SEARCH_USER: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, handle_search_user),
    ],
    SEARCH_TICKET_ID: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, handle_search_ticket_id),
    ],
    SEARCH_CONTACT_PHONE: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, handle_search_contact_phone),
    ],
    SEARCH_CONTACT_EMAIL: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, handle_search_contact_email),
    ],
    TICKET_LIST: [
        cancel_callback_handler,
        CallbackQueryHandler(tickets_admin_callback, pattern='^ta:'),
    ],
    TICKET_CARD: [
        cancel_callback_handler,
        CallbackQueryHandler(tickets_admin_callback, pattern='^ta:'),
        CallbackQueryHandler(receipt_send_callback, pattern='^receipt_send'),
    ],
    STATUS_PICK: [
        cancel_callback_handler,
        CallbackQueryHandler(tickets_admin_callback, pattern='^ta:'),
    ],
    INPUT_EMAIL: [
        cancel_callback_handler,
        CallbackQueryHandler(tickets_admin_callback, pattern='^ta:'),
        MessageHandler(F_text_and_no_command, handle_email_input),
    ],
    INPUT_PHONE: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, handle_phone_input),
    ],
    NOTES_MODE: [
        cancel_callback_handler,
        CallbackQueryHandler(tickets_admin_callback, pattern='^ta:'),
    ],
    INPUT_NOTES: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, handle_notes_input),
    ],
    INPUT_BASE_TICKET: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, handle_base_ticket_input),
    ],
    BUYER_TICKETS: [
        cancel_callback_handler,
    ],
    BUYER_CARD: [
        cancel_callback_handler,
    ],
    # ── Перенос билета — переиспользует общие шаги административного бронирования ──
    # migration_ticket возвращает state=1, далее работают общие обработчики.
    TRANSFER_PICK: [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад'),
    ],
    1: [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад'),
        CallbackQueryHandler(reserve_hl.choice_month, pattern='^params'),
        CallbackQueryHandler(reserve_admin_hl.enter_event_id, pattern='^id'),
    ],
    2: [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад'),
        MessageHandler(F_text_and_no_command,
                       reserve_admin_hl.choice_option_of_reserve),
    ],
    'TICKET': [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад'),
        CallbackQueryHandler(_handle_ticket_selection, pattern='^TICKET'),
    ],
    'CUSTOM_TICKET_PARAMS': [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад'),
        MessageHandler(F_text_and_no_command, _handle_custom_ticket_params),
    ],
    'EMAIL': [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад-TICKET'),
        CallbackQueryHandler(reserve_admin_hl.email_confirm,
                             pattern=r'.*email_confirm'),
        MessageHandler(F_text_and_no_command,
                       reserve_admin_hl.get_email_admin),
    ],
    'CONFIRM_RESERVATION': [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад-CHILDREN'),
        CallbackQueryHandler(_confirm_admin_go_pay, pattern='^PAY$'),
        CallbackQueryHandler(_retry_admin_payment, pattern='^retry_payment$'),
        CallbackQueryHandler(_confirm_admin_reserved,
                             pattern='^RESERVE_WITHOUT_PAY$'),
        CallbackQueryHandler(_confirm_admin_without_payment,
                             pattern='^CONFIRM_WITHOUT_PAY$'),
        CallbackQueryHandler(reserve_hl.reset_promo, pattern='^RESET_PROMO$'),
        CallbackQueryHandler(reserve_hl.ask_promo_code, pattern='^PROMO$'),
        CallbackQueryHandler(reserve_hl.apply_option_promo,
                             pattern='^PROMO_OPTION'),
    ],
    'PROMOCODE_INPUT': [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад-CONFIRM_RESERVATION'),
        MessageHandler(
            F_text_and_no_command, reserve_hl.handle_promo_code_input),
    ],
    'PAID': [
        cancel_callback_handler,
        CallbackQueryHandler(
            _confirm_admin_payment, pattern='^confirm_payment$'),
        CallbackQueryHandler(
            _confirm_admin_payment_notification, pattern='Next'),
        MessageHandler(
            filters.PHOTO | filters.Document.ALL, _handle_admin_paid_file),
    ],
    'WAIT_RECEIPT': [
        cancel_callback_handler,
        MessageHandler(
            filters.PHOTO | filters.Document.ALL,
            _handle_admin_receipt_file),
    ],
    'WAIT_DOCUMENT': [
        cancel_callback_handler,
        MessageHandler(
            filters.PHOTO | filters.Document.ALL,
            _handle_admin_certificate_file),
    ],
}

# Включаем общие состояния выбора события (MONTH → SHOW → DATE → PLACE → TIME)
# для пути "по параметрам" при переносе
for key in handlers_event_selection:
    if key not in states:
        states[key] = handlers_event_selection[key]
        # Добавляем кнопку Назад для tickets_admin
        states[key].append(CallbackQueryHandler(main_back, pattern='^Назад'))

for key, state_handlers in handlers_client_data_selection.items():
    states[key] = state_handlers.copy()

# Кнопка «Назад» в tickets_admin
for state_handlers in states.values():
    state_handlers.append(CallbackQueryHandler(main_back, pattern='^Назад'))

states = guard_message_handlers(
    states,
    {
        SEARCH_USER: ('tickets_admin',),
        SEARCH_TICKET_ID: ('tickets_admin',),
        SEARCH_CONTACT_PHONE: ('tickets_admin',),
        SEARCH_CONTACT_EMAIL: ('tickets_admin',),
        INPUT_EMAIL: ('tickets_admin',),
        INPUT_PHONE: ('tickets_admin',),
        INPUT_NOTES: ('tickets_admin',),
        INPUT_BASE_TICKET: ('tickets_admin',),
        2: ('tickets_admin:create', 'tickets_admin:migration'),
        'CUSTOM_TICKET_PARAMS': (
            'tickets_admin:create', 'tickets_admin:migration'),
        'EMAIL': ('tickets_admin:create',),
        'FORMA': ('tickets_admin:create', 'tickets_admin:migration'),
        'PHONE': ('tickets_admin:create', 'tickets_admin:migration'),
        'CHILDREN': ('tickets_admin:create', 'tickets_admin:migration'),
        'PROMOCODE_INPUT': ('tickets_admin:create',),
    },
)


tickets_admin_conv_hl = build_conversation_handler(
    entry_points=[
        CommandHandler(COMMAND_DICT['TICKETS_ADMIN'][0], enter_tickets_admin),
    ],
    states=states,
    fallbacks=common_fallbacks,
    name='tickets_admin',
    persistent=True,
    allow_reentry=True,
)
