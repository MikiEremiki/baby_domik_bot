import asyncio
import logging
import uuid
from copy import deepcopy

from requests import ConnectTimeout
from requests.exceptions import RequestException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sulguk import transform_html
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    MessageId,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ChatAction
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import ContextTypes, ConversationHandler
from yookassa import Payment
from yookassa.domain.exceptions.bad_request_error import BadRequestError

from api.googlesheets import write_client_reserve
from api.gspread_pub import publish_write_client_reserve
from api.yookassa_connect import create_param_payment
from db import TheaterEvent, db_postgres
from db.db_googlesheets import (
    decrease_free_and_increase_nonconfirm_seat,
    load_base_tickets,
    load_custom_made_format,
    load_places,
    load_promotions,
    load_schedule_events,
    load_special_ticket_price,
    load_theater_events,
)
from db.db_postgres import update_promotions_from_googlesheets
from db.enum import TicketStatus
from handlers.receipt_hl import build_receipt_button_row
from schedule.scheduler_jobs import schedule_notification_job
from settings.settings import ADMIN_GROUP, FILE_ID_RULES, OFFER
from utilities.utl_check import is_admin_workflow
from utilities.utl_func import (
    clean_context_on_end_handler,
    create_approve_and_reject_replay,
    create_str_info_by_schedule_event_id,
    get_formatted_date_and_time_of_event,
    get_schedule_event_ids_studio,
    set_back_context,
)
from utilities.utl_googlesheets import update_ticket_db_and_gspread
from utilities.utl_kbd import (
    add_btn_back_and_cancel,
    create_adult_confirm_btn,
    create_email_confirm_btn,
)
from utilities.utl_place import effective_place
from utilities.utl_retry import retry_on_timeout
from utilities.utl_text import format_receipt_description
from utilities.utl_ticket import (
    cancel_ticket_db_when_end_handler,
    create_tickets_and_people,
    format_ticket_contacts,
)

sub_hl_logger = logging.getLogger('bot.sub_hl')
PAYMENT_ATTEMPT_KEY = 'payment_attempt'
PAYMENT_EMAIL_RECOVERY_KEY = 'payment_email_recovery'


def classify_payment_error(error: Exception) -> str:
    if isinstance(error, ValueError) and str(error) == 'Invalid email value type':
        return 'local_validation'
    if isinstance(error, BadRequestError):
        return 'http_400'
    if isinstance(error, (TimeoutError, RequestException)):
        return 'indeterminate'
    return 'other'


def is_email_rejection_error(error: Exception) -> bool:
    if isinstance(error, ValueError):
        return str(error) == 'Invalid email value type'
    if not isinstance(error, BadRequestError):
        return False

    content = error.content
    if not isinstance(content, dict):
        return False
    return any(
        'email' in str(content.get(key, '')).casefold()
        for key in ('description', 'parameter', 'field', 'message', 'code')
    )


def update_payment_attempt_params(
        payment_attempt: dict,
        payment_params: dict,
) -> None:
    if payment_params == payment_attempt['payment_params']:
        return

    last_error = payment_attempt.get('last_error')
    if last_error != 'local_validation':
        raise RuntimeError(
            'Cannot change payment parameters after an uncertain result')

    payment_attempt['payment_params'] = payment_params
    payment_attempt.pop('last_error', None)


def _is_valid_payment_attempt(payment_attempt) -> bool:
    return (
        isinstance(payment_attempt, dict)
        and isinstance(payment_attempt.get('ticket_ids'), (list, tuple))
        and bool(payment_attempt['ticket_ids'])
        and isinstance(payment_attempt.get('payment_params'), dict)
        and payment_attempt.get('idempotency_id') is not None
    )


def is_valid_payment_email_recovery_context(user_data: dict) -> bool:
    if not isinstance(user_data, dict):
        return False
    payment_attempt = user_data.get(PAYMENT_ATTEMPT_KEY)
    recovery = user_data.get(PAYMENT_EMAIL_RECOVERY_KEY)
    reserve_user_data = user_data.get('reserve_user_data')
    reserve_ticket_ids = (
        reserve_user_data.get('ticket_ids')
        if isinstance(reserve_user_data, dict)
        else None
    )
    if (
            not _is_valid_payment_attempt(payment_attempt)
            or not isinstance(recovery, dict)
            or not isinstance(reserve_ticket_ids, (list, tuple))
            or payment_attempt.get('payment_id')
            or payment_attempt.get('last_error') not in {
                'local_validation', 'http_400'
            }
            or list(reserve_ticket_ids)
            != list(payment_attempt['ticket_ids'])
    ):
        return False

    receipt = payment_attempt['payment_params'].get('receipt')
    customer = receipt.get('customer') if isinstance(receipt, dict) else None
    return isinstance(customer, dict) and 'email' in customer


def _payment_email(payment_attempt: dict):
    receipt = payment_attempt['payment_params'].get('receipt', {})
    customer = receipt.get('customer', {}) if isinstance(receipt, dict) else {}
    return customer.get('email') if isinstance(customer, dict) else None


def _update_payment_attempt_email(payment_attempt: dict, email: str) -> None:
    params = deepcopy(payment_attempt['payment_params'])
    params['receipt']['customer']['email'] = email
    update_payment_attempt_params(payment_attempt, params)


async def retry_payment_with_email(update, context, message, email: str):
    if not is_valid_payment_email_recovery_context(context.user_data):
        context.user_data.pop(PAYMENT_EMAIL_RECOVERY_KEY, None)
        await update.effective_chat.send_message(
            'Не удалось безопасно продолжить попытку оплаты. '
            'Обратитесь к администратору; не создавайте новую бронь.')
        return ConversationHandler.END

    payment_attempt = context.user_data[PAYMENT_ATTEMPT_KEY]
    rejected_email = context.user_data[PAYMENT_EMAIL_RECOVERY_KEY].get(
        'rejected_email')
    current_email = _payment_email(payment_attempt)
    if (
            isinstance(rejected_email, str)
            and isinstance(current_email, str)
            and rejected_email.strip().casefold()
            != current_email.strip().casefold()
    ):
        context.user_data.pop(PAYMENT_EMAIL_RECOVERY_KEY, None)
        await update.effective_chat.send_message(
            'Не удалось безопасно продолжить попытку оплаты. '
            'Обратитесь к администратору; не создавайте новую бронь.')
        return ConversationHandler.END

    _update_payment_attempt_email(payment_attempt, email)
    context.user_data.pop(PAYMENT_EMAIL_RECOVERY_KEY, None)
    state = await _send_payment_attempt(
        update, context, message, payment_attempt)
    if state == 'PAID':
        context.user_data.pop(PAYMENT_EMAIL_RECOVERY_KEY, None)
    return state


