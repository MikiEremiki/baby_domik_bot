from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)
from telegram.ext.filters import Text

from conv_hl import (
    F_text_and_no_command,
    back_callback_handler,
    build_conversation_handler,
    cancel_callback_handler,
    common_fallbacks,
    guard_message_handlers,
    handlers_client_data_selection,
    handlers_event_selection,
)
from handlers import main_hl, offer_hl, reserve_hl, ticket_hl
from handlers.reserve.input import recover_payment_email
from handlers.sub_hl import (
    PAYMENT_EMAIL_RECOVERY_KEY,
    resume_payment_email_recovery,
)
from settings.settings import COMMAND_DICT


async def _confirm_go_pay(update, context):
    if context.user_data.get(PAYMENT_EMAIL_RECOVERY_KEY):
        await update.callback_query.answer()
        return await resume_payment_email_recovery(update, context)

    command = context.user_data.get('command', '')
    if isinstance(command, str) and command.startswith('tickets_admin'):
        return ConversationHandler.END
    return await reserve_hl.confirm_go_pay(update, context)


def _guard_admin_payment_handler(handler_name):
    async def guarded_handler(update, context):
        command = context.user_data.get('command', '')
        if isinstance(command, str) and command.startswith('tickets_admin'):
            return ConversationHandler.END
        return await getattr(reserve_hl, handler_name)(update, context)

    return guarded_handler


async def _email_input(update, context):
    if context.user_data.get(PAYMENT_EMAIL_RECOVERY_KEY):
        return await recover_payment_email(update, context)
    return await reserve_hl.get_email(update, context)


async def _email_back(update, context):
    return await main_hl.back(update, context)


