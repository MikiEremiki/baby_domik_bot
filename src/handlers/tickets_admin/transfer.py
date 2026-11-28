"""Transfer (migration) logic for /tickets_admin — reuses migration_admin flow."""
from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import ContextTypes, ConversationHandler

from db import db_postgres
from db.enum import AgeType, TicketStatus

from .constants import MENU, TICKET_CARD

transfer_logger = logging.getLogger('bot.tickets_admin.transfer')


def _extract_client_data_from_ticket(ticket) -> dict:
    """Извлечь client_data (name_adult, phone, data_children) из билета."""
    name_adult = None
    data_children: list[list[str]] = []

    for person in ticket.people:
        if person.age_type == AgeType.adult and person.adult:
            if name_adult is None:
                name_adult = person.name or ''
        elif person.age_type == AgeType.child and person.child:
            age_str = str(person.child.age) if person.child.age is not None else '0'
            data_children.append([person.name or '', age_str])

    if not data_children:
        data_children = [['0', '0']]

    return {
        'name_adult': name_adult or '',
        'phone': ticket.phone,
        'data_children': data_children,
    }


# ── Инициализация переноса ─────────────────────────────────────────────────
# migration_admin_hl.migration_ticket (показ "по id / по параметрам")
# используется напрямую через tickets_admin_conv_hl.
# cb_transfer_start только инициализирует контекст перед ним.

def _get_thread_id(update: Update) -> int | None:
    """Извлекает message_thread_id из update для отправки в тему форума."""
    if update.callback_query and update.callback_query.message:
        return update.callback_query.message.message_thread_id
    if update.effective_message:
        return update.effective_message.message_thread_id
    return None


async def cb_transfer_start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    ticket_id: int,
) -> str:
    """Инициализация контекста переноса, затем делегируем в migration_ticket."""
    from handlers.migration_admin_hl import migration_ticket

    tickets_admin_data = context.user_data.setdefault('tickets_admin', {})
    tickets_admin_data['ticket_id'] = ticket_id
    tickets_admin_data.pop('transfer_result_ticket_id', None)
    tickets_admin_data.pop('transfer_result_uncertain', None)
    tickets_admin_data.pop('transfer_candidate_ticket_id', None)

    ticket = await db_postgres.get_ticket(context.session, ticket_id)
    if not ticket:
        await update.effective_chat.send_message(
            'Билет не найден.', message_thread_id=_get_thread_id(update))
        return MENU

    # Контекст, который ожидают функции migration/reserve_admin
    context.user_data['reserve_admin_data']['ticket_id'] = ticket_id
    context.user_data['command'] = 'tickets_admin:migration'
    context.user_data['postfix_for_cancel'] = 'tickets_admin'
    if 'reserve_user_data' not in context.user_data:
        context.user_data['reserve_user_data'] = {
            'back': {},
            'client_data': {},
            'changed_seat': False,
        }

    # Заполняем client_data из оригинального билета — write_client_reserve
    # ожидает name_adult, phone, data_children
    context.user_data['reserve_user_data']['client_data'] = (
        _extract_client_data_from_ticket(ticket)
    )

    # Делегируем в migration_ticket — показывает "по id / по параметрам"
    return await migration_ticket(update, context)


# ── Обёртки для возврата к карточке билета после переноса ──────────────────
# start_forma_info и handle_custom_migration_params возвращают ConversationHandler.END
# после переноса. Обёртки перехватывают END и возвращают к карточке билета.