async def request_phone_number(update, context):
    phone = update.effective_message.text
    keyboard = [add_btn_back_and_cancel(
        postfix_for_cancel=context.user_data['postfix_for_cancel'] + '|',
        add_back_btn=False)]
    reply_markup = InlineKeyboardMarkup(keyboard)
    message = await update.effective_chat.send_message(
        text=f'Возможно вы ошиблись, вы указали {phone} \n'
             'Напишите ваш номер телефона еще раз пожалуйста\n'
             'Идеальный пример из 10 цифр: 9991119090',
        reply_markup=reply_markup,
    )
    return message


async def processing_admin_info(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE',
        admin_str
):
    admin_info = context.bot_data[admin_str]
    if context.args:
        if context.args[0] == 'clean':
            context.bot_data[admin_str] = {}
            await update.effective_chat.send_message(
                f'Зафиксировано: {context.bot_data[admin_str]}')
            return
        if len(context.args) == 4:
            admin_info['name'] = ' '.join(context.args[0:2])
            admin_info['username'] = context.args[2]
            admin_info['phone'] = context.args[3]
            admin_info['contacts'] = '<br>'.join(
                [admin_info['name'],
                 'telegram ' + admin_info['username'],
                 'телефон ' + admin_info['phone']]
            )
            text = f'Зафиксировано: {admin_info}'
            res_text = transform_html(text)
            await update.effective_chat.send_message(
                text=res_text.text, entities=res_text.entities, parse_mode=None)
        else:
            text = (f'Должно быть 4 параметра, а передано {len(context.args)}<br>'
                    'Формат:<br><code>Имя Фамилия @username +79991234455</code>')
            res_text = transform_html(text)
            await update.effective_chat.send_message(
                text=res_text.text, entities=res_text.entities, parse_mode=None)
    else:
        text = ('Не заданы параметры к команде<br>'
                'Текущие контакты администратора:<br>'
                f'{admin_info}')
        res_text = transform_html(text)
        await update.effective_chat.send_message(
            text=res_text.text, entities=res_text.entities, parse_mode=None)


async def update_admin_info(update: Update,
                            context: 'ContextTypes.DEFAULT_TYPE') -> None:
    context.bot_data.setdefault('admin', {})

    await processing_admin_info(update, context, 'admin')


async def update_cme_admin_info(update: Update,
                                context: 'ContextTypes.DEFAULT_TYPE') -> None:
    context.bot_data.setdefault('cme_admin', {})

    await processing_admin_info(update, context, 'cme_admin')


async def update_base_ticket_data(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE'
):
    ticket_list = await load_base_tickets(False)
    await db_postgres.update_base_tickets_from_googlesheets(
        context.session, ticket_list)

    text = 'Билеты обновлены'
    await update.effective_chat.send_message(text)

    try:
        await update.callback_query.answer()
    except BadRequest:
        pass
    return 'updates'


async def update_special_ticket_price(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE'
):
    special_ticket_price = await load_special_ticket_price()
    await db_postgres.update_special_ticket_prices_from_googlesheets(
        context.session, special_ticket_price)

    text = 'Индивидуальные стоимости обновлены'
    await update.effective_chat.send_message(text)

    sub_hl_logger.info(text)

    try:
        await update.callback_query.answer()
    except BadRequest:
        pass
    return 'updates'


async def update_custom_made_format_data(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE'
):
    custom_made_format_list = await load_custom_made_format()
    await db_postgres.update_custom_made_format_from_googlesheets(
        context.session, custom_made_format_list)

    text = 'Форматы заказных мероприятий обновлены'
    await update.effective_chat.send_message(text)

    sub_hl_logger.info(text)

    try:
        await update.callback_query.answer()
    except BadRequest:
        pass
    return 'updates'


async def update_promotion_data(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE'
):
    promotions = await load_promotions()
    await update_promotions_from_googlesheets(context.session, promotions)

    text = 'Промокоды обновлены'
    await update.effective_chat.send_message(text)

    sub_hl_logger.info(text)

    try:
        await update.callback_query.answer()
        return 'updates'
    except (BadRequest, NetworkError):
        return ConversationHandler.END


async def update_theater_event_data(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE'
):
    theater_event_list = await load_theater_events()
    await db_postgres.update_theater_events_from_googlesheets(
        context.session, theater_event_list)

    text = 'Репертуар обновлен'
    await update.effective_chat.send_message(text)

    sub_hl_logger.info(text)

    try:
        await update.callback_query.answer()
    except BadRequest:
        pass
    return 'updates'


async def update_place_data(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE'
):
    query = update.callback_query
    if query:
        try:
            await query.answer(text='Начато обновление локаций')
        except (TimedOut, BadRequest) as e:
            sub_hl_logger.error(e)
    try:
        place_list = await load_places()
        seen_ids = set()
        for p in place_list:
            if p.place_id in seen_ids:
                raise ValueError(f"Дублирующийся ID локации в таблице мест: {p.place_id}")
            seen_ids.add(p.place_id)
        await db_postgres.update_places_from_googlesheets(
            context.session, place_list, auto_commit=True)
        text = 'Локации обновлены'
        await update.effective_chat.send_message(text)
        sub_hl_logger.info(text)
    except Exception as e:  # noqa: BLE001
        sub_hl_logger.error(f'Ошибка обновления локаций: {e}')
        await context.session.rollback()
        text = f"Ошибка при обновлении локаций: {e}"
        await update.effective_chat.send_message(text)
    return 'updates'


