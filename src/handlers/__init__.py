import logging

from telegram.ext import ContextTypes, ConversationHandler

from db import db_postgres
from utilities.utl_func import clean_context, extract_command


async def init_conv_hl_dialog(update, context: 'ContextTypes.DEFAULT_TYPE'):
    if update.effective_message is None:
        logging.getLogger(__name__).info(
            f'effective_message is None, returning END'
        )
        return ConversationHandler.END
    await clean_context(context)
    context.user_data.pop('select_mode', None)
    state = 'START'
    context.user_data['STATE'] = state
    command = extract_command(update.effective_message.text)
    if command:
        context.user_data['command'] = command
    context.user_data['common_data'] = {}
    context.user_data['reserve_admin_data'] = {}
    context.user_data['birthday_user_data'] = {}
    context.user_data['reserve_user_data'] = {}

    common_data = context.user_data['common_data']
    common_data.setdefault('del_message_ids', [])
    common_data['del_keyboard_message_ids'] = []

    reserve_user_data = context.user_data['reserve_user_data']
    reserve_user_data['back'] = {}
    reserve_user_data['client_data'] = {}
    reserve_user_data['changed_seat'] = False

    return state


async def check_user_db(update, context: 'ContextTypes.DEFAULT_TYPE'):
    if not update.effective_user or update.effective_user.is_bot:
        return
    
    context.user_data['user'] = update.effective_user
    
    logger = logging.getLogger(__name__)
    res = await db_postgres.get_user(context.session, update.effective_user.id)
    if not res:
        res = await db_postgres.create_user(
            context.session,
            update.effective_user.id,
            update.effective_chat.id,
            username=update.effective_user.username
        )
        if res:
            logger.info(
                f'Пользователь {res} начал общение с ботом')
    else:
        logger.info('Пользователь уже в есть в базе')
