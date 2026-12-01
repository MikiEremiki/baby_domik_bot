from telegram.ext import (
    CallbackQueryHandler, MessageHandler,
    filters,
)

from handlers import event_materials_hl
from conv_hl import (
    build_conversation_handler, common_fallbacks,
)


event_materials_conv_hl = build_conversation_handler(
    entry_points=[
        CallbackQueryHandler(
            event_materials_hl.add_material_start,
            pattern=r'^event_materials_add_(\d+)$'
        ),
        CallbackQueryHandler(
            event_materials_hl.edit_materials_footer_start,
            pattern=r'^event_materials_footer_edit_(\d+)$',
        ),
        CallbackQueryHandler(
            event_materials_hl.clear_materials_footer,
            pattern=r'^event_materials_footer_clear_(\d+)$',
        ),
    ],
    states={
        event_materials_hl.PHOTO: [
            CallbackQueryHandler(
                event_materials_hl.back_to_materials_list,
                pattern=r'^event_materials_list_(\d+)$',
            ),
            CallbackQueryHandler(event_materials_hl.cancel_material_upload, r'^Отменить'),
            MessageHandler(filters.PHOTO, event_materials_hl.receive_photo),
        ],
        event_materials_hl.TITLE: [
            CallbackQueryHandler(
                event_materials_hl.back_to_materials_list,
                pattern=r'^event_materials_list_(\d+)$',
            ),
            CallbackQueryHandler(event_materials_hl.cancel_material_upload, r'^Отменить'),
            MessageHandler(filters.TEXT, event_materials_hl.receive_title),
        ],
        event_materials_hl.DESCRIPTION: [
            CallbackQueryHandler(
                event_materials_hl.back_to_materials_list,
                pattern=r'^event_materials_list_(\d+)$',
            ),
            CallbackQueryHandler(event_materials_hl.cancel_material_upload, r'^Отменить'),
            MessageHandler(filters.TEXT, event_materials_hl.receive_description),
        ],
        event_materials_hl.FOOTER_TEXT: [
            CallbackQueryHandler(
                event_materials_hl.back_to_materials_list,
                pattern=r'^event_materials_list_(\d+)$',
            ),
            CallbackQueryHandler(event_materials_hl.cancel_material_upload, r'^Отменить'),
            MessageHandler(
                filters.TEXT & ~filters.COMMAND,
                event_materials_hl.receive_materials_footer_text,
            ),
        ],
    },
    fallbacks=common_fallbacks,
    name='event_materials',
    persistent=True,
    allow_reentry=True,
)
