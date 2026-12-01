from telegram.ext import (
    CommandHandler, CallbackQueryHandler, MessageHandler,
    filters,
)

from handlers import (
    support_hl, promotion_hl, schedule_hl, place_hl, auto_sending_hl,
    command_mgmt_hl, event_materials_hl,
)
from handlers.sub_hl import (
    update_base_ticket_data, update_theater_event_data,
    update_special_ticket_price, update_schedule_event_data,
    update_custom_made_format_data, update_promotion_data,
    update_place_data
)
from conv_hl import (
    build_conversation_handler, F_text_and_no_command,
    cancel_callback_handler, back_callback_handler,
    common_fallbacks
)
from settings.settings import COMMAND_DICT

# Auto-sending wizard states
AS_NAME = auto_sending_hl.AUTO_SENDING_NAME
AS_TRIGGER = auto_sending_hl.AUTO_SENDING_TRIGGER
AS_THEATER = auto_sending_hl.AUTO_SENDING_THEATER
AS_OFFSET = auto_sending_hl.AUTO_SENDING_OFFSET
AS_WINDOW = auto_sending_hl.AUTO_SENDING_WINDOW
AS_PRECISE = auto_sending_hl.AUTO_SENDING_PRECISE
AS_CHANNELS = auto_sending_hl.AUTO_SENDING_CHANNELS
AS_TEXT = auto_sending_hl.AUTO_SENDING_TEXT
AS_CONFIRM = auto_sending_hl.AUTO_SENDING_CONFIRM
AS_EDIT_FIELD = auto_sending_hl.AUTO_SENDING_EDIT_FIELD
AS_MANUAL_MODE = auto_sending_hl.AUTO_SENDING_MANUAL_MODE
AS_MANUAL_ID = auto_sending_hl.AUTO_SENDING_MANUAL_ID

