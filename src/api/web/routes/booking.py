import asyncio
import bleach
import os
import time
import uuid
from datetime import timezone
from fastapi import APIRouter, Request, Depends, HTTPException, Form
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from yookassa import Payment

from ..config import MOSCOW_TZ, templates, settings
from ..deps import get_session
from ..logger import logger, PaymentLogContext
from ..services.metrics_service import metrics_service
from ..services.booking_service import (
    get_ticket_price_for_web,
    check_promo_restrictions_web,
    compute_discounted_price_web,
)
from api.receipt_service import get_ticket_receipt, ReceiptStatus
from db.models import ScheduleEvent, Adult, Child, Person, Ticket, PersonTicket, UserTicket
from db.enum import AgeType, AutoSendingTrigger, TicketStatus, UserRole, TicketSource
from db.db_postgres import (
    get_schedule_event,
    get_schedule_event_available_seats,
    get_base_tickets_by_event_or_all,
    get_promotion,
    get_user_by_phone,
    get_ticket,
    get_user,
    get_phone,
    get_email,
    get_adult_name,
    get_default_place,
    get_all_active_auto_sendings,
    create_booking_ticket,
    get_tickets_by_contacts,
)
from api.gspread_pub import (
    publish_write_data_reserve,
    publish_write_client_reserve,
    publish_update_ticket,
)
from api.yookassa_connect import create_param_payment
from utilities.utl_text import (
    extract_phone_number_from_text,
    check_email,
    check_phone_number,
    format_receipt_description,
)
from utilities.utl_place import effective_place
from settings.settings import DICT_CONVERT_WEEKDAY_NUMBER_TO_STR, SUBSCRIPTION_INFO_WEBSITE

router = APIRouter()

async def _get_booking_form_context(request: Request, s: ScheduleEvent, session: AsyncSession):
    t_e = s.theater_event
    base_tickets = await get_base_tickets_by_event_or_all(s, s.theater_event, s.type_event, session)
    
    dt = s.datetime_event
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt_moscow = dt.astimezone(MOSCOW_TZ)
    
    tickets_data = []
    has_season_tickets = False
    for bt in base_tickets:
        if not bt.flag_active:
            continue
        if bt.flag_season_ticket:
            has_season_tickets = True
        price = await get_ticket_price_for_web(session, bt, s, t_e)
        tickets_data.append({
            'id': bt.base_ticket_id,
            'name': bt.name,
            'price': price,
            'quality_of_children': bt.quality_of_children,
            'quality_of_adult': bt.quality_of_adult,
            'quality_of_add_adult': bt.quality_of_add_adult,
            'flag_season_ticket': bt.flag_season_ticket,
        })

    form_data = {}
    user_session = request.session.get('user')
    if user_session:
        user_id = user_session.get('id')
        user = await get_user(session, user_id)
        if user:
            phone = await get_phone(session, user_id)
            email = await get_email(session, user_id)
            adult_name = await get_adult_name(session, user_id)
            form_data = {
                'adult_name': adult_name or user_session.get('first_name'),
                'phone': phone or '',
                'email': email or user.email or '',
            }

    default_place = await get_default_place(session)
    place_obj = effective_place(s, default_place)

    return {
        'request': request,
        'event': {
            'id': t_e.id,
            'title': t_e.name,
        },
        'session': {
            'id': s.id,
            'date': dt_moscow.strftime('%d.%m.%Y'),
            'time': dt_moscow.strftime('%H:%M'),
            'free_seats_child': max(s.qty_child_free_seat or 0, 0),
            'free_seats_adult': max(s.qty_adult_free_seat or 0, 0),
            'place_name': place_obj.name,
            'place_address': place_obj.address,
            'link_on_yndx_maps': place_obj.link_on_yndx_maps,
            'link_about': place_obj.link_about,
        },
        'ticket_types': tickets_data,
        'has_season_tickets': has_season_tickets,
        'subscription_info_website': SUBSCRIPTION_INFO_WEBSITE,
        'form_data': form_data,
    }