async def update_schedule_event_data(update: Update,
                                     context: 'ContextTypes.DEFAULT_TYPE'):
    query = update.callback_query
    if query:
        text = 'Начато обновление расписания'
        try:
            await query.answer(text=text)
        except (TimedOut, BadRequest) as e:
            sub_hl_logger.error(e)

    try:
        # 1. Загрузка и проверка справочника локаций
        place_list = await load_places()
        seen_place_ids = set()
        for p in place_list:
            if p.place_id in seen_place_ids:
                raise ValueError(f"Дублирующийся ID локации в таблице мест: {p.place_id}")
            seen_place_ids.add(p.place_id)

        # 2. Загрузка расписания
        schedule_event_list = await load_schedule_events(False, True)

        # 3. Проверка корректности ссылок на place_id
        existing_places = await db_postgres.get_places(context.session)
        all_place_ids = seen_place_ids.union({p.id for p in existing_places})

        for event in schedule_event_list:
            if event.place_id is not None and event.place_id not in all_place_ids:
                raise ValueError(
                    f"Показ id={event.event_id} ссылается на неизвестный place_id={event.place_id}"
                )

        # 4. Согласованный upsert локаций и расписания в одной транзакции
        await db_postgres.update_places_from_googlesheets(
            context.session, place_list, auto_commit=False)
        skipped_ids = await db_postgres.update_schedule_events_from_googlesheets(
            context.session, schedule_event_list, auto_commit=False)
        await context.session.commit()

        # 5. Планирование уведомлений
        for event in schedule_event_list:
            if event.event_id not in skipped_ids:
                await schedule_notification_job(context, event)

        text = 'Расписание и локации обновлены'
        if skipped_ids:
            text += f"\n⚠️ Пропущены сеансы с несинхронизированными изменениями в боте: {', '.join(f'#{i}' for i in sorted(skipped_ids))}"
        await update.effective_chat.send_message(text)
        sub_hl_logger.info(text)
    except IntegrityError as e:
        sub_hl_logger.error(f'Ошибка целостности при обновлении расписания: {e}')
        await context.session.rollback()
        text = "Сначала, выполните обновление репертуара"
        await update.effective_chat.send_message(text)
    except Exception as e:  # noqa: BLE001
        sub_hl_logger.error(f'Ошибка обновления расписания: {e}')
        await context.session.rollback()
        text = f"Ошибка при обновлении расписания: {e}"
        await update.effective_chat.send_message(text)

    return 'updates'


async def get_theater_and_schedule_events_by_month(context, schedule_events,
                                                   number_of_month_str):
    schedule_events_filter_by_month = []
    theatre_event_ids = []
    for event in schedule_events:
        if event.datetime_event.month == int(number_of_month_str):
            if event.theater_event_id not in theatre_event_ids:
                theatre_event_ids.append(event.theater_event_id)
            schedule_events_filter_by_month.append(event)
    theater_events: list[
        TheaterEvent] = await db_postgres.get_theater_events_by_ids(
        context.session,
        theatre_event_ids)
    theater_events = sorted(
        theater_events,
        key=lambda e: theatre_event_ids.index(e.id)
    )
    try:
        enum_theater_events = enumerate(theater_events, start=1)
    except TypeError:
        enum_theater_events = (1, theater_events),
    return tuple(enum_theater_events), schedule_events_filter_by_month


async def remove_button_from_last_message(update, context):
    message_id = context.user_data['common_data']['message_id_buy_info']
    try:
        await context.bot.edit_message_reply_markup(
            chat_id=update.effective_chat.id,
            message_id=message_id
        )
    except BadRequest as e:
        sub_hl_logger.error(e)


async def create_and_send_payment(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE'
):
    text = 'Готовлю информацию об оплате...'
    message = await context.bot.send_message(
        text=text,
        chat_id=update.effective_chat.id,
    )

    reserve_user_data = context.user_data['reserve_user_data']
    chose_price = reserve_user_data['chose_price']
    price_to_pay = reserve_user_data.get('discounted_price', chose_price)
    chose_base_ticket_id = reserve_user_data['chose_base_ticket_id']
    schedule_event_id = reserve_user_data['choose_schedule_event_id']
    theater_event_id = reserve_user_data['choose_theater_event_id']
    command = context.user_data['command']

    schedule_event = await db_postgres.get_schedule_event(
        context.session, schedule_event_id)
    theater_event = await db_postgres.get_theater_event(
        context.session, theater_event_id)
    date_event, time_event = await get_formatted_date_and_time_of_event(
        schedule_event)
    chose_base_ticket = await db_postgres.get_base_ticket(
        context.session, chose_base_ticket_id)
    name = theater_event.name

    # Use buyer email from reservation context first, fall back to user profile
    email = reserve_user_data.get('buyer_email')
    if not email:
        email = await db_postgres.get_email(context.session,
                                            update.effective_user.id)

    choose_schedule_event_ids = await get_schedule_event_ids_studio(context)

    text += '\nСоздаю ваши билеты...'
    await message.edit_text(text)
    ticket_ids = await create_tickets_and_people(
        update, context, TicketStatus.CREATED)

    await update.effective_chat.send_action(ChatAction.TYPING)
    sheet_id_domik = context.config.sheets.sheet_id_domik
    chat_id = update.effective_chat.id
    base_ticket_dto = chose_base_ticket.to_dto()
    ticket_status_value = str(TicketStatus.CREATED.value)
    reserve_user_data = context.user_data['reserve_user_data']
    try:
        await publish_write_client_reserve(
            sheet_id_domik,
            reserve_user_data,
            chat_id,
            base_ticket_dto,
            ticket_status_value
        )
    except Exception:
        sub_hl_logger.exception(
            'Failed to publish gspread task, fallback to direct call')
        res = await write_client_reserve(sheet_id_domik,
                                         reserve_user_data,
                                         chat_id,
                                         base_ticket_dto,
                                         ticket_status_value)
        if res == 0:
            await context.bot.send_message(
                chat_id=context.config.bot.developer_chat_id,
                text=f'Не записался билет {ticket_ids} в клиентскую базу')
    text += '\nСохраняю за вами резерв по кол-ву выбранных мест...'
    try:
        await message.edit_text(text)
    except TimedOut as e:
        sub_hl_logger.error(e)
    reserve_user_data['changed_seat'] = False
    result = await decrease_free_and_increase_nonconfirm_seat(
        context, schedule_event_id)
    if not result:
        text = ('Произошла проблема сетевого соединения.'
                '\nПриносим извинения за предоставленные неудобства.'
                '\nПовторите бронирование еще раз /reserve')
        await cancel_ticket_db_when_end_handler(update, context, text)
        return ConversationHandler.END
    else:
        reserve_user_data['changed_seat'] = True

    ticket_id = ticket_ids[0]
    ticket_name_for_desc = chose_base_ticket.name.split(' | ')[0]

    default_place = await db_postgres.get_default_place(context.session)
    place_obj = effective_place(schedule_event, default_place)
    place_name = place_obj.name if place_obj else 'Домик'

    description = format_receipt_description(
        ticket_id=ticket_id,
        event_name=name,
        place_name=place_name,
        date_str=date_event,
        time_str=time_event,
        ticket_format=ticket_name_for_desc,
        max_len=128
    )

    param = create_param_payment(
        price=price_to_pay,
        description=description,
        email=email,
        payment_method_type=context.config.yookassa.payment_method_type,
        chat_id=update.effective_chat.id,
        message_id=message.message_id,
        ticket_ids='|'.join(str(v) for v in ticket_ids),
        choose_schedule_event_ids='|'.join(
            str(v) for v in choose_schedule_event_ids),
        command=command,
        promo_id=reserve_user_data.get('applied_promo_id')
    )
    payment_attempt = {
        'ticket_ids': list(ticket_ids),
        'payment_params': param,
        'idempotency_id': uuid.uuid4(),
    }
    context.user_data[PAYMENT_ATTEMPT_KEY] = payment_attempt
    reserve_user_data['ticket_ids'] = list(ticket_ids)

    return await _send_payment_attempt(
        update, context, message, payment_attempt)