async def cb_ticket_selected(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Завершить перенос в /tickets_admin после общей логики выбора билета."""
    from handlers.reserve_admin_hl import start_forma_info

    try:
        result = await start_forma_info(update, context)
    except Exception:
        if not _has_transfer_result(context):
            raise
        transfer_logger.exception(
            'Transfer flow failed after the database migration result was saved')
        return await _finish_transfer(update, context)

    if result == ConversationHandler.END:
        return await _finish_transfer(update, context)
    return result


async def cb_custom_ticket_params(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> str:
    """Завершить индивидуальный перенос в /tickets_admin."""
    from conv_hl.migration_admin_conv_hl import handle_custom_migration_params

    try:
        result = await handle_custom_migration_params(update, context)
    except Exception:
        if not _has_transfer_result(context):
            raise
        transfer_logger.exception(
            'Custom transfer flow failed after the database migration result was saved')
        return await _finish_transfer(update, context)

    if result == ConversationHandler.END:
        return await _finish_transfer(update, context)
    return result


def _has_transfer_result(context: ContextTypes.DEFAULT_TYPE) -> bool:
    tickets_admin_data = context.user_data.get('tickets_admin', {})
    return (
        tickets_admin_data.get('transfer_result_ticket_id') is not None
        or tickets_admin_data.get('transfer_result_uncertain', False)
    )


async def _send_transfer_message(update: Update, text: str) -> None:
    try:
        await update.effective_chat.send_message(
            text=text, message_thread_id=_get_thread_id(update))
    except Exception:
        transfer_logger.exception('Failed to deliver ticket transfer message')


async def _show_transfer_ticket_card(
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        ticket_id: int,
) -> str:
    from .display import show_ticket_card

    try:
        return await show_ticket_card(update, context, ticket_id, edit=False)
    except Exception:
        transfer_logger.exception(
            'Failed to deliver final ticket card after transfer')
        return TICKET_CARD


async def _complete_transfer(
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        ticket_id: int,
) -> str:
    from utilities.utl_func import clean_context_on_end_handler

    from .buyer import show_buyer_card

    try:
        await clean_context_on_end_handler(transfer_logger, context)
    except Exception:
        transfer_logger.exception('Failed to clean up ticket transfer context')

    try:
        ticket = await db_postgres.get_ticket(context.session, ticket_id)
    except Exception:
        transfer_logger.exception(
            'Could not verify the new ticket status after migration')
        await _send_transfer_message(
            update,
            f'⚠️ Не удалось проверить статус нового билета #{ticket_id}. '
            'Не повторяйте перенос; требуется ручная проверка.',
        )
        return await _show_transfer_ticket_card(update, context, ticket_id)

    if not ticket or not ticket.status:
        transfer_logger.warning(
            'Could not verify status for migrated ticket %s', ticket_id)
        await _send_transfer_message(
            update,
            f'⚠️ Не удалось подтвердить статус нового билета #{ticket_id}. '
            'Не повторяйте перенос; требуется ручная проверка.',
        )
        return await _show_transfer_ticket_card(update, context, ticket_id)

    if ticket.status == TicketStatus.CANCELED:
        await _send_transfer_message(
            update,
            f'⚠️ Новый билет #{ticket_id} отменён на этапе завершения переноса. '
            'Проверьте результат вручную.',
        )
        return await _show_transfer_ticket_card(update, context, ticket_id)

    await _send_transfer_message(
        update,
        f'✅ Перенос успешно завершён. Новый билет #{ticket_id}.',
    )
    try:
        await show_buyer_card(update, context, ticket_id)
    except Exception:
        transfer_logger.exception(
            'Failed to deliver buyer text after ticket transfer')

    return await _show_transfer_ticket_card(update, context, ticket_id)


async def _finish_transfer(
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
) -> str:
    from utilities.utl_func import clean_context_on_end_handler

    tickets_admin_data = context.user_data.get('tickets_admin', {})
    ticket_id = tickets_admin_data.pop('transfer_result_ticket_id', None)
    is_uncertain = tickets_admin_data.pop('transfer_result_uncertain', False)
    candidate_ticket_id = tickets_admin_data.pop(
        'transfer_candidate_ticket_id', None)

    if is_uncertain:
        try:
            await clean_context_on_end_handler(transfer_logger, context)
        except Exception:
            transfer_logger.exception(
                'Failed to clean up uncertain ticket transfer context')
        candidate_text = (
            f' Возможный ID нового билета: #{candidate_ticket_id}.'
            if candidate_ticket_id is not None else ''
        )
        await _send_transfer_message(
            update,
            '⚠️ Не удалось подтвердить результат переноса.' + candidate_text
            + ' Не повторяйте перенос; требуется ручная проверка.',
        )
        return ConversationHandler.END

    if ticket_id is not None:
        return await _complete_transfer(update, context, ticket_id)

    return await cb_transfer_back(update, context)


# ── Возврат в карточку билета ──────────────────────────────────────────────

async def cb_transfer_back(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> str:
    """Вернуться к карточке билета после переноса."""
    from .display import show_ticket_card

    tickets_admin_data = context.user_data.get('tickets_admin', {})
    ticket_id = tickets_admin_data.get('ticket_id')
    if ticket_id is None:
        ticket_id = tickets_admin_data.get('current_ticket_id')
    if ticket_id is None:
        ticket_id = context.user_data.get('reserve_admin_data', {}).get('ticket_id')

    if ticket_id is not None:
        return await show_ticket_card(update, context, ticket_id, edit=False)
    return MENU