@router.get('/booking/{schedule_id}')
async def show_booking_form(request: Request, schedule_id: int, session: AsyncSession = Depends(get_session)):
    s = await get_schedule_event(session, schedule_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Сеанс не найден")
    
    context = await _get_booking_form_context(request, s, session)
    return templates.TemplateResponse(
        request=request,
        name='booking_form.html',
        context=context,
    )

@router.post('/booking/{schedule_id}')
async def post_booking_form(
    request: Request,
    schedule_id: int,
    ticket_type: int = Form(...),
    adult_name: str = Form(...),
    phone: str = Form(...),
    email: str = Form(...),
    child_name: list[str] = Form(...),
    child_age: list[int] = Form(...),
    promo_code: str | None = Form(None),
    applied_promo_id: int | None = Form(None),
    session: AsyncSession = Depends(get_session)
):
    req_id = getattr(request.state, 'request_id', None)
    clean_phone = extract_phone_number_from_text(phone)
    if len(clean_phone) > 10:
        clean_phone = clean_phone[-10:]
    
    log_ctx = PaymentLogContext(
        request_id=req_id,
        schedule_id=schedule_id,
        ticket_id=None,
        phone=clean_phone
    )
    log_ctx.info("[1/5]", f"Form received & validated for schedule {schedule_id}. Promo: {promo_code}, adult: {adult_name}, email: {email}")

    phone = clean_phone

    # Validate Russian phone number (same logic as in the bot)
    if not check_phone_number(phone):
        log_ctx.warning("[1/5]", f"Invalid phone number: {phone}")
        context = await _get_booking_form_context(request, s, session)
        context.update({
            'error_message': f'Проверьте правильность 10 цифр после +7/8, определено: {phone}',
            'form_data': {
                'ticket_type': ticket_type,
                'adult_name': adult_name,
                'phone': phone,
                'email': email,
                'child_name': child_name,
                'child_age': child_age,
                'promo_code': promo_code,
                'applied_promo_id': applied_promo_id,
            }
        })
        return templates.TemplateResponse(request=request, name='booking_form.html', context=context, status_code=400)

    s = await get_schedule_event(session, schedule_id)
    if s is None:
        log_ctx.warning("[1/5]", f"Schedule event {schedule_id} not found")
        raise HTTPException(status_code=404, detail="Сеанс не найден")
    
    if not s.flag_turn_in_bot:
        log_ctx.warning("[1/5]", f"Schedule event {schedule_id} is turned off for bot/web")
        context = await _get_booking_form_context(request, s, session)
        context.update({
            'error_message': 'Извините, этот сеанс более не доступен для бронирования.',
            'form_data': {
                'ticket_type': ticket_type,
                'adult_name': adult_name,
                'phone': phone,
                'email': email,
                'child_name': child_name,
                'child_age': child_age,
                'promo_code': promo_code,
                'applied_promo_id': applied_promo_id,
            }
        })
        return templates.TemplateResponse(request=request, name='booking_form.html', context=context, status_code=400)
    
    t_e = s.theater_event
    if not check_email(email):
        log_ctx.warning("[1/5]", f"Invalid email format: {email}")
        context = await _get_booking_form_context(request, s, session)
        context.update({
            'error_message': 'Указан неверный формат email.',
            'form_data': {
                'ticket_type': ticket_type,
                'adult_name': adult_name,
                'phone': phone,
                'email': email,
                'child_name': child_name,
                'child_age': child_age,
                'promo_code': promo_code,
                'applied_promo_id': applied_promo_id,
            }
        })
        return templates.TemplateResponse(request=request, name='booking_form.html', context=context, status_code=400)
    
    if not t_e.flag_active_repertoire:
        log_ctx.warning("[1/5]", f"Theater event {t_e.id} is not active in repertoire")
        context = await _get_booking_form_context(request, s, session)
        context.update({
            'error_message': 'Извините, этот спектакль более не доступен для бронирования',
            'form_data': {
                'ticket_type': ticket_type,
                'adult_name': adult_name,
                'phone': phone,
                'email': email,
                'child_name': child_name,
                'child_age': child_age,
                'promo_code': promo_code,
                'applied_promo_id': applied_promo_id,
            }
        })
        return templates.TemplateResponse(request=request, name='booking_form.html', context=context, status_code=400)
    
    num_children = len(child_name)
    if s.qty_child_free_seat < num_children:
        log_ctx.warning("[1/5]", f"Not enough seats for schedule {schedule_id}. Requested: {num_children}, Available: {s.qty_child_free_seat}")
        context = await _get_booking_form_context(request, s, session)
        context.update({
            'error_message': f"Извините, осталось всего {max(s.qty_child_free_seat, 0)} детских мест",
            'form_data': {
                'ticket_type': ticket_type,
                'adult_name': adult_name,
                'phone': phone,
                'email': email,
                'child_name': child_name,
                'child_age': child_age,
                'promo_code': promo_code,
                'applied_promo_id': applied_promo_id,
            }
        })
        return templates.TemplateResponse(request=request, name='booking_form.html', context=context, status_code=400)

    base_tickets = await get_base_tickets_by_event_or_all(s, s.theater_event, s.type_event, session)
    ticket_type_obj = next((bt for bt in base_tickets if bt.base_ticket_id == ticket_type), None)
    if not ticket_type_obj:
        raise HTTPException(status_code=400, detail="Неверный тип билета")

    base_price = await get_ticket_price_for_web(session, ticket_type_obj, s, t_e)
    final_price = base_price
    promo_id = None
    if applied_promo_id:
        promo = await get_promotion(session, applied_promo_id)
        if promo:
            is_valid, _ = await check_promo_restrictions_web(promo, s.id, ticket_type, session)
            if is_valid and base_price >= promo.min_purchase_sum:
                final_price = await compute_discounted_price_web(base_price, promo)
                promo_id = promo.id

    # Конвертируем phone в int для хранения в Ticket
    phone_int = int(phone)

    user_session = request.session.get('user')
    found_chat_id = 0
    if user_session:
        found_chat_id = user_session.get('id', 0)
    else:
        found_user = await get_user_by_phone(session, phone)
        if found_user:
            if found_user.status and found_user.status.role == UserRole.ADMIN:
                found_chat_id = 0
            else:
                found_chat_id = found_user.user_id

    ticket = await create_booking_ticket(
        session,
        base_ticket_id=ticket_type,
        schedule_event_id=schedule_id,
        price=final_price,
        adult_name=adult_name,
        phone=phone_int,
        email=email,
        child_names=child_name if child_name else None,
        child_ages=child_age if child_age else None,
        promo_code=promo_code,
        promo_id=promo_id,
        found_chat_id=found_chat_id if found_chat_id else None,
    )

    q_child = ticket_type_obj.quality_of_children
    q_adult = ticket_type_obj.quality_of_adult
    q_add_adult = ticket_type_obj.quality_of_add_adult

    await session.commit()
    log_ctx.ticket_id = str(ticket.id)
    log_ctx.info("[2/5]", f"Seats locked & Ticket created in DB (ticket_id={ticket.id}, q_child={q_child}, q_adult={q_adult + q_add_adult})")
    
    try:
        seats = await get_schedule_event_available_seats(session, s.id)
        numbers = [seats['free_child'], seats['nonconfirm_child'], seats['free_adult'], seats['nonconfirm_adult']]
        await publish_write_data_reserve(settings.sheets.sheet_id_domik, s.id, numbers)
        
        reserve_user_data_gs = {
            'chose_price': final_price,
            'client_data': {
                'name_adult': adult_name,
                'phone': phone,
                'data_children': [[name, str(age)] for name, age in zip(child_name, child_age)]
            },
            'ticket_ids': [ticket.id],
            'choose_schedule_event_ids': [s.id],
        }
        await publish_write_client_reserve(
            settings.sheets.sheet_id_domik,
            reserve_user_data_gs,
            found_chat_id,
            ticket_type_obj.to_dto(),
            str(TicketStatus.CREATED.value)
        )
        log_ctx.info("[3/5]", f"NATS notification published for ticket {ticket.id}")
    except Exception as gs_err:
        log_ctx.error("[3/5]", f"Failed to publish gspread tasks: {gs_err}")

    dt_event = s.datetime_event.replace(tzinfo=timezone.utc).astimezone(MOSCOW_TZ)
    ticket_id = ticket.id
    ticket_name_for_desc = ticket_type_obj.name.split(' | ')[0]
    weekday = int(dt_event.strftime('%w'))
    date_event_str = (f"{dt_event.strftime('%d.%m ')}"
                  f"({DICT_CONVERT_WEEKDAY_NUMBER_TO_STR[weekday]})")
    time_event_str = dt_event.strftime('%H:%M')
    name_event = t_e.name

    default_place = await get_default_place(session)
    place_obj = effective_place(s, default_place)
    place_name = place_obj.name if place_obj else 'Домик'

    description = format_receipt_description(
        ticket_id=ticket_id,
        event_name=name_event,
        place_name=place_name,
        date_str=date_event_str,
        time_str=time_event_str,
        ticket_format=ticket_name_for_desc,
        max_len=128
    )

    base_return_url = settings.yookassa.return_url or str(request.url_for('show_payment_result'))
    sep = "&" if "?" in str(base_return_url) else "?"
    return_url = f"{base_return_url}{sep}ticket_id={ticket.id}"

    payment_params = create_param_payment(
        price=final_price,
        description=description,
        email=email,
        payment_method_type=settings.yookassa.payment_method_type,
        return_url=return_url,
        chat_id=found_chat_id,
        message_id=0,
        ticket_ids=str(ticket.id),
        choose_schedule_event_ids=str(s.id),
        command='reserve',
        promo_id=promo_id,
        source=TicketSource.WEBSITE.value,
    )

    idempotency_id = uuid.uuid4()
    log_ctx.info("[4/5]", f"YooKassa Payment.create called (idempotency_id={idempotency_id})")

    t_yoo0 = time.perf_counter()
    try:
        payment = await asyncio.wait_for(
            asyncio.to_thread(Payment.create, payment_params, idempotency_id),
            timeout=10.0
        )
        dur_yoo = (time.perf_counter() - t_yoo0) * 1000
        if hasattr(request.state, 'timings'):
            request.state.timings['yookassa'] = round(dur_yoo, 1)
        metrics_service.record_yookassa_call('success', dur_yoo / 1000.0)

        log_ctx.info("[5/5]", f"Redirect 303 to confirmation_url (payment_id={payment.id})")
        ticket.payment_id = payment.id
        await session.commit()

        # Store ticket_id in session for receipt lookup after payment
        request.session['web_ticket_id'] = ticket.id

        return RedirectResponse(url=payment.confirmation.confirmation_url, status_code=303)
    except asyncio.TimeoutError:
        dur_yoo = (time.perf_counter() - t_yoo0) * 1000
        if hasattr(request.state, 'timings'):
            request.state.timings['yookassa'] = round(dur_yoo, 1)
        metrics_service.record_yookassa_call('timeout', dur_yoo / 1000.0)
        log_ctx.error("[5/5]", "Payment failed rollback: YooKassa timeout (10s)")

        # Cancel ticket (dynamic seats will automatically free)
        ticket.status = TicketStatus.CANCELED
        await session.commit()

        try:
            await publish_update_ticket(settings.sheets.sheet_id_domik, ticket.id, TicketStatus.CANCELED.value)
            seats = await get_schedule_event_available_seats(session, s.id)
            numbers = [seats['free_child'], seats['nonconfirm_child'], seats['free_adult'], seats['nonconfirm_adult']]
            await publish_write_data_reserve(settings.sheets.sheet_id_domik, s.id, numbers)
        except Exception as gs_err:
            log_ctx.error("[5/5]", f"Failed to publish rollback to gspread: {gs_err}")

        context = await _get_booking_form_context(request, s, session)
        context.update({
            'error_message': 'Сервис оплаты временно недоступен (тайм-аут). Места освобождены. Пожалуйста, попробуйте еще раз.',
            'form_data': {
                'ticket_type': ticket_type,
                'adult_name': adult_name,
                'phone': phone,
                'email': email,
                'child_name': child_name,
                'child_age': child_age,
                'promo_code': promo_code,
                'applied_promo_id': applied_promo_id,
            }
        })
        return templates.TemplateResponse(request=request, name='booking_form.html', context=context, status_code=504)
    except Exception as pay_err:
        dur_yoo = (time.perf_counter() - t_yoo0) * 1000
        if hasattr(request.state, 'timings'):
            request.state.timings['yookassa'] = round(dur_yoo, 1)
        metrics_service.record_yookassa_call('error', dur_yoo / 1000.0)
        log_ctx.exception("[5/5]", f"Payment failed rollback: {pay_err}")

        # Cancel ticket (dynamic seats will automatically free)
        ticket.status = TicketStatus.CANCELED
        await session.commit()

        try:
            await publish_update_ticket(settings.sheets.sheet_id_domik, ticket.id, TicketStatus.CANCELED.value)
            seats = await get_schedule_event_available_seats(session, s.id)
            numbers = [seats['free_child'], seats['nonconfirm_child'], seats['free_adult'], seats['nonconfirm_adult']]
            await publish_write_data_reserve(settings.sheets.sheet_id_domik, s.id, numbers)
        except Exception as gs_err:
            log_ctx.error("[5/5]", f"Failed to publish rollback to gspread: {gs_err}")

        context = await _get_booking_form_context(request, s, session)
        context.update({
            'error_message': 'Ошибка при создании платежа. Места освобождены. Пожалуйста, попробуйте еще раз.',
            'form_data': {
                'ticket_type': ticket_type,
                'adult_name': adult_name,
                'phone': phone,
                'email': email,
                'child_name': child_name,
                'child_age': child_age,
                'promo_code': promo_code,
                'applied_promo_id': applied_promo_id,
            }
        })
        return templates.TemplateResponse(request=request, name='booking_form.html', context=context, status_code=500)


@router.get('/payment-result')
async def show_payment_result(
    request: Request,
    status: str = 'success',
    ticket_id: int | None = None,
    session: AsyncSession = Depends(get_session)
):
    req_id = getattr(request.state, 'request_id', None)
    log_ctx = PaymentLogContext(request_id=req_id, ticket_id=ticket_id)
    log_ctx.info("PAYMENT_RESULT", f"Checking payment status for ticket_id={ticket_id}, status_param={status}")

    is_success = False
    schedule_id = None
    confirmation_url = None

    if ticket_id:
        ticket = await get_ticket(session, ticket_id)
        if ticket:
            schedule_id = ticket.schedule_event_id
            if ticket.status == TicketStatus.PAID:
                is_success = True
            elif ticket.payment_id:
                try:
                    payment = await asyncio.wait_for(
                        asyncio.to_thread(Payment.find_one, ticket.payment_id),
                        timeout=10.0
                    )
                    if payment.status == 'succeeded':
                        is_success = True
                    elif payment.status == 'pending':
                        if hasattr(payment, 'confirmation') and hasattr(payment.confirmation, 'confirmation_url'):
                            confirmation_url = payment.confirmation.confirmation_url
                except Exception as e:
                    log_ctx.error("PAYMENT_RESULT", f"Error checking payment status for ticket {ticket_id}: {e}")
                    is_success = (status.lower() == 'success')
        else:
            is_success = (status.lower() == 'success')
    else:
        is_success = (status.lower() == 'success')

    # Load PAYMENT auto-sendings for website display
    payment_sendings = []
    if is_success and schedule_id:
        try:
            sendings = await get_all_active_auto_sendings(
                session, trigger=AutoSendingTrigger.PAYMENT)
            # Filter: send_via_website=True and matching theater event
            schedule_event = await get_schedule_event(session, schedule_id)
            if schedule_event:
                theater_event_id = schedule_event.theater_event_id
                # Prefer theater-specific, then general (theater_event_id IS NULL)
                specific = [s for s in sendings
                            if s.theater_event_id == theater_event_id
                            and s.send_via_website]
                if specific:
                    payment_sendings = specific
                else:
                    general = [s for s in sendings
                               if s.theater_event_id is None
                               and s.send_via_website]
                    payment_sendings = general
        except Exception as e:
            logger.error(f"Failed to load payment auto-sendings: {e}")

    # Sanitize sending text for safe HTML rendering (XSS protection)
    # Build a clean copy to avoid mutating ORM objects
    ALLOWED_HTML_TAGS = {'b', 'i', 'strong', 'em', 'br', 'p', 'ul', 'ol', 'li', 'a'}
    sanitized_sendings = []
    for sending in payment_sendings:
        sanitized_text = bleach.clean(sending.text, tags=ALLOWED_HTML_TAGS, strip=True)
        sanitized_sendings.append((sending, sanitized_text))

    # Receipt lookup: only for the session-owned ticket with confirmed payment
    receipt_ofd_url = None
    receipt_unavailable = False
    session_ticket_id = request.session.get('web_ticket_id')
    session_secret = os.getenv('WEB_SESSION_SECRET', 'web-preview-secret-key')
    has_secure_session = session_secret != 'web-preview-secret-key'

    if is_success and session_ticket_id and has_secure_session:
        # Only look up receipt if the session ticket matches the URL ticket_id
        # (or if no URL ticket_id, use session ticket)
        lookup_ticket_id = ticket_id if ticket_id == session_ticket_id else session_ticket_id
        try:
            receipt_info = await get_ticket_receipt(session, lookup_ticket_id)
            if receipt_info.status == ReceiptStatus.READY and receipt_info.ofd_url:
                receipt_ofd_url = receipt_info.ofd_url
            else:
                receipt_unavailable = True
        except Exception as e:
            log_ctx.error("PAYMENT_RESULT", f"Receipt check failed (non-fatal): {e}")
            receipt_unavailable = True
    elif is_success and session_ticket_id and not has_secure_session:
        logger.warning(
            "Receipt not shown: WEB_SESSION_SECRET is using default value. "
            "Set a secure secret to enable receipt display."
        )

    return templates.TemplateResponse(
        request=request,
        name='payment_result.html',
        context={
            'is_success': is_success,
            'ticket_id': ticket_id,
            'schedule_id': schedule_id,
            'confirmation_url': confirmation_url,
            'payment_sendings': payment_sendings,
            'sanitized_sendings': sanitized_sendings,
            'receipt_ofd_url': receipt_ofd_url,
            'receipt_unavailable': receipt_unavailable,
        },
    )


# ─── My Tickets page (/tickets) ──────────────────────────────────────────

@router.get('/tickets')
async def show_my_tickets_page(request: Request):
    """Display the My Tickets search form."""
    response = templates.TemplateResponse(
        request=request,
        name='my_tickets.html',
        context={'request': request},
    )
    response.headers['Cache-Control'] = 'no-store'
    return response


@router.post('/tickets')
async def search_my_tickets(
    request: Request,
    session: AsyncSession = Depends(get_session),
    search_type: str = Form('number'),
    ticket_number: int | None = Form(None),
    email: str | None = Form(None),
    phone: str | None = Form(None),
):
    """Search tickets by number or by email+phone contacts."""
    tickets_result = []
    truncated = False
    not_found_message = None

    if search_type == 'number' and ticket_number is not None:
        # Search by ticket number — any status, any date
        ticket = await get_ticket(session, ticket_number)
        if ticket:
            tickets_result = [ticket]
        else:
            not_found_message = 'number'
    elif search_type == 'contacts':
        # Search by email + phone
        clean_phone = extract_phone_number_from_text(phone or '')
        if len(clean_phone) > 10:
            clean_phone = clean_phone[-10:]
        if clean_phone and email:
            try:
                phone_int = int(clean_phone)
            except ValueError:
                phone_int = None

            if phone_int and email:
                tickets_result = await get_tickets_by_contacts(
                    session, email=email, phone=phone_int, limit=50
                )
                truncated = len(tickets_result) >= 50
                if not tickets_result:
                    not_found_message = 'contacts'

    # Build safe context for template — no confidential data
    default_place = await get_default_place(session)
    ticket_cards = []
    for t in tickets_result:
        se = t.schedule_event
        if se is None:
            continue
        dt = se.datetime_event
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt_moscow = dt.astimezone(MOSCOW_TZ)
        place_obj = effective_place(se, default_place) if default_place else None
        bt = t.base_ticket
        ticket_cards.append({
            'id': t.id,
            'status': t.status.value if t.status else '',
            'theater_event_name': se.theater_event.name if se.theater_event else '',
            'date': dt_moscow.strftime('%d.%m.%Y'),
            'time': dt_moscow.strftime('%H:%M'),
            'place_name': place_obj.name if place_obj else '',
            'ticket_type_name': bt.name if bt else '',
            'capacity_adult': (bt.quality_of_adult + bt.quality_of_add_adult) if bt else 0,
            'capacity_child': bt.quality_of_children if bt else 0,
        })

    response = templates.TemplateResponse(
        request=request,
        name='my_tickets.html',
        context={
            'request': request,
            'ticket_cards': ticket_cards,
            'truncated': truncated,
            'not_found': not_found_message,
            'form_data': {
                'search_type': search_type,
                'ticket_number': ticket_number,
                'email': email,
                'phone': phone,
            } if not_found_message else None,
        },
    )
    response.headers['Cache-Control'] = 'no-store'
    return response