async def retry_payment_request(update: Update, context: 'ContextTypes.DEFAULT_TYPE'):
    payment_attempt = context.user_data.get(PAYMENT_ATTEMPT_KEY)
    if not _is_valid_payment_attempt(payment_attempt):
        await update.effective_chat.send_message(
            'Не удалось безопасно повторить попытку оплаты. '
            'Не создавайте новую бронь; обратитесь к администратору.')
        return ConversationHandler.END

    if payment_attempt.get('payment_id'):
        await update.effective_chat.send_message(
            'Платёж по этой брони уже создан. Проверьте предыдущее сообщение.')
        return 'PAID'

    if payment_attempt.get('last_error') != 'indeterminate':
        await update.effective_chat.send_message(
            'Не удалось безопасно повторить попытку оплаты. '
            'Не создавайте новую бронь; обратитесь к администратору.')
        return ConversationHandler.END

    message = update.callback_query.message
    if message is None:
        await update.effective_chat.send_message(
            'Не удалось безопасно повторить попытку оплаты. '
            'Не создавайте новую бронь; обратитесь к администратору.')
        return ConversationHandler.END

    return await _send_payment_attempt(
        update, context, message, payment_attempt)


async def _start_payment_email_recovery(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE',
        message,
        payment_attempt: dict,
):
    rejected_email = _payment_email(payment_attempt)
    context.user_data[PAYMENT_EMAIL_RECOVERY_KEY] = {
        'rejected_email': rejected_email if isinstance(rejected_email, str) else None,
    }
    text, reply_markup = await send_request_email(
        update,
        context,
        message=message,
        allow_email_confirmation=False,
        postfix_for_back='CONFIRM_RESERVATION',
    )
    state = 'EMAIL'
    await set_back_context(context, state, text, reply_markup)
    context.user_data['STATE'] = state
    return state


async def resume_payment_email_recovery(update, context):
    user_data = context.user_data
    payment_attempt = user_data.get(PAYMENT_ATTEMPT_KEY)
    if not is_valid_payment_email_recovery_context(user_data):
        user_data.pop(PAYMENT_EMAIL_RECOVERY_KEY, None)
        await update.effective_chat.send_message(
            'Не удалось безопасно продолжить попытку оплаты. '
            'Обратитесь к администратору; не создавайте новую бронь.')
        return ConversationHandler.END

    return await _start_payment_email_recovery(
        update, context, update.callback_query.message, payment_attempt)