states = {
    1: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(support_hl.get_updates_option, '^update_data$'),
        CallbackQueryHandler(support_hl.choice_db_settings, '^db$'),
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
    ],
    'updates': [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(update_place_data, COMMAND_DICT['UP_PLACE_DATA'][0]),
        CallbackQueryHandler(update_base_ticket_data, COMMAND_DICT['UP_BT_DATA'][0]),
        CallbackQueryHandler(update_theater_event_data, COMMAND_DICT['UP_TE_DATA'][0]),
        CallbackQueryHandler(update_schedule_event_data, COMMAND_DICT['UP_SE_DATA'][0]),
        CallbackQueryHandler(update_special_ticket_price, COMMAND_DICT['UP_SPEC_PRICE'][0]),
        CallbackQueryHandler(update_custom_made_format_data, COMMAND_DICT['UP_CMF_DATA'][0]),
        CallbackQueryHandler(update_promotion_data, COMMAND_DICT['UP_PROM_DATA'][0]),
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        # CallbackQueryHandler(update_ticket_data, COMMAND_DICT['UP_TICKET_DATA'][0]),
    ],
    2: [
        back_callback_handler,
        cancel_callback_handler,
        # Должен стоять до get_settings: там pattern '^db|$' совпадает с любым callback
        CallbackQueryHandler(command_mgmt_hl.access_start, '^access$'),
        CallbackQueryHandler(support_hl.get_settings, pattern='^db|$'),
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
    ],
    # Управление доступом к командам: ввод user_id, список, группы, тогглы
    command_mgmt_hl.ACCESS_ASK_USER: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(command_mgmt_hl.access_home, r'^acc\|home$'),
        CallbackQueryHandler(command_mgmt_hl.access_users_list, r'^acc\|usr\|\d+$'),
        CallbackQueryHandler(command_mgmt_hl.access_pick_user, r'^acc\|pick\|\d+$'),
        CallbackQueryHandler(command_mgmt_hl.access_show_groups, r'^acc\|grp$'),
        CallbackQueryHandler(command_mgmt_hl.access_show_group, r'^acc\|pg\|\w+\|\d+$'),
        CallbackQueryHandler(command_mgmt_hl.access_toggle, r'^acc\|tg\|\w+\|\d+$'),
        CallbackQueryHandler(command_mgmt_hl.access_reload_menu, r'^acc\|reload_menu$'),
        CallbackQueryHandler(command_mgmt_hl.access_noop, r'^acc\|noop$'),
        MessageHandler((filters.TEXT | filters.FORWARDED) & ~filters.COMMAND,
                       command_mgmt_hl.access_receive_user),
    ],
    3: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(support_hl.theater_event_select,
                             r'^theater_event_select(_[pf]_.*)?$'),
        CallbackQueryHandler(support_hl.theater_event_preview,
                             '^theater_event_create$'),
        CallbackQueryHandler(support_hl.theater_event_update_start,
                             r'^theater_event_edit_(\d+)$'),

        CallbackQueryHandler(support_hl.schedule_event_select,
                             r'^schedule_event_select(_[pf]_.*)?$'),
        CallbackQueryHandler(schedule_hl.schedule_create_start,
                             '^schedule_event_create$'),
        CallbackQueryHandler(schedule_hl.schedule_update_start,
                             r'^schedule_event_edit_(\d+)$'),

        CallbackQueryHandler(support_hl.promotion_select,
                             r'^promotion_select(_[pf]_.*)?$'),
        CallbackQueryHandler(support_hl.base_ticket_select,
                             r'^base_ticket_select(_[pf]_.*)?$'),
        CallbackQueryHandler(support_hl.base_ticket_update_start,
                             r'^base_ticket_edit_(\d+)$'),

        CallbackQueryHandler(support_hl.event_type_select,
                             r'^event_type_select(_p_.*)?$'),
        CallbackQueryHandler(support_hl.event_type_update_start,
                             r'^event_type_edit_(\d+)$'),
        CallbackQueryHandler(place_hl.place_select,
                             r'^place_select(_p_.*)?$'),
        CallbackQueryHandler(place_hl.place_create_start,
                             '^place_create$'),
        CallbackQueryHandler(place_hl.place_update_start,
                             r'^place_edit_(\d+)$'),
        CallbackQueryHandler(place_hl.place_edit_field_start,
                             r'^place_ch_(name|addr|yndx|about)_(\d+)$'),
        CallbackQueryHandler(place_hl.place_set_default,
                             r'^place_set_def_(\d+)$'),
        CallbackQueryHandler(promotion_hl.promotion_create_start,
                             '^promotion_create$'),
        CallbackQueryHandler(promotion_hl.promotion_update_start,
                             '^promotion_update$'),
        CallbackQueryHandler(promotion_hl.handle_promotion_to_update,
                             r'^upd_prom_(\d+)$'),
        CallbackQueryHandler(promotion_hl.promotion_delete_start,
                             '^promotion_delete$'),
        CallbackQueryHandler(promotion_hl.handle_promotion_delete,
                             r'^del_prom_(\d+)$'),
        CallbackQueryHandler(promotion_hl.confirm_promotion_delete,
                             r'^confirm_del_prom_(\d+)$'),
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        # Auto-sending list and actions
        CallbackQueryHandler(auto_sending_hl.auto_sending_select,
                             r'^auto_sending_select(_p_.*)?$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_create_start,
                             '^auto_sending_create$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_edit_start,
                             r'^auto_sending_edit_(\d+)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_toggle_active,
                             r'^as_toggle_(\d+)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_delete_start,
                             r'^as_delete_(\d+)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_confirm_delete,
                             r'^as_confirm_del_(\d+)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_manual_send_start,
                             r'^as_manual_(\d+)$'),
        # Event materials
        CallbackQueryHandler(event_materials_hl.theater_event_materials_list,
                             r'^event_materials_list_(\d+)$'),
        CallbackQueryHandler(event_materials_hl.delete_material,
                             r'^event_materials_delete_(\d+)$'),
    ],
    # Auto-sending wizard: Name
    AS_NAME: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_back_to_edit, '^as_back_to_edit$'),
        MessageHandler(F_text_and_no_command, auto_sending_hl.auto_sending_handle_name),
    ],
    # Auto-sending wizard: Trigger
    AS_TRIGGER: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_back_to_edit, '^as_back_to_edit$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_handle_trigger, r'^as_trig_(event|payment)$'),
    ],
    # Auto-sending wizard: Theater
    AS_THEATER: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_back_to_edit, '^as_back_to_edit$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_handle_theater, r'^as_theater_(all|specific)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_handle_theater_id, r'^as_theater_(\d+)$'),
    ],
    # Auto-sending wizard: Offset
    AS_OFFSET: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_back_to_edit, '^as_back_to_edit$'),
        MessageHandler(F_text_and_no_command, auto_sending_hl.auto_sending_handle_offset),
    ],
    # Auto-sending wizard: Window
    AS_WINDOW: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_back_to_edit, '^as_back_to_edit$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_handle_window_skip, '^as_window_skip$'),
        MessageHandler(F_text_and_no_command, auto_sending_hl.auto_sending_handle_window),
    ],
    # Auto-sending wizard: Precise
    AS_PRECISE: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_back_to_edit, '^as_back_to_edit$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_handle_precise, r'^as_precise_(yes|no)$'),
    ],
    # Auto-sending wizard: Channels
    AS_CHANNELS: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_back_to_edit, '^as_back_to_edit$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_handle_channels, r'^as_ch_(bot|web|both)$'),
    ],
    # Auto-sending wizard: Text
    AS_TEXT: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_back_to_edit, '^as_back_to_edit$'),
        MessageHandler(F_text_and_no_command, auto_sending_hl.auto_sending_handle_text),
    ],
    # Auto-sending wizard: Confirm
    AS_CONFIRM: [
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_confirm_create, '^as_accept$'),
    ],
    # Auto-sending edit field menu
    AS_EDIT_FIELD: [
        CallbackQueryHandler(auto_sending_hl.auto_sending_back_from_edit, '^Назад'),
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_back_to_edit, '^as_back_to_edit$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_handle_edit_field, r'^as_edit_(name|trigger|theater|offset|window|precise|channels|text)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_save_edit, '^as_edit_save$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_toggle_active, r'^as_toggle_(\d+)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_delete_start, r'^as_delete_(\d+)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_confirm_delete, r'^as_confirm_del_(\d+)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_manual_send_start, r'^as_manual_(\d+)$'),
    ],
    # Auto-sending manual send: mode
    AS_MANUAL_MODE: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(auto_sending_hl.auto_sending_handle_manual_mode, r'^as_manual_by_(ticket|session)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_send_preview_to_self, r'^as_preview_(\d+)$'),
        CallbackQueryHandler(auto_sending_hl.auto_sending_toggle_force_resend, '^as_manual_force$'),
    ],
    # Auto-sending manual send: ID
    AS_MANUAL_ID: [
        back_callback_handler,
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, auto_sending_hl.auto_sending_handle_manual_id),
    ],
    41: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, support_hl.theater_event_check),
        CallbackQueryHandler(support_hl.theater_event_create, '^accept$'),
    ],
    42: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, support_hl.schedule_event_check),
        CallbackQueryHandler(support_hl.schedule_event_create, '^accept$'),
    ],
    43: [
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, support_hl.promotion_check),
        CallbackQueryHandler(support_hl.promotion_create, '^accept$'),
    ],
    50: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        MessageHandler(F_text_and_no_command, promotion_hl.handle_prom_name),
    ],
    51: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.generate_prom_code, '^generate_code$'),
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        MessageHandler(F_text_and_no_command, promotion_hl.handle_prom_code),
    ],
    52: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        CallbackQueryHandler(promotion_hl.handle_prom_type, '^percentage$|^fixed$'),
    ],
    53: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        MessageHandler(F_text_and_no_command, promotion_hl.handle_prom_value),
    ],
    54: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        MessageHandler(F_text_and_no_command, promotion_hl.handle_prom_min_sum),
    ],
    55: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        CallbackQueryHandler(promotion_hl.handle_prom_visible, '^yes$|^no$'),
    ],
    56: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        CallbackQueryHandler(promotion_hl.handle_prom_verify, '^yes$|^no$'),
    ],
    57: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        CallbackQueryHandler(promotion_hl.handle_prom_vtext, '^skip$'),
        MessageHandler(F_text_and_no_command, promotion_hl.handle_prom_vtext),
    ],
    58: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        CallbackQueryHandler(promotion_hl.handle_prom_start, '^skip$'),
        MessageHandler(F_text_and_no_command, promotion_hl.handle_prom_start),
    ],
    59: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        CallbackQueryHandler(promotion_hl.handle_prom_expire, '^skip$'),
        MessageHandler(F_text_and_no_command, promotion_hl.handle_prom_expire),
    ],
    60: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        MessageHandler(F_text_and_no_command, promotion_hl.handle_prom_max_usage),
    ],
    61: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        CallbackQueryHandler(promotion_hl.handle_prom_desc, '^skip$'),
        MessageHandler(F_text_and_no_command, promotion_hl.handle_prom_desc),
    ],
    67: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.handle_prom_weekdays, r'^prom_wd_.*$'),
    ],
    68: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.ask_promotion_summary, '^skip_to_confirm$'),
        MessageHandler(F_text_and_no_command, promotion_hl.handle_prom_max_usage_user),
    ],
    63: [  # PROM_RESTRICT_TYPE
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.handle_restrict_type_cb, r'^prm_rt_.*$'),
    ],
    64: [  # PROM_RESTRICT_THEATER
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.handle_restrict_theater_cb, r'^prm_rth_.*$'),
    ],
    65: [  # PROM_RESTRICT_TICKET
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.handle_restrict_ticket_cb, r'^prm_rbt_.*$'),
    ],
    66: [  # PROM_RESTRICT_SCHEDULE
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.handle_restrict_schedule_cb, r'^prm_rse_.*$'),
    ],
    # ===== Schedule wizard states =====
    70: [  # SCH_TYPE
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(schedule_hl.handle_type_selected, r'^sch_tp_\d+$'),
    ],
    71: [  # SCH_THEATER
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(schedule_hl.handle_theater_cb, r'^sch_th_.*$'),
    ],
    72: [  # SCH_DATETIME
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(schedule_hl.handle_datetime_btn, r'^sch_dt_.*$'),
        MessageHandler(F_text_and_no_command, schedule_hl.handle_datetime),
    ],
    73: [  # SCH_QTY_CHILD
        back_callback_handler,
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, schedule_hl.handle_qty_child),
    ],
    74: [  # SCH_QTY_ADULT
        back_callback_handler,
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, schedule_hl.handle_qty_adult),
    ],
    75: [  # SCH_PRICE_TYPE
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(schedule_hl.handle_price_type, r'^sch_pt_.*$'),
    ],
    76: [  # SCH_FLAGS
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(schedule_hl.handle_flags, r'^sch_(fg|ft|fs|next_bt|flags_done)$'),
    ],
    77: [  # SCH_BT_SELECT
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(schedule_hl.handle_base_tickets_cb, r'^sch_bt_.*$'),
    ],
    78: [  # SCH_CONFIRM
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(schedule_hl.edit_type_start, r'^sch_edit_type$'),
        CallbackQueryHandler(schedule_hl.edit_theater_start, r'^sch_edit_theater$'),
        CallbackQueryHandler(schedule_hl.edit_datetime_start, r'^sch_edit_datetime$'),
        CallbackQueryHandler(schedule_hl.edit_qty_child_start, r'^sch_edit_qty_child$'),
        CallbackQueryHandler(schedule_hl.edit_qty_adult_start, r'^sch_edit_qty_adult$'),
        CallbackQueryHandler(schedule_hl.edit_price_type_start, r'^sch_edit_price_type$'),
        CallbackQueryHandler(schedule_hl.edit_flags_start, r'^sch_edit_flags$'),
        CallbackQueryHandler(schedule_hl.edit_bt_start, r'^sch_edit_bt$'),
        CallbackQueryHandler(schedule_hl.edit_turn_start, r'^sch_edit_turn$'),
        CallbackQueryHandler(schedule_hl.edit_place_start, r'^sch_edit_place$'),
        CallbackQueryHandler(schedule_hl.handle_confirm_save, r'^sch_accept$'),
    ],
    79: [  # SCH_PLACE
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(schedule_hl.handle_place_selected, r'^sch_plc_'),
    ],
    86: [  # SCH_TURN_IN_BOT
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(schedule_hl.handle_turn_in_bot_cb, r'^sch_turn_.*$'),
    ],
    80: [  # PLACE_NAME
        back_callback_handler,
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, place_hl.place_get_name),
    ],
    81: [  # PLACE_ADDRESS
        back_callback_handler,
        cancel_callback_handler,
        MessageHandler(F_text_and_no_command, place_hl.place_get_address),
    ],
    82: [  # PLACE_YNDX
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(place_hl.place_get_yndx, '^place_skip_yndx$'),
        MessageHandler(F_text_and_no_command, place_hl.place_get_yndx),
    ],
    83: [  # PLACE_ABOUT
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(place_hl.place_get_about, '^place_skip_about$'),
        MessageHandler(F_text_and_no_command, place_hl.place_get_about),
    ],
    84: [  # PLACE_CONFIRM
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(place_hl.place_confirm_save, '^place_save_confirm$'),
        CallbackQueryHandler(place_hl.place_edit_field_start, r'^place_ch_(name|addr|yndx|about)_(\d+)$'),
        CallbackQueryHandler(place_hl.place_set_default, r'^place_set_def_(\d+)$'),
    ],
    62: [
        back_callback_handler,
        cancel_callback_handler,
        CallbackQueryHandler(promotion_hl.handle_prom_name_start, '^prom_edit_name$'),
        CallbackQueryHandler(promotion_hl.handle_prom_code_start, '^prom_edit_code$'),
        CallbackQueryHandler(promotion_hl.ask_prom_type, '^prom_edit_type$'),
        CallbackQueryHandler(promotion_hl.handle_prom_min_sum_start, '^prom_edit_min_sum$'),
        CallbackQueryHandler(promotion_hl.handle_prom_visible_start, '^prom_edit_visible$'),
        CallbackQueryHandler(promotion_hl.handle_prom_verify_start, '^prom_edit_verify$'),
        CallbackQueryHandler(promotion_hl.handle_prom_vtext_start, '^prom_edit_vtext$'),
        CallbackQueryHandler(promotion_hl.handle_prom_start_start, '^prom_edit_start_date$'),
        CallbackQueryHandler(promotion_hl.handle_prom_expire_start, '^prom_edit_expire_date$'),
        CallbackQueryHandler(promotion_hl.handle_prom_max_usage_start, '^prom_edit_max_usage$'),
        CallbackQueryHandler(promotion_hl.handle_prom_max_usage_user_start, '^prom_edit_max_usage_user$'),
        CallbackQueryHandler(promotion_hl.handle_prom_desc_start, '^prom_edit_desc$'),
        CallbackQueryHandler(promotion_hl.handle_prom_weekdays_start, '^prom_edit_weekdays$'),
        # Restrictions menu
        CallbackQueryHandler(promotion_hl.open_restrict_type, '^prom_restrict_type$'),
        CallbackQueryHandler(promotion_hl.open_restrict_theater, '^prom_restrict_theater$'),
        CallbackQueryHandler(promotion_hl.open_restrict_ticket, '^prom_restrict_ticket$'),
        CallbackQueryHandler(promotion_hl.open_restrict_schedule, '^prom_restrict_schedule$'),
        CallbackQueryHandler(promotion_hl.handle_promotion_delete, r'^del_prom_(\d+)$'),
        CallbackQueryHandler(promotion_hl.promotion_confirm_save, '^accept$'),
    ],
}


support_conv_hl = build_conversation_handler(
    entry_points=[
        CommandHandler('settings',
                       support_hl.start_settings),
    ],
    states=states,
    fallbacks=common_fallbacks,
    name='support',
    persistent=True,
    allow_reentry=True
)
