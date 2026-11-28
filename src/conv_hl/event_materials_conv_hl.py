from telegram.ext import (
    CallbackQueryHandler, MessageHandler,
    filters,
)

from handlers import event_materials_hl
from conv_hl import (
    build_conversation_handler, cancel_callback_handler, common_fallbacks,
)


event_materials_conv_hl = build_conversation_handler(
    entry_points=[
        CallbackQueryHandler(
            event_materials_hl.add_material_start,
            pattern=r'^event_materials_add_(\d+)$'
        ),
    ],
    states={
        event_materials_hl.PHOTO: [
            cancel_callback_handler,
            MessageHandler(filters.PHOTO, event_materials_hl.receive_photo),
        ],
        event_materials_hl.TITLE: [
            cancel_callback_handler,
            MessageHandler(filters.TEXT, event_materials_hl.receive_title),
        ],
        event_materials_hl.DESCRIPTION: [
            cancel_callback_handler,
            MessageHandler(filters.TEXT, event_materials_hl.receive_description),
        ],
    },
    fallbacks=common_fallbacks,
    name='event_materials',
    persistent=True,
    allow_reentry=True,
)