async def _send_payment_attempt(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE',
        message,
        payment_attempt: dict,
):
    reserve_user_data = context.user_data['reserve_user_data']
    ticket_ids = payment_attempt['ticket_ids']
    param = payment_attempt['payment_params']
    idempotency_id = payment_attempt['idempotency_id']

    try:
        text_loading = '\n\n⏳ Формирую ссылку на оплату...'
        await message.edit_text(text_loading)

        payment = await asyncio.wait_for(
            asyncio.to_thread(Payment.create, param, idempotency_id),
            timeout=10.0
        )
    except TimeoutError as e:
        payment_attempt['last_error'] = classify_payment_error(e)
        sub_hl_logger.error(
            f'YooKassa gateway error for ticket_ids={ticket_ids}: {e}')

        keyboard = [
            [InlineKeyboardButton('🔄 Попробовать снова',
                                  callback_data='retry_payment')],
            [InlineKeyboardButton('❌ Отменить бронирование',
                                  callback_data=f"{context.user_data['postfix_for_cancel']}|cancel")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        await message.edit_text(
            text=(
                '⏳ <b>Платежный сервис временно недоступен или отвечает дольше обычного.</b>\n\n'
                'Ваши места сохранены. Нажмите <b>«Попробовать снова»</b> или отмените заказ.'
            ),
            reply_markup=reply_markup
        )
        state = 'CONFIRM_RESERVATION'
        context.user_data['STATE'] = state
        return state
    except BadRequestError as e:
        payment_attempt['last_error'] = classify_payment_error(e)
        if is_email_rejection_error(e):
            return await _start_payment_email_recovery(
                update, context, message, payment_attempt)
        context.user_data.pop(PAYMENT_EMAIL_RECOVERY_KEY, None)
        raise
    except ValueError as e:
        payment_attempt['last_error'] = classify_payment_error(e)
        sub_hl_logger.error(e)
        sub_hl_logger.error(param)
        if is_email_rejection_error(e):
            return await _start_payment_email_recovery(
                update, context, message, payment_attempt)
        context.user_data.pop(PAYMENT_EMAIL_RECOVERY_KEY, None)
        raise ValueError('Проблема с созданием платежа') from e
    except ConnectTimeout as e:
        payment_attempt['last_error'] = classify_payment_error(e)
        context.user_data.pop(PAYMENT_EMAIL_RECOVERY_KEY, None)
        sub_hl_logger.error(f'ConnectTimeout error: {e}')
        await update.effective_chat.send_message(
            'Проблема с соединением. Напишите об этом в бота или напрямую '
            'администратору. Мы свяжемся с вами для индивидуального оформления брони.'
        )
        await clean_context_on_end_handler(sub_hl_logger, context)
        return ConversationHandler.END
    except Exception as e:
        error_kind = classify_payment_error(e)
        payment_attempt['last_error'] = error_kind
        if error_kind != 'indeterminate':
            context.user_data.pop(PAYMENT_EMAIL_RECOVERY_KEY, None)
        raise

    payment_attempt['payment_id'] = payment.id
    payment_attempt['confirmation_url'] = payment.confirmation.confirmation_url
    payment_attempt.pop('last_error', None)
    context.user_data.pop(PAYMENT_EMAIL_RECOVERY_KEY, None)
    await db_postgres.update_ticket(
        context.session,
        ticket_ids[0],
        payment_id=payment.id,
        idempotency_id=idempotency_id,
    )
    await update.effective_chat.send_action(ChatAction.TYPING)
    keyboard = []
    button_payment = InlineKeyboardButton(
        'Оплатить',
        callback_data=f'payment|{payment.id}',
        url=payment.confirmation.confirmation_url
    )
    button_confirm = InlineKeyboardButton(
        'Я оплатил(-а)',
        callback_data='confirm_payment'
    )
    button_subscription = InlineKeyboardButton(
        'У меня абонемент',
        callback_data='confirm_payment'
    )
    postfix_for_cancel = f'{context.user_data['postfix_for_cancel']}|'
    button_cancel = add_btn_back_and_cancel(
        postfix_for_cancel=postfix_for_cancel, add_back_btn=False)
    keyboard.append([button_payment])
    keyboard.append([button_confirm])
    keyboard.append([button_subscription])
    keyboard.append(button_cancel)
    reply_markup = InlineKeyboardMarkup(keyboard)
    refund = context.bot_data.get('settings', {}).get('REFUND_INFO', '')
    # Проверка необходимости верификации
    applied_promo_id = reserve_user_data.get('applied_promo_id')
    verification_msg = ""
    if applied_promo_id:
        promo = await db_postgres.get_promotion(context.session, applied_promo_id)
        if promo and promo.requires_verification:
            v_text = promo.verification_text or ("Фото удостоверения многодетной семьи вы сможете "
                                                 "прикрепить после оплаты. Без него билет может быть "
                                                 "отклонен, в этом случае средства будут возвращены.")
            verification_msg = f"<b>Внимание!</b> {v_text}\n\n"

    str_ticket_ids = ", ".join([f"<code>{i}</code>" for i in ticket_ids])
    await message.edit_text(
        text=f"""<b>Ваш номер билета: {str_ticket_ids}</b>

<b>❗️ Чек для входа не нужен.</b> Вход на спектакль — по спискам: назовите номер билета или данные человека, на которого он оформлен. Номер билета также указан в чеке об оплате.
Если чек не пришёл на почту и нужен вам для личных целей, обратитесь к администратору или напишите боту: «Мне нужен чек». По возможности укажите номер билета.

Бронь билета осуществляется по 100% оплате.
        
{verification_msg}{refund}
Более подробно о правилах возврата в группе театра <a href="https://vk.com/baby_theater_domik?w=wall-202744340_3109">ссылка</a>

- Если вы согласны с правилами, то переходите к оплате:
  Нажмите кнопку <b>Оплатить</b>
  <i>Вы будете перенаправлены на платежный сервис Юкасса
  Способ оплаты - СБП</i>

- Если вам нужно подумать, нажмите кнопку <b>Отменить</b> под сообщением.
- Если вы уже сделали оплату и подтверждение факта оплаты не пришло в течении 3х минут (оно приходит автоматически в этот же чат),
 то нажмите кнопку <b>«Я оплатил(-а)»</b> и отправьте квитанцию об оплате.
 <b><i>Это нужно, только если автоматическая обработка не сработает.</i></b>""",
        reply_markup=reply_markup,
        disable_web_page_preview=True
    )
    common_data = context.user_data['common_data']
    common_data['message_id_buy_info'] = message.message_id
    reserve_user_data['flag_send_ticket_info'] = True
    return None


async def processing_successful_payment(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE',
        edit_success_message: bool = True,
):
    query = update.callback_query
    if query:
        try:
            await query.answer()
        except NetworkError as e:
            sub_hl_logger.error(e)
        if edit_success_message:
            await query.edit_message_text('Платеж успешно обработан')

    reserve_user_data = context.user_data['reserve_user_data']
    command = context.user_data['command']
    # TODO Можно положить в callback_data кнопки "ДАЛЕЕ" после Next ticket_id
    #  и достать все данные из бд по нему
    ticket_ids = reserve_user_data['ticket_ids']
    ticket = await db_postgres.get_ticket(context.session, ticket_ids[0])
    admin_ticket_status = reserve_user_data.get('admin_ticket_status')
    if ticket.status in (TicketStatus.CREATED, TicketStatus.RESERVED):
        user = context.user_data.get('user') or update.effective_user

        if admin_ticket_status:
            new_ticket_status = admin_ticket_status
        elif is_admin_workflow(command):
            new_ticket_status = TicketStatus.APPROVED
        else:
            new_ticket_status = TicketStatus.PAID
        await update.effective_chat.send_action(ChatAction.TYPING)
        for ticket_id in ticket_ids:
            await update_ticket_db_and_gspread(context,
                                               ticket_id,
                                               status=new_ticket_status)

        if new_ticket_status == TicketStatus.RESERVED:
            text = '#Резерв<br>'
            text += 'Места успешно зарезервированы (оплата позже)<br>'
        else:
            text = '#Бронирование<br>'
            text += 'Платеж успешно обработан<br>'

        booking_details = await get_booking_admin_text(
            context, ticket_ids, user, context.user_data,
            full_name=update.effective_user.full_name
        )
        text += booking_details + '<br><br>'

        if is_admin_workflow(command):
            text += f'Добавлено: {update.effective_chat.full_name}<br><br>'

        for ticket_id in ticket_ids:
            text += f'#ticket_id <code>{ticket_id}</code>'

        if 'migration' in command:
            ticket_id = context.user_data['reserve_admin_data']['ticket_id']
            text += f'<br>Перенесен с #ticket_id <code>{ticket_id}</code>'

        # Проверяем, не было ли уже уведомления в БД по этим билетам
        is_already_notified = False
        for t_id in ticket_ids:
            t = await db_postgres.get_ticket(context.session, t_id)
            if t and t.is_admin_notified:
                is_already_notified = True
                break

        if not is_already_notified:
            message_id_for_admin, reply_markup = await create_reply_markup_and_msg_id_for_admin(
                update, context)

            thread_id = await get_thread_id(context, command)
            res_text = transform_html(text)
            await send_message_to_admin(
                chat_id=ADMIN_GROUP,
                text=res_text.text,
                context=context,
                reply_to_message_id=message_id_for_admin,
                message_thread_id=thread_id,
                reply_markup=reply_markup,
                entities=res_text.entities,
                parse_mode=None
            )
            # Помечаем все билеты как "уведомленные" в БД
            for t_id in ticket_ids:
                await db_postgres.update_ticket(context.session, t_id, is_admin_notified=True)

            reserve_user_data['admin_notified'] = True
        sub_hl_logger.info(f'Для пользователя {user}')
        sub_hl_logger.info(
            f'Обработчик завершился на этапе {context.user_data['STATE']}')

    elif ticket.status == TicketStatus.PAID:
        sub_hl_logger.info(
            f'Проверь, что по билету {ticket_ids=} прикреплены люди')

        if not query and (update.effective_message.photo or update.effective_message.document):
            await forward_message_to_admin(update, context)

    check_send = reserve_user_data.get('flag_send_ticket_info', False)
    
    # Проверяем, нужна ли верификация (для случая автоматической оплаты или перехода далее)
    # Если верификация нужна, send_by_ticket_info будет вызван после отправки документа
    requires_verify = False
    applied_promo_id = reserve_user_data.get('applied_promo_id')
    if applied_promo_id:
        promo = await db_postgres.get_promotion(context.session, applied_promo_id)
        if promo and promo.requires_verification:
            requires_verify = True

    if ('reserve' in command or 'studio' in command) and check_send and not requires_verify:
        await send_by_ticket_info(update, context)


async def create_reply_markup_and_msg_id_for_admin(update, context):
    command = context.user_data['command']
    reply_markup = None
    message_id_for_admin = None
    if ('reserve' in command or 'studio' in command) and '_admin' not in command:
        message_id_for_admin = await forward_message_to_admin(update, context)

        message_id_buy_info = context.user_data['common_data']['message_id_buy_info']

        reply_markup = create_approve_and_reject_replay(
            'reserve' if 'reserve' in command else 'studio',
            f'{update.effective_user.id} {message_id_buy_info}'
        )
        context.user_data['common_data'][
            'message_id_for_admin'] = message_id_for_admin
    return message_id_for_admin, reply_markup


async def get_thread_id(context, command):
    thread_id = None
    if ('reserve' in command or 'migration' in command
            or command == 'tickets_admin:create'):
        thread_id = (context.bot_data['dict_topics_name']
                     .get('Бронирования спектаклей', None))
        # TODO Переписать ключи словаря с топиками на использование enum
        if not thread_id:
            thread_id = (context.bot_data['dict_topics_name']
                         .get('Бронирование спектаклей', None))
    if 'studio' in command:
        thread_id = (context.bot_data['dict_topics_name']
                     .get('Бронирования студия', None))
    return thread_id


async def send_breaf_message(update: Update,
                             context: 'ContextTypes.DEFAULT_TYPE'):
    """
    Сообщение для опроса
    """
    text_brief = (
        'Для подтверждения брони заполните, пожалуйста, анкету.\n'
        'Вход на мероприятие ведется по спискам.\n'
        '__________\n'
        '<i>Пожалуйста, не пишите лишней информации/дополнительных слов в '
        'сообщении.\n'
        'Вопросы будут приходить последовательно (их будет всего 3)</i>'
    )
    await update.effective_chat.send_message(text_brief)
    text_prompt = '<b>Напишите фамилию и имя (взрослого)</b><br><br>'
    adult_name = await db_postgres.get_adult_name(context.session,
                                                  update.effective_user.id)
    adult_confirm_btn, text_prompt = await create_adult_confirm_btn(text_prompt,
                                                                    adult_name)

    back_and_cancel = add_btn_back_and_cancel(
        postfix_for_cancel=context.user_data['postfix_for_cancel'] + '|',
        add_back_btn=True,
        postfix_for_back='TICKET')

    if adult_confirm_btn:
        keyboard = [adult_confirm_btn, back_and_cancel]
        reserve_user_data = context.user_data['reserve_user_data']
        reserve_user_data['client_data']['name_adult'] = adult_name
    else:
        keyboard = [back_and_cancel]

    reply_markup = InlineKeyboardMarkup(keyboard)
    res_text = transform_html(text_prompt)
    message = await update.effective_chat.send_message(
        text=res_text.text,
        entities=res_text.entities,
        reply_markup=reply_markup,
        parse_mode=None
    )
    await set_back_context(context, 'FORMA', res_text.text, reply_markup)
    return message


async def forward_message_to_admin(
        update: Update,
        context: 'ContextTypes.DEFAULT_TYPE',
        doc_type: str = "Квитанция"
) -> MessageId:
    ticket_ids = context.user_data['reserve_user_data']['ticket_ids']
    ticket_id = ticket_ids[0]
    reserve_user_data = context.user_data['reserve_user_data']
    promo_code = reserve_user_data.get('applied_promo_code')
    command = context.user_data['command']
    thread_id = None
    if 'reserve' in command:
        thread_id = (context.bot_data['dict_topics_name']
                     .get('Бронирования спектаклей', None))
        # TODO Переписать ключи словаря с топиками на использование enum
        if not thread_id:
            thread_id = (context.bot_data['dict_topics_name']
                         .get('Бронирование спектаклей', None))
    if 'studio' in command:
        thread_id = (context.bot_data['dict_topics_name']
                     .get('Бронирования студия', None))

    text = f'#Бронирование\n{doc_type} по билету: <code>{ticket_id}</code>\n'
    if promo_code:
        text += f'Применен промокод: <code>{promo_code}</code>\n\n'

    message_id = await update.effective_message.copy(
        chat_id=ADMIN_GROUP,
        caption=text,
        message_thread_id=thread_id
    )

    return message_id


async def send_by_ticket_info(update, context):
    await update.effective_chat.send_message(
        'Благодарим за ответы.\n\n'
        'Ожидайте подтверждение брони в течении 24 часов.\n'
        'Вам придет сообщение: "<b>Ваша бронь подтверждена</b>"\n\n'
        '<i>Если сообщение не поступит, напишите боту:</i>\n'
        '<code>Подтверждение не поступило</code>',
    )
    ticket_ids = context.user_data['reserve_user_data']['ticket_ids']
    ticket_id = ticket_ids[0]
    text = f'<b>Номер вашего билета <code>{ticket_id}</code></b><br><br>'
    text += '<b>❗️ Чек для входа не нужен.</b> Вход на спектакль — по спискам: назовите номер билета или данные человека, на которого он оформлен. Номер билета также указан в чеке об оплате.<br><br>'
    text += 'Если чек не пришёл на почту и нужен вам для личных целей, обратитесь к администратору или напишите боту: «Мне нужен чек». По возможности укажите номер билета.<br><br>'
    common_data = context.user_data.get('common_data', {})
    text += common_data.get('text_for_notification_massage', '')
    text += '__________<br>'
    refund = context.bot_data.get('settings', {}).get('REFUND_INFO', '')
    text += refund + '<br><br>'
    text += ('Задать вопросы можно в сообщениях группы<br>'
             'https://vk.com/baby_theater_domik')
    res_text = transform_html(text)
    message = await update.effective_chat.send_message(
            res_text.text, entities=res_text.entities, parse_mode=None)
    await message.pin()

    command = context.user_data['command']
    if command == 'reserve':
        await update.effective_chat.send_photo(photo=FILE_ID_RULES,
                                               caption='Правила театра')

    context.user_data['reserve_user_data']['flag_send_ticket_info'] = False


async def send_request_email(
        update: Update,
        context,
        message=None,
        allow_email_confirmation: bool = True,
        postfix_for_back: str = 'TICKET',
):
    if allow_email_confirmation:
        text = (
            'Напишите email, на него вам будет направлен чек после оплаты'
            '<br><br>')
        email = await db_postgres.get_email(
            context.session, update.effective_user.id)
    else:
        text = (
            'Платежная система не приняла указанный email. '
            'Введите другой адрес для чека после оплаты.<br><br>')
        email = None
    back_and_cancel_btn = add_btn_back_and_cancel(
        postfix_for_cancel=context.user_data['postfix_for_cancel'],
        postfix_for_back=postfix_for_back)

    email_confirm_btn, text = await create_email_confirm_btn(text, email)

    if email_confirm_btn:
        keyboard = [email_confirm_btn, back_and_cancel_btn]
    else:
        keyboard = [back_and_cancel_btn]

    reply_markup = InlineKeyboardMarkup(keyboard)
    res_text = transform_html(text)
    message_id = None
    try:
        if message is not None:
            message = await message.edit_text(
                text=res_text.text, entities=res_text.entities, parse_mode=None,
                reply_markup=reply_markup)
        else:
            message = await update.callback_query.edit_message_text(
                text=res_text.text, entities=res_text.entities, parse_mode=None,
                reply_markup=reply_markup)
        message_id = message.message_id
    except AttributeError as e:
        sub_hl_logger.error(e)

        if context.user_data['STATE'] == 'TICKET':
            message = await update.effective_message.edit_text(
                text=res_text.text, entities=res_text.entities, parse_mode=None,
                reply_markup=reply_markup)
            message_id = message.message_id
        if context.user_data['STATE'] == 'OFFER':
            message = await update.effective_chat.send_message(
                text=res_text.text, entities=res_text.entities, parse_mode=None,
                reply_markup=reply_markup)
            message_id = message.message_id

    context.user_data['reserve_user_data']['message_id'] = message_id
    return res_text.text, reply_markup


async def send_agreement(update, context):
    query = update.callback_query
    text = f'<i>{OFFER}</i>'
    keyboard = [add_btn_back_and_cancel(
        postfix_for_cancel=context.user_data['postfix_for_cancel'],
        postfix_for_back='TICKET')]
    inline_markup = InlineKeyboardMarkup(keyboard)
    inline_message = await query.edit_message_text(
        text=text, reply_markup=inline_markup)
    reply_markup = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton('Принимаю')]],
        one_time_keyboard=True,
        resize_keyboard=True
    )
    reply_message = await update.effective_chat.send_message(
        text='Если вы согласны нажмите внизу экрана\n'
             '⬇️⬇️⬇️️<b>Принимаю</b>⬇️⬇️⬇️️',
        reply_markup=reply_markup
    )

    reserve_user_data = context.user_data['reserve_user_data']
    reserve_user_data['message_id'] = inline_message.message_id
    reserve_user_data['accept_message_id'] = reply_message.message_id

    return text, inline_markup


