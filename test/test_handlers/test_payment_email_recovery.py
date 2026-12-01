import asyncio
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from requests.exceptions import ConnectionError
from yookassa.domain.exceptions.bad_request_error import BadRequestError

from handlers import sub_hl
from handlers.reserve import payment as reserve_payment


def test_payment_error_classification_and_idempotency_key_policy():
    assert sub_hl.classify_payment_error(
        ValueError('Invalid email value type')) == 'local_validation'
    assert sub_hl.classify_payment_error(
        ValueError('unrelated')) == 'other'
    assert sub_hl.classify_payment_error(
        BadRequestError({'description': 'bad request'})) == 'http_400'
    assert sub_hl.classify_payment_error(TimeoutError()) == 'indeterminate'
    assert sub_hl.classify_payment_error(
        ConnectionError()) == 'indeterminate'

    original_key = uuid.uuid4()
    local_attempt = {
        'payment_params': {'email': 'old@example.com'},
        'idempotency_id': original_key,
        'last_error': 'local_validation',
    }
    sub_hl.update_payment_attempt_params(
        local_attempt, {'email': 'new@example.com'})
    assert local_attempt['idempotency_id'] == original_key

    bad_request_attempt = {
        'payment_params': {'email': 'old@example.com'},
        'idempotency_id': original_key,
        'last_error': 'http_400',
    }
    sub_hl.update_payment_attempt_params(
        bad_request_attempt, {'email': 'new@example.com'})
    assert bad_request_attempt['idempotency_id'] != original_key

    uncertain_attempt = {
        'payment_params': {'email': 'old@example.com'},
        'idempotency_id': original_key,
        'last_error': 'indeterminate',
    }
    with pytest.raises(RuntimeError):
        sub_hl.update_payment_attempt_params(
            uncertain_attempt, {'email': 'new@example.com'})


def test_retry_payment_reuses_attempt_without_recreating_reservation(monkeypatch):
    async def run():
        message = MagicMock()
        message.message_id = 321
        message.edit_text = AsyncMock()

        query = MagicMock()
        query.answer = AsyncMock()
        query.edit_message_reply_markup = AsyncMock()
        query.message = message

        update = MagicMock()
        update.callback_query = query
        update.effective_chat.id = 123
        update.effective_chat.send_action = AsyncMock()

        context = MagicMock()
        context.session = object()
        context.user_data = {
            'command': 'reserve',
            'postfix_for_cancel': 'RESERVE',
            'common_data': {},
            'reserve_user_data': {
                'ticket_ids': [11, 12],
                'applied_promo_id': None,
            },
            sub_hl.PAYMENT_ATTEMPT_KEY: {
                'ticket_ids': [11, 12],
                'payment_params': {'metadata': {'ticket_ids': '11|12'}},
                'idempotency_id': uuid.uuid4(),
                'last_error': 'indeterminate',
            },
        }
        context.bot_data = {'settings': {}}

        attempt = context.user_data[sub_hl.PAYMENT_ATTEMPT_KEY]
        payment = MagicMock()
        payment.id = 'payment-id'
        payment.confirmation.confirmation_url = 'https://yookassa.test/pay'
        create_calls = []

        def fake_create(params, idempotency_id):
            create_calls.append((params, idempotency_id))
            return payment

        monkeypatch.setattr(sub_hl.Payment, 'create', fake_create)
        update_ticket = AsyncMock()
        monkeypatch.setattr(sub_hl.db_postgres, 'update_ticket', update_ticket)

        ticket_creation = AsyncMock(
            side_effect=AssertionError('retry must not create tickets'))
        reserve_write = AsyncMock(
            side_effect=AssertionError('retry must not rewrite booking'))
        seat_update = AsyncMock(
            side_effect=AssertionError('retry must not change reserved seats'))
        monkeypatch.setattr(sub_hl, 'create_tickets_and_people', ticket_creation)
        monkeypatch.setattr(sub_hl, 'publish_write_client_reserve', reserve_write)
        monkeypatch.setattr(
            sub_hl, 'decrease_free_and_increase_nonconfirm_seat', seat_update)

        result = await reserve_payment.retry_payment(update, context)

        assert result == 'PAID'
        assert create_calls == [
            (attempt['payment_params'], attempt['idempotency_id'])]
        update_ticket.assert_awaited_once_with(
            context.session,
            11,
            payment_id='payment-id',
            idempotency_id=attempt['idempotency_id'],
        )
        ticket_creation.assert_not_awaited()
        reserve_write.assert_not_awaited()
        seat_update.assert_not_awaited()
        assert message.edit_text.await_args.kwargs['reply_markup'].inline_keyboard[0][0].url == (
            'https://yookassa.test/pay')

    asyncio.run(run())


