# Context management utilities for ConversationHandler cleanup.
#
# This module is kept separate from utl_func and utl_ticket to avoid
# a circular import: utl_ticket → utl_func → utl_ticket.


async def clean_context_on_end_handler(logger, context):
    """Clean up all known conversation state keys from context.user_data.

    Called at the end of a ConversationHandler to remove stale state.
    Logs the STATE key if present, then removes all known keys.

    :param logger: Logger instance for logging the STATE value.
    :param context: telegram.ext ContextTypes.DEFAULT_TYPE (has user_data dict).
    """
    if 'STATE' in context.user_data:
        logger.info(
            f'Обработчик завершился на этапе {context.user_data["STATE"]}')
        context.user_data.pop('STATE')
    else:
        logger.info('STATE не задан')

    for key in (
            'command', 'postfix_for_cancel', 'select_mode', 'repertoire_group',
            'month_afisha', 'reply_markup', 'support_message_id',
            'theater_event', 'schedule_event', 'promotion', 'new_promotion',
            'message', 'sales', 'common_data', 'birthday_user_data',
            'reserve_user_data', 'reserve_admin_data',
            'editing_auto_sending', 'new_auto_sending'):
        context.user_data.pop(key, None)