async def send_message_about_list_waiting(update: Update, context):
    reserve_user_data = context.user_data['reserve_user_data']
    command = context.user_data.get('command', None)

    schedule_event_id = reserve_user_data['choose_schedule_event_id']
    schedule_event = await db_postgres.get_schedule_event(
        context.session, schedule_event_id)
    qty_child = schedule_event.qty_child_free_seat
    qty_adult = schedule_event.qty_adult_free_seat
    if int(qty_child) < 0:
        qty_child = 0
    if int(qty_adult) < 0:
        qty_adult = 0

    text = reserve_user_data['text_select_event']
    if command == 'reserve':
        text += ('К сожалению места уже забронировали и свободных мест<br>'
                 f' Осталось: '
                 f'<i>{qty_child} дет</i>'
                 f' | '
                 f'<i>{qty_adult} взр</i>'
                 f'<br><br>')
    text += ('⬇️Нажмите на одну из двух кнопок ниже, '
             'чтобы выбрать другое время '
             'или записаться в лист ожидания на эту дату и время⬇️')
    reply_keyboard = [
        ['Выбрать другое время'],
        ['Записаться в лист ожидания'],
    ]
    reply_markup = ReplyKeyboardMarkup(
        reply_keyboard,
        resize_keyboard=True,
        one_time_keyboard=True
    )

    res_text = transform_html(text)
    await update.effective_chat.send_message(
        text=res_text.text,
        entities=res_text.entities,
        parse_mode=None,
        reply_markup=reply_markup
    )


