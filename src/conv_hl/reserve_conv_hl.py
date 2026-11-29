from telegram.ext import (
    CommandHandler, MessageHandler, CallbackQueryHandler,
    filters,
)
from telegram.ext.filters import Text

from handlers import reserve_hl, reserve_admin_hl, main_hl, offer_hl, ticket_hl
from conv_hl import (
    build_conversation_handler, handlers_event_selection,
    handlers_client_data_selection,
    cancel_callback_handler, back_callback_handler,
    F_text_and_no_command, common_fallbacks, guard_message_handlers,
)
from settings.settings import COMMAND_DICT


async def _handle_ticket_selection(update, context):
    if context.user_data.get('command') == 'reserve_admin':
        return await reserve_admin_hl.start_forma_info(update, context)
    return await ticket_hl.get_ticket(update, context)


async def _handle_email_confirmation(update, context):
    if context.user_data.get('command') == 'reserve_admin':
        return await reserve_admin_hl.email_confirm(update, context)
    return await reserve_hl.get_email(update, context)


async def _handle_email_input(update, context):
    if context.user_data.get('command') == 'reserve_admin':
        return await reserve_admin_hl.get_email_admin(update, context)
    return await reserve_hl.get_email(update, context)


async def _handle_retry_payment(update, context):
    if context.user_data.get('command') != 'reserve_admin':
        return await reserve_hl.retry_payment(update, context)


states = {
    1: [
        cancel_callback_handler,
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
        CallbackQueryHandler(main_hl.back, pattern='^Назад-TIME'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-PLACE'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-DATE'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-SHOW'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-MONTH'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-MODE'),
        CallbackQueryHandler(main_hl.back, pattern='^Назад-REP_GROUP'),
        back_callback_handler,
        CallbackQueryHandler(_handle_ticket_selection, pattern='^TICKET'),
        CallbackQueryHandler(reserve_hl.write_list_of_waiting, pattern=r'^CHOOSING\|WAIT'),
    ],
    'OFFER': [
        cancel_callback_handler,
        CallbackQueryHandler(main_hl.back, pattern='^Назад-TICKET'),
        MessageHandler(Text(('Принимаю',)), offer_hl.get_agreement),
    ],
    'EMAIL': [
        cancel_callback_handler,
        CallbackQueryHandler(main_hl.back, pattern='^Назад-TICKET'),
        back_callback_handler,
        CallbackQueryHandler(_handle_email_confirmation, pattern=r'.*email_confirm'),
        MessageHandler(F_text_and_no_command, _handle_email_input),
    ],
    'CUSTOM_TICKET_PARAMS': [
        cancel_callback_handler,
        CallbackQueryHandler(main_hl.back, pattern='^Назад-TICKET'),
        MessageHandler(F_text_and_no_command,
                       reserve_admin_hl.handle_custom_ticket_params),
    ],
    'PAID': [
        cancel_callback_handler,
        CallbackQueryHandler(reserve_hl.confirm_payment, pattern='^confirm_payment$'),
        CallbackQueryHandler(reserve_hl.processing_successful_notification, pattern='Next'),
        MessageHandler(
            filters.PHOTO | filters.Document.ALL,
            reserve_hl.forward_photo_or_file
        ),
    ],
    'WAIT_RECEIPT': [
        cancel_callback_handler,
        MessageHandler(
            filters.PHOTO | filters.Document.ALL,
            reserve_hl.handle_receipt_file
        ),
    ],
    'WAIT_DOCUMENT': [
        cancel_callback_handler,
        MessageHandler(
            filters.PHOTO | filters.Document.ALL,
            reserve_hl.handle_certificate_file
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
        CallbackQueryHandler(reserve_hl.confirm_go_pay, pattern='^PAY$'),
        CallbackQueryHandler(_handle_retry_payment, pattern='^retry_payment$'),
        CallbackQueryHandler(reserve_hl.confirm_admin_reserved, pattern='^RESERVE_WITHOUT_PAY$'),
        CallbackQueryHandler(reserve_hl.confirm_admin_without_payment, pattern='^CONFIRM_WITHOUT_PAY$'),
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

for key in handlers_event_selection.keys():
    states[key] = handlers_event_selection[key]
for key in handlers_client_data_selection.keys():
    states[key] = handlers_client_data_selection[key]

states = guard_message_handlers(
    states,
    {
        2: ('reserve_admin',),
        'EMAIL': ('reserve', 'studio', 'reserve_admin'),
        'CUSTOM_TICKET_PARAMS': ('reserve_admin',),
        'EVENT_BY_ID': ('reserve', 'studio', 'list', 'reserve_admin'),
        'PHONE_FOR_WAITING': ('reserve', 'studio'),
        'PROMOCODE_INPUT': ('reserve', 'studio'),
        'FORMA': ('reserve', 'studio', 'reserve_admin'),
        'PHONE': ('reserve', 'studio', 'reserve_admin'),
        'CHILDREN': ('reserve', 'studio', 'reserve_admin'),
    },
    allow_unrecognized_states={'EMAIL'},
)


reserve_conv_hl = build_conversation_handler(
    entry_points=[
        CommandHandler(COMMAND_DICT['RESERVE'][0], reserve_hl.choice_mode),
        CommandHandler(COMMAND_DICT['RESERVE_ADMIN'][0],
                       reserve_admin_hl.event_selection_option),
        CommandHandler(COMMAND_DICT['LIST'][0], reserve_hl.choice_list_mode),
        CallbackQueryHandler(reserve_hl.processing_successful_notification, pattern='Next'),
    ],
    states=states,
    fallbacks=common_fallbacks,
    name='reserve',
    persistent=True,
    allow_reentry=True,
    per_message=False,
)