def test_retry_payment_without_saved_attempt_does_not_restart_booking(monkeypatch):
    async def run():
        query = MagicMock()
        query.answer = AsyncMock()
        query.edit_message_reply_markup = AsyncMock()
        update = MagicMock()
        update.callback_query = query
        update.effective_chat.send_message = AsyncMock()
        context = MagicMock()
        context.user_data = {}

        create_payment = MagicMock()
        monkeypatch.setattr(sub_hl.Payment, 'create', create_payment)
        create_tickets = AsyncMock()
        monkeypatch.setattr(sub_hl, 'create_tickets_and_people', create_tickets)

        result = await reserve_payment.retry_payment(update, context)

        assert result == reserve_payment.ConversationHandler.END
        update.effective_chat.send_message.assert_awaited_once()
        create_payment.assert_not_called()
        create_tickets.assert_not_awaited()

    asyncio.run(run())


def test_initial_payment_saves_attempt_before_calling_yookassa(monkeypatch):
    async def run():
        message = MagicMock()
        message.message_id = 321
        message.edit_text = AsyncMock()

        update = MagicMock()
        update.effective_chat.id = 123
        update.effective_chat.send_action = AsyncMock()
        update.effective_user.id = 456

        reserve_user_data = {
            'chose_price': 2000,
            'chose_base_ticket_id': 3,
            'choose_schedule_event_id': 4,
            'choose_theater_event_id': 5,
            'buyer_email': 'buyer@example.com',
        }
        context = MagicMock()
        context.session = object()
        context.bot.send_message = AsyncMock(return_value=message)
        context.config.sheets.sheet_id_domik = 'sheet-id'
        context.config.yookassa.payment_method_type = 'sbp'
        context.user_data = {
            'command': 'reserve',
            'postfix_for_cancel': 'RESERVE',
            'reserve_user_data': reserve_user_data,
        }

        schedule_event = MagicMock()
        theater_event = MagicMock()
        theater_event.name = 'Show'
        base_ticket = MagicMock()
        base_ticket.name = 'Adult | Standard'
        base_ticket.to_dto.return_value = {}
        payment_params = {'metadata': {'ticket_ids': '11|12'}}

        monkeypatch.setattr(
            sub_hl.db_postgres, 'get_schedule_event',
            AsyncMock(return_value=schedule_event))
        monkeypatch.setattr(
            sub_hl.db_postgres, 'get_theater_event',
            AsyncMock(return_value=theater_event))
        monkeypatch.setattr(
            sub_hl, 'get_formatted_date_and_time_of_event',
            AsyncMock(return_value=('date', 'time')))
        monkeypatch.setattr(
            sub_hl.db_postgres, 'get_base_ticket',
            AsyncMock(return_value=base_ticket))
        monkeypatch.setattr(
            sub_hl, 'get_schedule_event_ids_studio',
            AsyncMock(return_value=[4]))
        create_tickets = AsyncMock(return_value=[11, 12])
        monkeypatch.setattr(sub_hl, 'create_tickets_and_people', create_tickets)
        monkeypatch.setattr(
            sub_hl, 'publish_write_client_reserve', AsyncMock())
        monkeypatch.setattr(
            sub_hl, 'decrease_free_and_increase_nonconfirm_seat',
            AsyncMock(return_value=True))
        monkeypatch.setattr(
            sub_hl.db_postgres, 'get_default_place', AsyncMock(return_value=None))
        place = MagicMock()
        place.name = 'Hall'
        monkeypatch.setattr(sub_hl, 'effective_place', lambda *_: place)
        monkeypatch.setattr(sub_hl, 'format_receipt_description', lambda **_: 'desc')
        monkeypatch.setattr(
            sub_hl, 'create_param_payment', lambda **_: payment_params)

        captured_request = {}

        def fake_create(params, idempotency_id):
            payment_attempt = context.user_data[sub_hl.PAYMENT_ATTEMPT_KEY]
            captured_request['params'] = params
            captured_request['idempotency_id'] = idempotency_id
            assert payment_attempt['ticket_ids'] == [11, 12]
            assert payment_attempt['payment_params'] is params
            assert payment_attempt['idempotency_id'] == idempotency_id
            raise TimeoutError('response timed out')

        monkeypatch.setattr(sub_hl.Payment, 'create', fake_create)

        result = await sub_hl.create_and_send_payment(update, context)

        assert result == 'CONFIRM_RESERVATION'
        assert captured_request['params'] is payment_params
        assert context.user_data[sub_hl.PAYMENT_ATTEMPT_KEY]['last_error'] == (
            'indeterminate')
        assert reserve_user_data['ticket_ids'] == [11, 12]
        create_tickets.assert_awaited_once()

    asyncio.run(run())