async def send_info_about_individual_ticket(update, context):
    query = update.callback_query
    text = ('Для оформления данного варианта обратитесь к Администратору:<br>'
            f'{context.bot_data['admin']['contacts_html']}')

    res_text = transform_html(text)
    await query.edit_message_text(
        text=res_text.text, entities=res_text.entities, parse_mode=None)
    sub_hl_logger.info(
        f'Обработчик завершился на этапе {context.user_data['STATE']}')
    context.user_data['common_data'].clear()
    context.user_data['reserve_user_data'].clear()


async def send_message_to_admin(chat_id, text, context, **kwargs):
    try:
        message = await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            **kwargs
        )
    except BadRequest as e:
        sub_hl_logger.error(e)
        user = context.user_data.get('user')
        sub_hl_logger.info(f"Для пользователя: {user.id}: {user.full_name}: "
                           f"сообщение на которое нужно ответить, удалено")
        kwargs_without_reply = {k: v for k, v in kwargs.items() if k != 'reply_to_message_id'}
        message = await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            **kwargs_without_reply
        )
    return message


@retry_on_timeout(retries=3, retry_delay=2.0)
async def _send_admin_message_with_retry(bot, *args, **kwargs):
    return await bot.send_message(*args, **kwargs)


async def send_approve_reject_message_to_admin_in_webhook(
        context,
        chat_id,
        message_id,
        ticket_ids,
        thread_id,
        callback_name
):
    user_data = context.application.user_data.get(int(chat_id)) if chat_id and int(chat_id) != 0 else None
    user = user_data.get('user') if user_data else None
    reserve_user_data = user_data.get('reserve_user_data', {}) if user_data else {}

    is_website = not message_id or int(message_id) == 0
    text = '#Бронирование #Сайт<br>' if is_website else '#Бронирование<br>'
    text += 'Платеж успешно обработан<br>'

    booking_details = await get_booking_admin_text(context, ticket_ids, user, user_data)
    text += booking_details + '<br><br>'

    for ticket_id in ticket_ids:
        text += f'#ticket_id <code>{ticket_id}</code>'

    reply_markup = create_approve_and_reject_replay(
        callback_name,
        f'{chat_id} {message_id}',
        extra_rows=build_receipt_button_row(ticket_ids[0]).inline_keyboard,
    )

    # Проверяем в БД, не было ли уже уведомления
    is_already_notified = False
    for t_id in ticket_ids:
        t = await db_postgres.get_ticket(context.session, t_id)
        if t and t.is_admin_notified:
            is_already_notified = True
            break

    if is_already_notified:
        return

    res_text = transform_html(text)
    await _send_admin_message_with_retry(
        context.bot,
        chat_id=ADMIN_GROUP,
        text=res_text.text,
        entities=res_text.entities,
        message_thread_id=thread_id,
        reply_markup=reply_markup,
        parse_mode=None
    )
    # Помечаем все билеты как "уведомленные" в БД
    for t_id in ticket_ids:
        await db_postgres.update_ticket(context.session, t_id, is_admin_notified=True)

    if reserve_user_data:
        reserve_user_data['admin_notified'] = True


