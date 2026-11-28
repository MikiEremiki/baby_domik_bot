from telegram.ext import (
    CommandHandler, CallbackQueryHandler, MessageHandler,
)

from conv_hl import (
    build_conversation_handler, F_text_and_no_command, cancel_callback_handler,
    common_fallbacks,
)
from handlers import profile_hl
from handlers.main_hl import back as main_back
from handlers.receipt_hl import receipt_send_callback
from handlers.tickets_user import TICKETS_MENU, tickets_callback


states = {
    profile_hl.MENU: [
        cancel_callback_handler,
        CallbackQueryHandler(profile_hl.select_add_type, pattern='^add_'),
        CallbackQueryHandler(profile_hl.profile_callback, pattern='^profile:'),
    ],
    TICKETS_MENU: [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад'),
        CallbackQueryHandler(tickets_callback, pattern='^tickets:'),
        CallbackQueryHandler(receipt_send_callback, pattern='^receipt_send'),
    ],
    profile_hl.PERSON_MENU: [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад'),
        CallbackQueryHandler(profile_hl.profile_callback, pattern='^profile:'),
    ],
    profile_hl.ADD_ADULT_NAME: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, profile_hl.add_adult_name),
    ],
    profile_hl.ADD_ADULT_PHONE: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, profile_hl.add_adult_phone),
    ],
    profile_hl.ADD_CHILD_NAME: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, profile_hl.add_child_name),
    ],
    profile_hl.ADD_CHILD_AGE: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, profile_hl.add_child_age),
    ],
    profile_hl.EDIT_NAME: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, profile_hl.set_new_name),
    ],
    profile_hl.EDIT_ADULT_PHONE: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, profile_hl.set_new_adult_phone),
    ],
    profile_hl.EDIT_CHILD_AGE: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, profile_hl.set_new_child_age),
    ],
    profile_hl.CONFIRM_DELETE: [
        cancel_callback_handler,
        CallbackQueryHandler(main_back, pattern='^Назад'),
        CallbackQueryHandler(profile_hl.profile_callback, pattern='^profile:'),
    ],
}

profile_conv_hl = build_conversation_handler(
    entry_points=[
        CommandHandler('profile', profile_hl.start_profile),
    ],
    states=states,
    fallbacks=common_fallbacks,
    name='profile',
    persistent=True,
    allow_reentry=True,
)