states = {
    'TICKET': [
        cancel_callback_handler,
        CallbackQueryHandler(main_hl.back, pattern='^Назад-TIME'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-PLACE'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-DATE'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-SHOW'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-MONTH'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-MODE'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-REP_GROUP'),
        back_callback_handler,
        CallbackQueryHandler(ticket_hl.get_ticket, pattern='^TICKET'),
        CallbackQueryHandler(reserve_hl.write_list_of_waiting, pattern=r'^CHOOSING\|WAIT'),
    ],
    'OFFER': [
        cancel_callback_handler,
        CallbackQueryHandler(main_hl.back, pattern='^Назад-TICKET'),
        MessageHandler(Text(('Принимаю',)), offer_hl.get_agreement),
    ],
    'EMAIL': [
        cancel_callback_handler,
        CallbackQueryHandler(_email_back, pattern='^Назад-TICKET'),
        CallbackQueryHandler(
            _email_back, pattern='^Назад-CONFIRM_RESERVATION'),
        back_callback_handler,
        CallbackQueryHandler(_email_input, pattern=r'.*email_confirm'),
        MessageHandler(F_text_and_no_command, _email_input),
    ],
    'PAID': [
        cancel_callback_handler,
        CallbackQueryHandler(
            _guard_admin_payment_handler('confirm_payment'),
            pattern='^confirm_payment$'),
        CallbackQueryHandler(
            _guard_admin_payment_handler('processing_successful_notification'),
            pattern='Next'),
        MessageHandler(
            filters.PHOTO | filters.Document.ALL,
            _guard_admin_payment_handler('forward_photo_or_file')
        ),
    ],
    'WAIT_RECEIPT': [
        cancel_callback_handler,
        MessageHandler(
            filters.PHOTO | filters.Document.ALL,
            _guard_admin_payment_handler('handle_receipt_file')
        ),
    ],
    'WAIT_DOCUMENT': [
        cancel_callback_handler,
        MessageHandler(
            filters.PHOTO | filters.Document.ALL,
            _guard_admin_payment_handler('handle_certificate_file')
        ),
    ],
    'LIST_MODE': [
        cancel_callback_handler,
        back_callback_handler,
        CallbackQueryHandler(reserve_hl.choice_month, pattern=r'^LIST_MODE\|DATE'),
        CallbackQueryHandler(reserve_hl.choice_show_by_repertoire, pattern=r'^LIST_MODE\|REPERTOIRE'),
        CallbackQueryHandler(reserve_hl.choice_event_by_id, pattern=r'^LIST_MODE\|EVENT_BY_ID'),
    ],
    'LIST': [
        cancel_callback_handler,
        back_callback_handler,
        CallbackQueryHandler(reserve_hl.send_clients_data, pattern='^LIST'),
    ],
    'EVENT_BY_ID': [
        cancel_callback_handler,
        back_callback_handler,
        CallbackQueryHandler(reserve_hl.choice_event_by_id, pattern='^EVENT_BY_ID'),
        CallbackQueryHandler(reserve_hl.choice_event_by_id, pattern='^EVENT_BY_ID_PAGE'),
        CallbackQueryHandler(reserve_hl.send_clients_data, pattern='^LIST'),
        MessageHandler(F_text_and_no_command, reserve_hl.handle_date_range_input),
    ],
    'CHOOSING': [
        cancel_callback_handler,
        CallbackQueryHandler(main_hl.back, pattern='^Назад-TIME'),
        CallbackQueryHandler(reserve_hl.choice_mode, pattern=r'^CHOOSING\|OTHER_TIME'),
        CallbackQueryHandler(reserve_hl.write_list_of_waiting, pattern=r'^CHOOSING\|WAIT'),
    ],
    'MODE': [
        cancel_callback_handler,
        CallbackQueryHandler(reserve_hl.choice_month, pattern=r'^MODE\|DATE'),
        CallbackQueryHandler(reserve_hl.choice_show_by_repertoire, pattern=r'^MODE\|REPERTOIRE'),
    ],
    'REP_GROUP': [
        cancel_callback_handler,
        CallbackQueryHandler(main_hl.back, pattern=r'^Назад-MODE'),
        CallbackQueryHandler(main_hl.back, pattern=r'^Назад-LIST_MODE'),
        CallbackQueryHandler(reserve_hl.choice_show_by_repertoire, pattern=r'^REP_GROUP'),
    ],
    'PHONE_FOR_WAITING': [
        cancel_callback_handler,
        CallbackQueryHandler(main_hl.back, pattern=r'^Назад-TICKET'),
        CallbackQueryHandler(reserve_hl.phone_confirm, pattern=r'.*phone_confirm'),
        MessageHandler(F_text_and_no_command, reserve_hl.get_phone_for_waiting),
    ],
    'CONFIRM_RESERVATION': [
        cancel_callback_handler,
        CallbackQueryHandler(main_hl.back, pattern='^Назад-CHILDREN'),
        CallbackQueryHandler(_confirm_go_pay, pattern='^PAY$'),
        CallbackQueryHandler(
            _guard_admin_payment_handler('retry_payment'),
            pattern='^retry_payment$'),
        CallbackQueryHandler(reserve_hl.reset_promo, pattern='^RESET_PROMO$'),
        CallbackQueryHandler(reserve_hl.ask_promo_code, pattern='^PROMO$'),
        CallbackQueryHandler(reserve_hl.apply_option_promo, pattern='^PROMO_OPTION'),
    ],
    'PROMOCODE_INPUT': [
        cancel_callback_handler,
        CallbackQueryHandler(main_hl.back, pattern='^Назад-CONFIRM_RESERVATION'),
        MessageHandler(F_text_and_no_command, reserve_hl.handle_promo_code_input),
    ],
}

for key in handlers_event_selection:
    states[key] = handlers_event_selection[key]
for key in handlers_client_data_selection:
    states[key] = handlers_client_data_selection[key]

states = guard_message_handlers(
    states,
    {
        'EMAIL': ('reserve', 'studio'),
        'EVENT_BY_ID': ('reserve', 'studio', 'list'),
        'PHONE_FOR_WAITING': ('reserve', 'studio'),
        'PROMOCODE_INPUT': ('reserve', 'studio'),
        'FORMA': ('reserve', 'studio'),
        'PHONE': ('reserve', 'studio'),
        'CHILDREN': ('reserve', 'studio'),
    },
    allow_unrecognized_states={'EMAIL'},
)


reserve_conv_hl = build_conversation_handler(
    entry_points=[
        CommandHandler(COMMAND_DICT['RESERVE'][0], reserve_hl.choice_mode),
        CommandHandler(COMMAND_DICT['LIST'][0], reserve_hl.choice_list_mode),
        CallbackQueryHandler(
            _guard_admin_payment_handler('processing_successful_notification'),
            pattern='Next'),
    ],
    states=states,
    fallbacks=common_fallbacks,
    name='reserve',
    persistent=True,
    allow_reentry=True,
    per_message=False,
)
