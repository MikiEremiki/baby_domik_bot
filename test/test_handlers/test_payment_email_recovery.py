import asyncio
import importlib
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from requests.exceptions import ConnectionError
from yookassa.domain.exceptions.bad_request_error import BadRequestError

from handlers import sub_hl
from handlers.reserve import input as reserve_input
from handlers.reserve import payment as reserve_payment

reserve_conv_module = importlib.import_module('conv_hl.reserve_conv_hl')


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
    with pytest.raises(RuntimeError):
        sub_hl.update_payment_attempt_params(
            bad_request_attempt, {'email': 'new@example.com'})
    assert bad_request_attempt['payment_params'] == {
        'email': 'old@example.com'}
    assert bad_request_attempt['idempotency_id'] == original_key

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


def test_fresh_payment_replaces_attempt_with_new_ticket_ids_and_key(monkeypatch):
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
            'ticket_ids': [1, 2],
        }
        original_key = uuid.uuid4()
        context = MagicMock()
        context.session = object()
        context.bot.send_message = AsyncMock(return_value=message)
        context.config.sheets.sheet_id_domik = 'sheet-id'
        context.config.yookassa.payment_method_type = 'sbp'
        context.user_data = {
            'command': 'reserve',
            'postfix_for_cancel': 'RESERVE',
            'reserve_user_data': reserve_user_data,
            sub_hl.PAYMENT_ATTEMPT_KEY: {
                'ticket_ids': [1, 2],
                'payment_params': {'metadata': {'ticket_ids': '1|2'}},
                'idempotency_id': original_key,
                'last_error': 'http_400',
            },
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
            assert idempotency_id != original_key
            raise TimeoutError('response timed out')

        monkeypatch.setattr(sub_hl.Payment, 'create', fake_create)

        result = await sub_hl.create_and_send_payment(update, context)

        assert result == 'CONFIRM_RESERVATION'
        assert captured_request['params'] is payment_params
        assert context.user_data[sub_hl.PAYMENT_ATTEMPT_KEY]['last_error'] == (
            'indeterminate')
        assert reserve_user_data['ticket_ids'] == [11, 12]
        assert context.user_data[sub_hl.PAYMENT_ATTEMPT_KEY][
            'idempotency_id'] != original_key
        create_tickets.assert_awaited_once()

    asyncio.run(run())


def test_email_rejection_detection_only_accepts_confirmed_email_errors():
    assert sub_hl.is_email_rejection_error(
        ValueError('Invalid email value type'))
    assert not sub_hl.is_email_rejection_error(ValueError('unrelated'))
    assert sub_hl.is_email_rejection_error(BadRequestError({
        'description': 'Invalid email address',
        'parameter': 'receipt.customer.email',
    }))
    assert not sub_hl.is_email_rejection_error(BadRequestError({
        'description': 'Invalid amount',
        'parameter': 'amount.value',
    }))


@pytest.mark.parametrize(
    ('error', 'expected_state', 'expected_error_kind'),
    [
        (ValueError('Invalid email value type'), 'EMAIL', 'local_validation'),
        (
            BadRequestError({
                'description': 'Invalid email address',
                'parameter': 'receipt.customer.email',
            }),
            'EMAIL',
            'http_400',
        ),
        (ValueError('unrelated'), None, 'other'),
        (
            BadRequestError({
                'description': 'Invalid amount',
                'parameter': 'amount.value',
            }),
            None,
            'http_400',
        ),
    ],
)
def test_payment_email_recovery_starts_only_for_confirmed_email_rejection(
        monkeypatch, error, expected_state, expected_error_kind):
    async def run():
        message = MagicMock()
        message.message_id = 321
        message.edit_text = AsyncMock(return_value=message)
        update = MagicMock()
        update.effective_user.id = 456
        update.effective_chat.id = 123
        update.callback_query = None
        context = MagicMock()
        context.session = object()
        context.user_data = {
            'command': 'reserve',
            'STATE': 'CONFIRM_RESERVATION',
            'postfix_for_cancel': 'RESERVE',
            'reserve_user_data': {'ticket_ids': [11]},
            sub_hl.PAYMENT_EMAIL_RECOVERY_KEY: {
                'rejected_email': 'old@example.com',
            },
        }
        attempt = {
            'ticket_ids': [11],
            'payment_params': {
                'receipt': {'customer': {'email': 'old@example.com'}},
            },
            'idempotency_id': uuid.uuid4(),
        }
        context.user_data[sub_hl.PAYMENT_ATTEMPT_KEY] = attempt

        def fake_create(*_):
            raise error

        monkeypatch.setattr(sub_hl.Payment, 'create', fake_create)
        set_back_context = AsyncMock()
        monkeypatch.setattr(sub_hl, 'set_back_context', set_back_context)

        if expected_state is None:
            if isinstance(error, BadRequestError):
                expected_exception = BadRequestError
                error_match = None
            else:
                expected_exception = ValueError
                error_match = 'Проблема с созданием платежа'
            with pytest.raises(expected_exception, match=error_match):
                await sub_hl._send_payment_attempt(update, context, message, attempt)
            assert sub_hl.PAYMENT_EMAIL_RECOVERY_KEY not in context.user_data
        else:
            result = await sub_hl._send_payment_attempt(
                update, context, message, attempt)
            assert result == expected_state
            recovery = context.user_data[sub_hl.PAYMENT_EMAIL_RECOVERY_KEY]
            assert recovery['rejected_email'] == 'old@example.com'
            assert attempt['last_error'] == expected_error_kind
            prompt = message.edit_text.await_args.kwargs
            assert 'old@example.com' not in prompt['text']
            confirm_buttons = [
                button
                for row in prompt['reply_markup'].inline_keyboard
                for button in row
                if button.callback_data
                and button.callback_data.startswith('email_confirm|')
            ]
            assert not confirm_buttons
            back_buttons = [
                button
                for row in prompt['reply_markup'].inline_keyboard
                for button in row
                if button.callback_data
                and button.callback_data.startswith('Назад-')
            ]
            assert [button.callback_data for button in back_buttons] == [
                'Назад-CONFIRM_RESERVATION']
            set_back_context.assert_awaited_once()

    asyncio.run(run())


def test_email_input_dispatches_to_recovery_only_with_marker(monkeypatch):
    async def run():
        regular_handler = AsyncMock(return_value='FORMA')
        recovery_handler = AsyncMock(return_value='PAID')
        monkeypatch.setattr(
            reserve_conv_module.reserve_hl, 'get_email', regular_handler)
        monkeypatch.setattr(
            reserve_conv_module,
            'recover_payment_email',
            recovery_handler,
        )
        update = MagicMock()
        context = MagicMock()
        context.user_data = {}

        assert await reserve_conv_module._email_input(update, context) == 'FORMA'
        regular_handler.assert_awaited_once_with(update, context)
        recovery_handler.assert_not_awaited()

        context.user_data[sub_hl.PAYMENT_EMAIL_RECOVERY_KEY] = {
            'rejected_email': 'old@example.com',
        }
        assert await reserve_conv_module._email_input(update, context) == 'PAID'
        recovery_handler.assert_awaited_once_with(update, context)

    asyncio.run(run())


def test_back_from_payment_email_preserves_attempt_context(monkeypatch):
    async def run():
        back_handler = AsyncMock(return_value='CONFIRM_RESERVATION')
        monkeypatch.setattr(reserve_conv_module.main_hl, 'back', back_handler)
        query = MagicMock()
        query.data = 'Назад-CONFIRM_RESERVATION'
        update = MagicMock()
        update.callback_query = query
        context = MagicMock()
        payment_attempt = {
            'ticket_ids': [11, 12],
            'idempotency_id': uuid.uuid4(),
        }
        recovery = {'rejected_email': 'old@example.com'}
        context.user_data = {
            sub_hl.PAYMENT_EMAIL_RECOVERY_KEY: recovery,
            sub_hl.PAYMENT_ATTEMPT_KEY: payment_attempt,
        }

        result = await reserve_conv_module._email_back(update, context)

        assert result == 'CONFIRM_RESERVATION'
        assert context.user_data[sub_hl.PAYMENT_EMAIL_RECOVERY_KEY] is recovery
        assert context.user_data[sub_hl.PAYMENT_ATTEMPT_KEY] is payment_attempt
        back_handler.assert_awaited_once_with(update, context)

    asyncio.run(run())


def test_confirm_go_pay_resumes_email_recovery_without_recreating_booking(
        monkeypatch):
    async def run():
        query = MagicMock()
        query.answer = AsyncMock()
        update = MagicMock()
        update.callback_query = query
        context = MagicMock()
        context.user_data = {
            'command': 'reserve',
            sub_hl.PAYMENT_EMAIL_RECOVERY_KEY: {
                'rejected_email': 'old@example.com',
            },
            sub_hl.PAYMENT_ATTEMPT_KEY: {
                'ticket_ids': [11, 12],
                'idempotency_id': uuid.uuid4(),
            },
        }
        resume_recovery = AsyncMock(return_value='EMAIL')
        regular_payment = AsyncMock(return_value='PAID')
        monkeypatch.setattr(
            reserve_conv_module,
            'resume_payment_email_recovery',
            resume_recovery,
            raising=False,
        )
        monkeypatch.setattr(
            reserve_conv_module.reserve_hl,
            'confirm_go_pay',
            regular_payment,
        )

        result = await reserve_conv_module._confirm_go_pay(update, context)

        assert result == 'EMAIL'
        query.answer.assert_awaited_once_with()
        resume_recovery.assert_awaited_once_with(update, context)
        regular_payment.assert_not_awaited()

    asyncio.run(run())


def test_resume_payment_email_recovery_reuses_saved_attempt(monkeypatch):
    async def run():
        update, context, payment_attempt, _ = _make_email_recovery_state()
        query = MagicMock()
        query.message = MagicMock()
        update.callback_query = query
        start_recovery = AsyncMock(return_value='EMAIL')
        monkeypatch.setattr(
            sub_hl, '_start_payment_email_recovery', start_recovery)

        result = await sub_hl.resume_payment_email_recovery(update, context)

        assert result == 'EMAIL'
        start_recovery.assert_awaited_once_with(
            update, context, query.message, payment_attempt)
        assert context.user_data[sub_hl.PAYMENT_ATTEMPT_KEY] is payment_attempt
        assert payment_attempt['ticket_ids'] == [11, 12]

    asyncio.run(run())


def _make_email_recovery_state(email='old@example.com', callback_data=None):
    payment_message = MagicMock()
    payment_message.message_id = 654
    payment_message.edit_text = AsyncMock(return_value=payment_message)

    update = MagicMock()
    update.effective_user.id = 456
    update.effective_chat.id = 123
    update.effective_chat.send_message = AsyncMock(
        return_value=payment_message)
    update.effective_message.text = email
    update.effective_message.entities = []
    update.callback_query = None
    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.message = payment_message
        query.answer = AsyncMock()
        update.callback_query = query

    payment_attempt = {
        'ticket_ids': [11, 12],
        'payment_params': {
            'receipt': {'customer': {'email': 'old@example.com'}},
            'metadata': {'ticket_ids': '11|12'},
        },
        'idempotency_id': uuid.uuid4(),
        'last_error': 'local_validation',
    }
    context = MagicMock()
    context.session = object()
    context.bot.edit_message_reply_markup = AsyncMock()
    context.user_data = {
        'command': 'reserve',
        'STATE': 'EMAIL',
        'postfix_for_cancel': 'RESERVE',
        'reserve_user_data': {
            'ticket_ids': [11, 12],
            'buyer_email': 'old@example.com',
            'message_id': 321,
        },
        sub_hl.PAYMENT_ATTEMPT_KEY: payment_attempt,
        sub_hl.PAYMENT_EMAIL_RECOVERY_KEY: {
            'rejected_email': 'old@example.com',
        },
    }
    return update, context, payment_attempt, payment_message


@pytest.mark.parametrize('use_callback', [False, True])
def test_payment_email_recovery_updates_profile_tickets_and_retries_only_payment(
        monkeypatch, use_callback):
    async def run():
        callback_data = (
            'intent|email_confirm|new@example.com' if use_callback else None)
        update, context, payment_attempt, payment_message = (
            _make_email_recovery_state(
                email=(
                    'ignored@example.net' if use_callback
                    else '  NEW@EXAMPLE.COM  '
                ),
                callback_data=callback_data,
            ))
        original_key = payment_attempt['idempotency_id']
        update_user = AsyncMock()
        update_ticket = AsyncMock()
        monkeypatch.setattr(
            reserve_payment.db_postgres, 'update_user', update_user)
        monkeypatch.setattr(
            reserve_payment.db_postgres, 'update_ticket', update_ticket)
        send_attempt = AsyncMock(return_value='PAID')
        monkeypatch.setattr(sub_hl, '_send_payment_attempt', send_attempt)
        create_tickets = AsyncMock()
        booking_write = AsyncMock()
        seat_update = AsyncMock()
        monkeypatch.setattr(sub_hl, 'create_tickets_and_people', create_tickets)
        monkeypatch.setattr(sub_hl, 'publish_write_client_reserve', booking_write)
        monkeypatch.setattr(
            sub_hl, 'decrease_free_and_increase_nonconfirm_seat', seat_update)

        result = await reserve_input.recover_payment_email(update, context)

        assert result == 'PAID'
        assert context.user_data['reserve_user_data']['buyer_email'] == (
            'new@example.com')
        update_user.assert_awaited_once_with(
            session=context.session,
            user_id=update.effective_user.id,
            email='new@example.com',
        )
        assert [call.args[1] for call in update_ticket.await_args_list[:2]] == [
            11, 12]
        assert all(
            call.kwargs == {'email': 'new@example.com'}
            for call in update_ticket.await_args_list[:2]
        )
        assert payment_attempt['payment_params']['receipt']['customer']['email'] == (
            'new@example.com')
        assert payment_attempt['idempotency_id'] == original_key
        send_attempt.assert_awaited_once_with(
            update, context, payment_message, payment_attempt)
        create_tickets.assert_not_awaited()
        booking_write.assert_not_awaited()
        seat_update.assert_not_awaited()
        assert sub_hl.PAYMENT_EMAIL_RECOVERY_KEY not in context.user_data

    asyncio.run(run())


def test_http_400_email_recovery_starts_fresh_booking_without_touching_old_tickets(
        monkeypatch):
    async def run():
        update, context, payment_attempt, _ = _make_email_recovery_state(
            email='new@example.com')
        payment_attempt['last_error'] = 'http_400'
        original_key = payment_attempt['idempotency_id']
        update_user = AsyncMock()
        update_ticket = AsyncMock()
        start_new_booking = AsyncMock(return_value='PAID')
        monkeypatch.setattr(
            reserve_payment.db_postgres, 'update_user', update_user)
        monkeypatch.setattr(
            reserve_payment.db_postgres, 'update_ticket', update_ticket)
        monkeypatch.setattr(
            reserve_input, 'create_and_send_payment', start_new_booking,
            raising=False)

        result = await reserve_input.recover_payment_email(update, context)

        assert result == 'PAID'
        update_user.assert_awaited_once_with(
            session=context.session,
            user_id=update.effective_user.id,
            email='new@example.com',
        )
        update_ticket.assert_not_awaited()
        start_new_booking.assert_awaited_once_with(update, context)
        assert context.user_data['reserve_user_data']['buyer_email'] == (
            'new@example.com')
        assert context.user_data['reserve_user_data'].get('ticket_ids') is None
        assert sub_hl.PAYMENT_ATTEMPT_KEY not in context.user_data
        assert sub_hl.PAYMENT_EMAIL_RECOVERY_KEY not in context.user_data
        assert payment_attempt['idempotency_id'] == original_key
        assert payment_attempt['ticket_ids'] == [11, 12]

    asyncio.run(run())


@pytest.mark.parametrize(
    ('email', 'callback_data'),
    [
        ('not-an-email', None),
        ('  OLD@EXAMPLE.COM ', None),
        ('old@example.com', 'intent|email_confirm|old@example.com'),
    ],
)
def test_payment_email_recovery_rejects_invalid_or_previous_email(
        monkeypatch, email, callback_data):
    async def run():
        update, context, _, _ = _make_email_recovery_state(
            email=email, callback_data=callback_data)
        update_user = AsyncMock()
        update_ticket = AsyncMock()
        payment_request = AsyncMock()
        monkeypatch.setattr(
            reserve_payment.db_postgres, 'update_user', update_user)
        monkeypatch.setattr(
            reserve_payment.db_postgres, 'update_ticket', update_ticket)
        monkeypatch.setattr(sub_hl, 'retry_payment_with_email', payment_request)

        result = await reserve_input.recover_payment_email(update, context)

        assert result == 'EMAIL'
        assert context.user_data['STATE'] == 'EMAIL'
        update_user.assert_not_awaited()
        update_ticket.assert_not_awaited()
        payment_request.assert_not_awaited()

    asyncio.run(run())


def test_payment_email_recovery_without_attempt_stops_safely():
    async def run():
        update = MagicMock()
        update.effective_chat.send_message = AsyncMock()
        context = MagicMock()
        context.user_data = {
            'command': 'reserve',
            sub_hl.PAYMENT_EMAIL_RECOVERY_KEY: {
                'rejected_email': 'old@example.com',
            },
        }

        result = await reserve_input.recover_payment_email(update, context)

        assert result == reserve_payment.ConversationHandler.END
        update.effective_chat.send_message.assert_awaited_once()
        assert sub_hl.PAYMENT_EMAIL_RECOVERY_KEY not in context.user_data

    asyncio.run(run())


def test_payment_email_recovery_keeps_key_after_local_validation(monkeypatch):
    async def run():
        update, context, payment_attempt, payment_message = (
            _make_email_recovery_state())
        original_key = payment_attempt['idempotency_id']
        send_attempt = AsyncMock(return_value='PAID')
        monkeypatch.setattr(sub_hl, '_send_payment_attempt', send_attempt)

        result = await sub_hl.retry_payment_with_email(
            update, context, payment_message, 'new@example.com')

        assert result == 'PAID'
        assert payment_attempt['idempotency_id'] == original_key
        assert payment_attempt['payment_params']['receipt']['customer']['email'] == (
            'new@example.com')

    asyncio.run(run())