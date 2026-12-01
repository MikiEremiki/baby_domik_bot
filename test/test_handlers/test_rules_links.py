import asyncio
from unittest.mock import AsyncMock, MagicMock

from handlers import main_hl
from handlers.reserve import payment as reserve_payment


def test_start_message_links_to_website(monkeypatch):
    async def run():
        update = MagicMock()
        update.effective_chat.send_message = AsyncMock()
        update.effective_user = MagicMock()

        context = MagicMock()
        context.user_data = {}
        context.bot_data = {
            'texts': {
                'description': 'Описание бота\n',
                'address': 'Адрес театра\n',
                'ask_question': 'Задайте вопрос',
            },
        }

        monkeypatch.setattr(main_hl, 'cancel_tickets_db_and_gspread', AsyncMock())
        monkeypatch.setattr(main_hl, 'clean_context', AsyncMock())
        monkeypatch.setattr(main_hl, 'clean_context_on_end_handler', AsyncMock())

        await main_hl.start(update, context)

        sent_text = update.effective_chat.send_message.call_args.kwargs['text']
        assert 'https://baby-theater-domik.ru' in sent_text
        assert 'Подробные правила и полезная информация — на сайте театра' in sent_text

    asyncio.run(run())


def test_reservation_summary_links_to_rules_before_continue(monkeypatch):
    async def run():
        schedule_event = MagicMock(theater_event_id=123)
        base_ticket = MagicMock()
        base_ticket.name = 'Обычный билет'
        base_ticket.flag_season_ticket = False
        reserve_user_data = {
            'chose_price': 2400,
            'choose_schedule_event_id': 101,
            'chose_base_ticket_id': 1,
            'text_select_event': 'Информация о спектакле',
            'client_data': {},
        }
        update = MagicMock()
        update.callback_query = None
        update.effective_chat.send_message = AsyncMock(
            return_value=MagicMock(message_id=42))

        context = MagicMock()
        context.session = object()
        context.user_data = {
            'reserve_user_data': reserve_user_data,
            'common_data': {},
            'postfix_for_cancel': 'RESERVE',
            'command': 'reserve',
        }
        context.bot_data = {'settings': {}}

        monkeypatch.setattr(
            reserve_payment.db_postgres,
            'get_schedule_event',
            AsyncMock(return_value=schedule_event),
        )
        monkeypatch.setattr(
            reserve_payment.db_postgres,
            'get_theater_event',
            AsyncMock(return_value=MagicMock()),
        )
        monkeypatch.setattr(
            reserve_payment.db_postgres,
            'get_default_place',
            AsyncMock(return_value=None),
        )
        monkeypatch.setattr(
            reserve_payment.db_postgres,
            'get_base_ticket',
            AsyncMock(return_value=base_ticket),
        )
        monkeypatch.setattr(
            reserve_payment.db_postgres,
            'get_active_promotions_as_options',
            AsyncMock(return_value=[]),
        )
        monkeypatch.setattr(
            reserve_payment,
            'get_full_name_event',
            MagicMock(return_value='Спектакль'),
        )
        monkeypatch.setattr(
            reserve_payment,
            'get_formatted_date_and_time_of_event',
            AsyncMock(return_value=('01.01.2030', '12:00')),
        )
        monkeypatch.setattr(reserve_payment, 'effective_place', MagicMock(return_value=None))
        monkeypatch.setattr(
            reserve_payment,
            'add_reserve_clients_data_to_text',
            lambda text, _: text,
        )
        monkeypatch.setattr(reserve_payment, 'set_back_context', AsyncMock())

        state = await reserve_payment.show_reservation_summary(update, context)

        assert state == 'CONFIRM_RESERVATION'
        sent_message = update.effective_chat.send_message.call_args.kwargs
        assert sent_message['text'].index(
            'https://baby-theater-domik.ru/rules'
        ) < sent_message['text'].index('Продолжить')
        keyboard = sent_message['reply_markup'].inline_keyboard
        assert keyboard[0][0].text == 'Продолжить'

    asyncio.run(run())