async def get_booking_admin_text(
        context: ContextTypes.DEFAULT_TYPE,
        ticket_ids: list[int],
        user,
        user_data: dict,
        full_name: str | None = None,
) -> str:
    if user_data is None:
        user_data = {}

    ticket = await db_postgres.get_ticket(context.session, ticket_ids[0])

    # Восстановление данных если их нет в сессии
    if 'reserve_user_data' not in user_data or 'client_data' not in user_data['reserve_user_data']:
        user_data.setdefault('reserve_user_data', {})
        reserve_user_data = user_data['reserve_user_data']
        reserve_user_data['ticket_ids'] = ticket_ids
        reserve_user_data['chose_price'] = ticket.price
        reserve_user_data['chose_base_ticket_id'] = ticket.base_ticket_id
        reserve_user_data['choose_schedule_event_id'] = ticket.schedule_event_id

        if ticket.promo_id:
            reserve_user_data['applied_promo_id'] = ticket.promo_id
            promo = await db_postgres.get_promotion(context.session, ticket.promo_id)
            if promo:
                reserve_user_data['applied_promo_code'] = promo.code

        # Пытаемся найти всех людей, привязанных к билету
        people = []
        stmt = (
            select(db_postgres.Person)
            .join(db_postgres.PersonTicket)
            .where(db_postgres.PersonTicket.ticket_id == ticket_ids[0])
            .options(selectinload(db_postgres.Person.adult), selectinload(db_postgres.Person.child))
        )
        res = await context.session.execute(stmt)
        people = res.scalars().all()

        adult_name = 'Неизвестно'
        children_names = []

        for p in people:
            if p.age_type == db_postgres.AgeType.adult:
                adult_name = p.name or 'Неизвестно'
            elif p.age_type == db_postgres.AgeType.child:
                child_info = p.name or 'Без имени'
                if p.child and p.child.age:
                    child_info += f" {int(p.child.age)}"
                children_names.append(child_info)

        reserve_user_data['client_data'] = {
            'name_adult': adult_name,
        }
        reserve_user_data['original_child_text'] = ", ".join(children_names) if children_names else 'Не указано'

        # Восстанавливаем text_for_notification_massage для пользователя
        if 'common_data' not in user_data:
            user_data['common_data'] = {}

        try:
            text_select_event = await create_str_info_by_schedule_event_id(
                context, ticket.schedule_event_id)
            chose_base_ticket = await db_postgres.get_base_ticket(
                context.session, ticket.base_ticket_id)

            text_notification = (f'{text_select_event}\n'
                                 f'Вариант бронирования:\n'
                                 f'{chose_base_ticket.name} '
                                 f'{int(ticket.price)}руб\n')
            user_data['common_data']['text_for_notification_massage'] = text_notification
        except Exception as e:  # noqa: BLE001
            sub_hl_logger.error(f"Failed to restore text_for_notification_massage in get_booking_admin_text: {e}")
    else:
        reserve_user_data = user_data['reserve_user_data']

    original_child_text = reserve_user_data.get('original_child_text', 'Не указано')
    chose_price = reserve_user_data.get('chose_price', ticket.price)
    schedule_event_id = reserve_user_data.get('choose_schedule_event_id', ticket.schedule_event_id)

    schedule_event = await db_postgres.get_schedule_event(context.session, schedule_event_id)
    theater_event_id = reserve_user_data.get('choose_theater_event_id', schedule_event.theater_event_id)
    theater_event = await db_postgres.get_theater_event(context.session, theater_event_id)
    chose_base_ticket = await db_postgres.get_base_ticket(context.session, ticket.base_ticket_id)

    date_event, time_event = await get_formatted_date_and_time_of_event(schedule_event)

    price_to_pay = reserve_user_data.get('discounted_price', chose_price)
    promo_code = reserve_user_data.get('applied_promo_code')

    str_ticket_ids = ", ".join([f"<code>{i}</code>" for i in ticket_ids])

    # Контакты и источник — из единого хелпера
    contacts_block = format_ticket_contacts(ticket, full_name=full_name, html=True)

    text = f'{contacts_block}<br><br>'
    text += f'#Билеты {str_ticket_ids}<br>'
    text += f'#event_id <code>{schedule_event_id}</code><br>'
    text += f'{theater_event.name}<br>{date_event} в {time_event}<br>'
    text += f'{chose_base_ticket.name} {int(price_to_pay)}руб<br><br>'
    if promo_code:
        text += f'Применен промокод: <code>{promo_code}</code><br><br>'

    adult_name = reserve_user_data.get('client_data', {}).get('name_adult', 'Не указано')
    # Keep join's existing type check; an f-string would stringify invalid values.
    text += '<br>'.join([  # noqa: FLY002
        adult_name,
        original_child_text,
    ])
    return text
