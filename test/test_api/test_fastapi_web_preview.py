import asyncio
import re
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from yookassa import Payment

from api.web.main import app
from api.web.config import broker
from api.web.deps import get_session
from api.web.routes import pages, booking, api as api_route
from api.web.services import booking_service
from db.enum import PromotionDiscountType, UserRole
from conftest import _create_web_client, _create_mock_theater_event, _create_mock_schedule_event


def test_index_page_is_rendered(monkeypatch):
    mock_event, _ = _create_mock_theater_event()
    monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[mock_event]))
    monkeypatch.setattr(pages, 'get_afishas', AsyncMock(return_value=[]))
    with _create_web_client(monkeypatch) as client:
        response = client.get('/afisha')

    assert response.status_code == 200
    assert 'Афиша спектаклей' in response.text
    assert 'Test Event' in response.text
    assert '/static/img/logo.jpg' in response.text
    assert 'rel="icon"' in response.text
    assert 'object-contain' in response.text
    assert 'w-auto' in response.text


def test_rules_page_contains_policy_and_valid_anchors(monkeypatch):
    with _create_web_client(monkeypatch) as client:
        response = client.get('/rules')

    assert response.status_code == 200
    assert response.text.count('href="/rules"') == 2
    assert 'Оплачивая билеты и посещая наши мероприятия вы соглашаетесь с данными правилами' in response.text
    assert 'Полный расчет' in response.text
    assert 'Основное хранилище данных — на серверах Timeweb.' in response.text
    assert 'в Google Таблицы и используется только для промежуточной временной обработки.' in response.text
    assert 'имена, возраст и даты рождения детей' in response.text
    assert 'идентификаторы пользователя и чата, имя пользователя' in response.text
    assert 'имя и URL фотографии профиля' in response.text
    assert 'Персональные данные хранятся без ограничения срока и могут быть удалены по запросу пользователя.' in response.text
    assert 'можно обратиться к администратору.' in response.text
    assert 'href="https://vk.com/baby_theater_domik"' in response.text
    assert 'href="https://t.me/BabyDomikBot"' in response.text
    assert 'и запрос будет рассмотрен вручную' not in response.text
    assert 'для учётной записи и входа через Telegram' not in response.text
    assert 'а также комментарий, если он указан' not in response.text
    assert 'Федерального закона № 152-ФЗ' in response.text
    assert 'Абонемент на 5 спектаклей в театр Домик по тарифу 1 взрослый + 1 ребенок.' in response.text
    assert 'Приобретая абонемент, вы экономите 20%.' in response.text
    assert 'Абонемент действует 12 месяцев со дня покупки.' in response.text
    assert 'Абонемент распространяется на репертуарные спектакли (не новогодние!), которые идут в театре круглый год.' in response.text
    assert 'Абонемент нельзя вернуть.' in response.text
    assert 'Покупка и бронирование по абонементу первого спектакля осуществляется через сайт или бот.' in response.text
    assert 'Последующие 4 посещения нужно бронировать через чат-бот в тг или через администратора в группе ВК.' in response.text
    assert 'Для бронирования нужно выбрать дату, время, ввести данные, а потом вместо перехода по ссылке на оплату приложить чек об оплате абонемента.' in response.text
    assert 'Если будут вопросы — обращайтесь!' in response.text
    assert 'Условия использования абонементов требуют утверждения владельцем' not in response.text
    assert 'Возврат:</strong> возможен не менее чем за 24 часа до спектакля' not in response.text
    assert 'Сертификат действует 6 месяцев с даты покупки' not in response.text
    assert 'выбирайте время визита в театр так, чтобы малыш был сыт и ещё не хотел спать' not in response.text
    assert 'Если не знаете, какой спектакль выбрать, пройдите наш тест' not in response.text
    assert 'https://vk.ru/js/api/openapi.js' in response.text
    assert 'VK.Widgets.Post("vk_post_-202744340_5751"' in response.text
    assert 'VK.Widgets.Post("vk_post_-202744340_5680", -202744340, 5680, "fORaHA_4GEWcpE0xAJ5qrnCWjgo")' in response.text
    assert 'VK.Widgets.Post("vk_post_-202744340_5891", -202744340, 5891, "RuhJUWyeFwHCuwYvbkDPbEDKWTsW")' in response.text
    assert 'VK.Widgets.Post("vk_post_-202744340_1715", -202744340, 1715, "iapw-GTsVGwnQtpzU-CsG3o3oqD9")' in response.text
    assert 'href="https://vk.ru/wall-202744340_5680"' in response.text
    assert 'href="https://vk.ru/wall-202744340_5891"' in response.text
    assert 'href="https://vk.ru/wall-202744340_1715"' in response.text
    assert 'href="#vk_post_-202744340_5680"' in response.text
    assert 'Полезная информация' in response.text
    assert 'id="theater-rules"' not in response.text
    assert 'id="faq"' not in response.text
    assert 'Какой подарок входит в билет?' not in response.text
    assert '/static/img/rules.jpg' not in response.text

    ids = set(re.findall(r'\bid="([^"]+)"', response.text))
    anchor_targets = re.findall(r'href="#([^"]+)"', response.text)
    assert {
        'table-of-contents', 'public-offer', 'privacy-policy', 'behavior-rules', 'refunds',
        'subscriptions', 'certificates-deposits',
    } <= ids
    assert anchor_targets
    assert set(anchor_targets) <= ids


def test_useful_information_page_contains_visit_details_faq_and_valid_anchors(monkeypatch):
    with _create_web_client(monkeypatch) as client:
        response = client.get('/useful-information')

    assert response.status_code == 200
    assert response.text.count('href="/useful-information"') == 2
    assert '<h1 class="text-3xl font-bold tracking-tight">Полезная информация</h1>' in response.text
    assert 'Малая Покровская, 18, 1 этаж' in response.text
    assert 'Вход не со стороны Ильинской' in response.text
    assert 'Приходите за 15–20 минут до начала спектакля' in response.text
    assert 'раскраску с героями спектаклей «Домика»' in response.text
    assert 'Как отменить бронь?' in response.text
    assert 'Мы находимся на пересечении улиц Ильинская и Малая Покровская. Наш адрес — Малая Покровская 18, 1 этаж. Здесь показываем, как найти главный вход.' in response.text
    assert 'Мы понимаем, что ситуации бывают разные, и всегда идём навстречу. Прочитайте, как отменить бронь — тут подробный план действий.' in response.text
    assert 'Можно одеться празднично, но главное — удобно! В пространстве ковровое покрытие, к нам можно в сменной обуви или в носочках. Мы бережём чистоту, поэтому просим вас надеть бахилы в коридоре перед входом в театр.' in response.text
    assert 'На каждый спектакль мы устанавливаем рекомендуемый возраст. Выбирая спектакль в соответствии с ним, вы можете быть уверены, что сюжет спектакля будет интересен и доступен вашему ребёнку, поскольку мы ставим спектакли с учётом возрастных особенностей детей. Возрастной диапазон указан при бронировании, обращайте на него внимание.' in response.text
    assert 'Все наши спектакли содержат интерактивы: мы за то, чтобы малыши активно участвовали в спектакле, но просим вас и вашего ребёнка сохранять таинство кулис и бережно относиться к куклам и декорациям.' in response.text
    assert 'За 15-20 минут до начала спектакля. Этого времени хватит, чтобы без спешки снять верхнюю одежду, настроиться на просмотр и познакомиться с пространством.' in response.text
    assert 'https://vk.ru/clip_ext.php?oid=-202744340&amp;id=456242344&amp;autoplay=1' in response.text
    assert 'href="/rules#refunds"' in response.text
    assert 'href="/rules#behavior-rules"' in response.text
    assert '/static/img/rules.jpg' not in response.text

    ids = set(re.findall(r'\bid="([^"]+)"', response.text))
    anchor_targets = re.findall(r'href="#([^"]+)"', response.text)
    assert {
        'table-of-contents', 'location', 'before-visit', 'faq', 'faq-gift',
        'faq-address', 'faq-cancel', 'faq-clothing', 'faq-age',
        'faq-behavior', 'faq-arrival',
    } <= ids
    assert anchor_targets
    assert set(anchor_targets) <= ids


def test_index_page_afisha_rendered_compact_with_modal(monkeypatch):
    mock_event, _ = _create_mock_theater_event()
    mock_afisha = MagicMock()
    mock_afisha.month = 5
    mock_afisha.year = 2030
    mock_afisha.file_path = "static/afisha/may_2030.jpg"

    with _create_web_client(monkeypatch) as client:
        monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[mock_event]))
        monkeypatch.setattr(pages, 'get_afishas', AsyncMock(return_value=[mock_afisha]))
        response = client.get('/afisha')

    assert response.status_code == 200
    assert 'afisha-card' in response.text
    assert 'zoom-hint' in response.text
    assert 'afisha-modal' in response.text
    assert 'openAfishaModal' in response.text
    assert '/static/afisha/may_2030.jpg' in response.text


def test_event_details_page_is_rendered(monkeypatch):
    mock_event, _ = _create_mock_theater_event()
    monkeypatch.setattr(pages, 'get_theater_event', AsyncMock(return_value=mock_event))
    with _create_web_client(monkeypatch) as client:
        response = client.get('/event/1')

    assert response.status_code == 200
    assert 'Свободно мест (Дети)' in response.text
    assert 'Свободно мест (Взрослые)' in response.text
    assert 'Чтобы узнать стоимость, нажмите «Выбрать» на нужной дате и времени.' in response.text
    assert '/booking/101' in response.text
    assert 'Выбрать' in response.text
    assert 'tel:+79159383529' in response.text
    assert 'tel:+79991400114' not in response.text


def test_event_details_materials_carousel_is_sorted(monkeypatch):
    mock_event, _ = _create_mock_theater_event()
    mock_event.materials_footer_text = '<b>Текст после карусели</b>'
    mock_event.materials = [
        MagicMock(
            id=2,
            title='Второй материал',
            description=(
                '<b>Описание 2</b><br>Продолжение 2<br>'
                '<a href="https://example.com">Подробнее</a>'
            ),
            image_url='static/img/event-materials/second.jpg',
            sort_order=2,
        ),
        MagicMock(
            id=1,
            title='Первый материал',
            description=(
                '<b>Описание 1</b><br>Продолжение 1<br>'
                '<a href="https://example.com">Подробнее</a>'
            ),
            image_url='static/img/event-materials/first.jpg',
            sort_order=1,
        ),
    ]
    monkeypatch.setattr(pages, 'get_theater_event', AsyncMock(return_value=mock_event))

    with _create_web_client(monkeypatch) as client:
        response = client.get('/event/1')
        stylesheet = client.get('/static/css/site.css')

    assert response.status_code == 200
    assert stylesheet.status_code == 200
    first_image = response.text.index('/static/img/event-materials/first.jpg')
    second_image = response.text.index('/static/img/event-materials/second.jpg')
    assert first_image < second_image
    assert 'Дополнительные материалы' in response.text
    assert 'data-event-material-open="1"' in response.text
    assert 'Читать полностью' in response.text
    assert 'event-material-rich-text' in response.text
    assert '<a href="https://example.com">Подробнее</a>' in response.text
    assert '<b>Описание 1</b><br>Продолжение 1<br>' in response.text
    assert 'event-material-modal' in response.text
    material_template = response.text.split(
        '<template id="event-material-content-1">', 1)[1].split('</template>', 1)[0]
    assert material_template.index('Описание 1') < material_template.index(
        '<img src="/static/img/event-materials/first.jpg"')
    assert 'site.css?v=10' in response.text
    assert '#075985' in stylesheet.text
    assert '<b>Текст после карусели</b>' in response.text
    assert response.text.index('id="materials-carousel"') < response.text.index(
        'id="materials-footer"')
    assert 'event-material-modal-dialog' in response.text
    assert 'event-material-modal-image' in response.text
    assert 'site.css?v=10' in response.text
    assert '.event-material-modal-dialog' in stylesheet.text
    assert 'overflow-y: auto' in stylesheet.text
    assert 'max-height: calc(100vh - 2rem)' in stylesheet.text
    assert '.event-material-modal-image' in stylesheet.text
    assert 'max-height: min(35vh, 20rem)' in stylesheet.text
    assert 'data-event-material-fullscreen' in response.text
    assert 'Полноэкранный просмотр изображения' in response.text
    assert 'closeEventMaterialFullscreen()' in response.text
    assert '.event-material-fullscreen-image' in stylesheet.text
    assert 'max-height: calc(100vh - 2rem)' in stylesheet.text


def test_event_details_returns_404_for_unknown_event(monkeypatch):
    monkeypatch.setattr(pages, 'get_theater_event', AsyncMock(return_value=None))
    with _create_web_client(monkeypatch) as client:
        response = client.get('/event/9999')

    assert response.status_code == 404


def test_booking_page_has_add_child_button(monkeypatch):
    mock_s_event, mock_event = _create_mock_schedule_event()
    mock_event.flag_indiv_cost = True
    mock_ticket_type = MagicMock()
    mock_ticket_type.base_ticket_id = 1
    mock_ticket_type.flag_active = True
    mock_ticket_type.name = "1+1"
    mock_ticket_type.get_price_from_date = MagicMock(return_value=(2400, 2000))

    monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
    monkeypatch.setattr(booking, 'get_base_tickets_by_event_or_all', AsyncMock(return_value=[mock_ticket_type]))
    monkeypatch.setattr(booking_service, 'get_special_ticket_price', AsyncMock(return_value=3000))

    with _create_web_client(monkeypatch) as client:
        response = client.get('/booking/101')

    assert response.status_code == 200
    assert '3000' in response.text  # Проверяем, что подставилась спец. цена
    assert 'id="add-child"' in response.text
    assert 'id="children-container"' in response.text
    assert 'name="child_name"' in response.text
    assert 'name="child_age"' in response.text


def test_post_booking_form_success(monkeypatch):
    # Мокаем YooKassa
    mock_payment = MagicMock()
    mock_payment.id = "pay_12345"
    mock_payment.confirmation.confirmation_url = "https://yookassa.ru/confirm"
    monkeypatch.setattr(Payment, "create", MagicMock(return_value=mock_payment))

    mock_ticket_type = MagicMock()
    mock_ticket_type.base_ticket_id = 1
    mock_ticket_type.flag_active = True
    mock_ticket_type.name = "1+1"
    mock_ticket_type.quality_of_children = 1
    mock_ticket_type.quality_of_adult = 1
    mock_ticket_type.quality_of_add_adult = 0
    mock_ticket_type.to_dto = MagicMock(return_value={})

    monkeypatch.setattr(booking, 'get_base_tickets_by_event_or_all', AsyncMock(return_value=[mock_ticket_type]))
    monkeypatch.setattr(booking, 'get_ticket_price_for_web', AsyncMock(return_value=2400))
    monkeypatch.setattr(booking, 'get_promotion', AsyncMock(return_value=MagicMock(id=10, min_purchase_sum=100, discount_value=500, discount_type=PromotionDiscountType.fixed)))
    monkeypatch.setattr(booking, 'check_promo_restrictions_web', AsyncMock(return_value=(True, "")))
    monkeypatch.setattr(booking, 'publish_write_data_reserve', AsyncMock())
    monkeypatch.setattr(booking, 'publish_write_client_reserve', AsyncMock())

    with _create_web_client(monkeypatch) as client:
        # Мокаем БД
        mock_s_event, _ = _create_mock_schedule_event(free_seats_child=10, free_seats_adult=10)
        monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))

        form_data = {
            'ticket_type': '1',
            'adult_name': 'Анна',
            'phone': '+79991112233',
            'email': 'anna@example.com',
            'child_name': ['Миша', 'Саша'],
            'child_age': ['3', '5'],
            'promo_code': 'SPRING',
            'applied_promo_id': '10'
        }
        
        # Отправляем POST с данными формы
        response = client.post('/booking/101', data=form_data, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers['location'] == "https://yookassa.ru/confirm"


def test_post_booking_discontinued_event(monkeypatch):
    # Создаем мок события, которое снято с производства
    mock_s_event, mock_event = _create_mock_schedule_event(flag_active_repertoire=False)
    mock_event.flag_active_repertoire = False

    monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
    
    with _create_web_client(monkeypatch) as client:

        form_data = {
            'ticket_type': '1',
            'adult_name': 'Иван Иванов',
            'phone': '9001234567',
            'email': 'test@test.com',
            'child_name': ['Миша'],
            'child_age': ['3'],
        }
        response = client.post('/booking/101', data=form_data)

    assert response.status_code == 400
    assert "этот спектакль более не доступен" in response.text


def test_post_booking_no_seats(monkeypatch):
    # Создаем сеанс без мест
    mock_s_event, _ = _create_mock_schedule_event(free_seats_child=0)
    monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
    
    with _create_web_client(monkeypatch) as client:

        form_data = {
            'ticket_type': '1',
            'adult_name': 'Иван Иванов',
            'phone': '9001234567',
            'email': 'test@test.com',
            'child_name': ['Миша'],
            'child_age': ['3'],
        }
        response = client.post('/booking/101', data=form_data)

    assert response.status_code == 400
    assert "осталось всего 0 детских мест" in response.text


def test_negative_free_seats_shown_as_zero(monkeypatch):
    # Создаем мок-событие с отрицательным количеством мест
    mock_event, _ = _create_mock_theater_event(free_seats_child=-5, free_seats_adult=-2)
    mock_s_event, _ = _create_mock_schedule_event(free_seats_child=-3, free_seats_adult=-1)
    
    with _create_web_client(monkeypatch) as client:
        monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[mock_event]))
        monkeypatch.setattr(pages, 'get_theater_event', AsyncMock(return_value=mock_event))
        monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
        monkeypatch.setattr(booking, 'get_base_tickets_by_event_or_all', AsyncMock(return_value=[]))

        # Проверяем главную страницу
        response_index = client.get('/afisha')
        assert response_index.status_code == 200
        assert 'мест нет' in response_index.text

        # Проверяем страницу деталей мероприятия
        response_details = client.get('/event/1')
        assert response_details.status_code == 200
        assert 'Мест нет' in response_details.text
        assert '>0</td>' in response_details.text

        # Проверяем страницу бронирования
        response_booking = client.get('/booking/101')
        assert response_booking.status_code == 200
        assert 'Мест: 0 (дети), 0 (взрослые)' in response_booking.text
        assert 'Свободно мест: -3' not in response_booking.text


def test_booking_returns_404_for_unknown_session(monkeypatch):
    monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=None))
    with _create_web_client(monkeypatch) as client:
        response = client.get('/booking/9999')

    assert response.status_code == 404


def test_index_filtering_and_button_states(monkeypatch):
    # Мокаем события: 
    # 1. Event 1: age 3, has future session
    # 2. Event 2: age 5, has NO future sessions
    
    event1 = MagicMock()
    event1.id = 1
    event1.name = "Future Show"
    event1.min_age_child = 3
    event1.note = "Show with future sessions"
    event1.duration = None
    s_future = MagicMock()
    s_future.datetime_event = datetime(2030, 1, 1, tzinfo=timezone.utc)
    s_future.qty_child_free_seat = 10
    s_future.qty_adult_free_seat = 5
    s_future.flag_turn_in_bot = True
    s_future.type_event_id = 1
    s_future.type_event = MagicMock(name='Репертуарный')
    event1.schedule_events = [s_future]
    
    event2 = MagicMock()
    event2.id = 2
    event2.name = "Old Show"
    event2.min_age_child = 5
    event2.note = "Show without future sessions"
    event2.duration = None
    s_past = MagicMock()
    s_past.datetime_event = datetime(2020, 1, 1, tzinfo=timezone.utc)
    s_past.qty_child_free_seat = 0
    s_past.qty_adult_free_seat = 0
    s_past.flag_turn_in_bot = True
    s_past.type_event_id = 1
    s_past.type_event = MagicMock(name='Репертуарный')
    event2.schedule_events = [s_past]
    
    with _create_web_client(monkeypatch) as client:
        monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[event1, event2]))

        # 1. Проверка без фильтра (only_actual=True по умолчанию)
        resp = client.get('/afisha')
        assert "Future Show" in resp.text
        assert "Old Show" not in resp.text

        # 2. Фильтр only_actual=false (должны быть оба, но у одного кнопка неактивна)
        resp_all = client.get('/afisha?only_actual=false')
        assert "Future Show" in resp_all.text
        assert "Old Show" in resp_all.text
        assert 'href="/event/1"' in resp_all.text
        assert 'cursor-not-allowed' in resp_all.text
        assert 'Нет доступных сеансов' in resp_all.text

        # 3. Фильтр only_actual=true (должен остаться только Future Show)
        resp_actual = client.get('/afisha?only_actual=true')
        assert "Future Show" in resp_actual.text
        assert "Old Show" not in resp_actual.text

        # 4. Фильтр age=5 (должен остаться только Old Show, если only_actual=false)
        resp_age5 = client.get('/afisha?age=5&only_actual=false')
        assert "Future Show" not in resp_age5.text
        assert "Old Show" in resp_age5.text

        # 5. Комбинированный фильтр: age=3, only_actual=true (только Future Show)
        resp_comb = client.get('/afisha?age=3&only_actual=true')
        assert "Future Show" in resp_comb.text
        assert "Old Show" not in resp_comb.text

        # 5. Комбинированный фильтр: age=5, only_actual=true (никто, так как Old Show не актуален)
        resp_comb2 = client.get('/afisha?age=5&only_actual=true')
        assert "Future Show" not in resp_comb2.text
        assert "Old Show" not in resp_comb2.text
        assert "По заданным критериям спектаклей не найдено" in resp_comb2.text


def test_index_date_filtering(monkeypatch):
    # Тестируем фильтрацию по дате и наличие данных для календаря
    event, _ = _create_mock_theater_event()
    # Устанавливаем конкретную дату сеанса в будущем
    target_date = "2030-05-20"
    event.schedule_events[0].datetime_event = datetime.strptime(target_date, "%Y-%m-%d")
    
    with _create_web_client(monkeypatch) as client:
        # Мокаем БД для возврата нашего события
        monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[event]))
        
        response = client.get(f'/afisha?date={target_date}')
        
    assert response.status_code == 200
    assert 'Test Event' in response.text
    # Проверяем, что дата попала в available_dates (в скрытом div)
    assert f'"{target_date}"' in response.text
    assert 'data-available-dates' in response.text

def test_index_month_filtering(monkeypatch):
    # Мокаем события: 
    # 1. Event 1: session in Jan 2030
    # 2. Event 2: session in Feb 2030
    
    event1 = MagicMock()
    event1.id = 1
    event1.name = "January Show"
    event1.min_age_child = 0
    event1.note = ""
    event1.duration = None
    s_jan = MagicMock()
    s_jan.datetime_event = datetime(2030, 1, 15, tzinfo=timezone.utc)
    s_jan.qty_child_free_seat = 10
    s_jan.qty_adult_free_seat = 5
    s_jan.flag_turn_in_bot = True
    s_jan.type_event_id = 1
    s_jan.type_event = MagicMock(name='Репертуарный')
    event1.schedule_events = [s_jan]
    
    event2 = MagicMock()
    event2.id = 2
    event2.name = "February Show"
    event2.min_age_child = 0
    event2.note = ""
    event2.duration = None
    s_feb = MagicMock()
    s_feb.datetime_event = datetime(2030, 2, 20, tzinfo=timezone.utc)
    s_feb.qty_child_free_seat = 5
    s_feb.qty_adult_free_seat = 2
    s_feb.flag_turn_in_bot = True
    s_feb.type_event_id = 1
    s_feb.type_event = MagicMock(name='Репертуарный')
    event2.schedule_events = [s_feb]
    
    with _create_web_client(monkeypatch) as client:
        monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[event1, event2]))

        # 1. Без фильтра (оба спектакля и оба месяца в фильтре)
        resp = client.get('/afisha')
        assert "January Show" in resp.text
        assert "February Show" in resp.text
        assert "Янв 30" in resp.text
        assert "Фев 30" in resp.text

        # 2. Фильтр по Январю 2030
        resp_jan = client.get('/afisha?month=2030-01')
        assert "January Show" in resp_jan.text
        assert "February Show" not in resp_jan.text

        # 3. Фильтр по Февралю 2030
        resp_feb = client.get('/afisha?month=2030-02')
        assert "January Show" not in resp_feb.text
        assert "February Show" in resp_feb.text




def test_payment_result_pages_are_rendered(monkeypatch):
    monkeypatch.setattr(booking, 'get_ticket', AsyncMock(return_value=None))
    with _create_web_client(monkeypatch) as client:
        success_response = client.get('/payment-result?status=success')
        fail_response = client.get('/payment-result?status=fail')

    assert success_response.status_code == 200
    assert 'Оплата прошла успешно' in success_response.text
    assert fail_response.status_code == 200
    assert 'Оплата не завершена' in fail_response.text
def test_no_seats_disables_button(monkeypatch):
    # 1. Проверка на главной странице
    event_no_seats, _ = _create_mock_theater_event(free_seats_child=0, free_seats_adult=0)
    monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[event_no_seats]))
    monkeypatch.setattr(pages, 'get_theater_event', AsyncMock(return_value=event_no_seats))
    
    with _create_web_client(monkeypatch) as client:
        resp_details = client.get('/event/1')
        assert "Мест нет" in resp_details.text
        assert "cursor-not-allowed" in resp_details.text


def test_only_child_seats_determine_availability(monkeypatch):
    with _create_web_client(monkeypatch) as client:
        # 1. Случай: 0 детских, 10 взрослых. Кнопка должна быть заблокирована.
        event_only_adult, _ = _create_mock_theater_event(free_seats_child=0, free_seats_adult=10)
        monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[event_only_adult]))
        
        resp_index = client.get('/afisha')
        assert "Test Event" in resp_index.text
        assert "мест нет" in resp_index.text
        assert "cursor-not-allowed" in resp_index.text

        # 2. Проверка на странице деталей: кнопка "Выбрать" должна быть заблокирована
        monkeypatch.setattr(pages, 'get_theater_event', AsyncMock(return_value=event_only_adult))
        resp_details = client.get('/event/1')
        assert "Мест нет" in resp_details.text
        assert "cursor-not-allowed" in resp_details.text

        # 3. Случай: 1 детское, 0 взрослых. Кнопка должна быть активна.
        event_only_child, _ = _create_mock_theater_event(free_seats_child=1, free_seats_adult=0)
        monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[event_only_child]))
        
        resp_index_2 = client.get('/afisha')
        assert "Test Event" in resp_index_2.text
        assert "мест нет" not in resp_index_2.text
        assert "bg-domik-green-soft" in resp_index_2.text


def test_check_promo_api(monkeypatch):
    mock_promo = MagicMock()
    mock_promo.id = 55
    mock_promo.code = "HELLO"
    mock_promo.discount = 500
    mock_promo.discount_type = PromotionDiscountType.fixed
    mock_promo.min_purchase_sum = 1000
    mock_promo.flag_active = True
    mock_promo.start_date = None
    mock_promo.expire_date = None
    mock_promo.type_events = []
    mock_promo.theater_events = []
    mock_promo.schedule_events = []
    mock_promo.base_tickets = []
    mock_promo.weekdays = None
    mock_promo.max_count_of_usage = 0
    mock_promo.count_of_usage = 0

    with _create_web_client(monkeypatch) as client:
        monkeypatch.setattr(api_route, 'get_promotion_by_code', AsyncMock(return_value=mock_promo))
        monkeypatch.setattr(api_route, 'check_promo_restrictions_web', AsyncMock(return_value=(True, "")))
        
        # 1. Успешная проверка
        resp = client.post('/api/check-promo', data={
            'code': 'HELLO',
            'schedule_id': '101',
            'base_ticket_id': '1',
            'price': '2400'
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data['success'] is True
        assert data['new_price'] == 1900
        assert data['promo_id'] == 55

        # 2. Ошибка: сумма меньше минимальной
        resp_min = client.post('/api/check-promo', data={
            'code': 'HELLO',
            'schedule_id': '101',
            'base_ticket_id': '1',
            'price': '800'
        })
        assert resp_min.json()['success'] is False
        assert "Минимальная сумма" in resp_min.json()['message']

        # 3. Ошибка: промокод не найден
        monkeypatch.setattr(api_route, 'get_promotion_by_code', AsyncMock(return_value=None))
        resp_none = client.post('/api/check-promo', data={
            'code': 'NOTFOUND',
            'schedule_id': '101',
            'base_ticket_id': '1',
            'price': '2400'
        })
        assert resp_none.json()['success'] is False
        assert "не найден" in resp_none.json()['message']


def test_booking_page_promo_elements(monkeypatch):
    mock_s_event, _ = _create_mock_schedule_event()
    monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
    monkeypatch.setattr(booking, 'get_base_tickets_by_event_or_all', AsyncMock(return_value=[]))
    monkeypatch.setattr(booking, 'get_ticket_price_for_web', AsyncMock(return_value=2000))
    
    with _create_web_client(monkeypatch) as client:
        response = client.get('/booking/101')

    assert response.status_code == 200
    assert 'id="promo_code"' in response.text
    assert 'id="check-promo-btn"' in response.text
    assert 'id="applied_promo_id"' in response.text
    assert 'id="promo-message"' in response.text


def test_post_booking_form_finds_chat_id_by_phone(monkeypatch):
    # Мокаем YooKassa
    mock_payment = MagicMock()
    mock_payment.id = "pay_999"
    mock_payment.confirmation.confirmation_url = "https://yookassa.ru/confirm"
    mock_payment_create = MagicMock(return_value=mock_payment)
    monkeypatch.setattr(Payment, "create", mock_payment_create)

    # Мокаем существующего пользователя в Telegram
    mock_user = MagicMock()
    mock_user.user_id = 123456789
    mock_user.status = MagicMock()
    mock_user.status.role = UserRole.USER  # Обычный пользователь

    with _create_web_client(monkeypatch) as client:
        # Мокаем функции БД, необходимые для бронирования
        mock_event, _ = _create_mock_theater_event()
        mock_ticket_type = MagicMock()
        mock_ticket_type.base_ticket_id = 1
        mock_ticket_type.flag_active = True
        mock_ticket_type.name = "1+1"
        mock_ticket_type.cost_main = 2400
        mock_ticket_type.quality_of_children = 1
        mock_ticket_type.quality_of_adult = 1
        mock_ticket_type.quality_of_add_adult = 0
        mock_ticket_type.to_dto = MagicMock(return_value={})

        monkeypatch.setattr(booking, 'get_base_tickets_by_event_or_all', AsyncMock(return_value=[mock_ticket_type]))
        monkeypatch.setattr(booking, 'get_ticket_price_for_web', AsyncMock(return_value=2400))
        monkeypatch.setattr(booking, 'publish_write_data_reserve', AsyncMock())
        monkeypatch.setattr(booking, 'publish_write_client_reserve', AsyncMock())

        # Мокаем сеанс с местами
        mock_s_event, _ = _create_mock_schedule_event(free_seats_child=10, free_seats_adult=10)
        monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
        monkeypatch.setattr(booking, 'get_user_by_phone', AsyncMock(return_value=mock_user))
        
        form_data = {
            'ticket_type': '1',
            'adult_name': 'Анна',
            'phone': '+79991112233',
            'email': 'anna@example.com',
            'child_name': ['Миша'],
            'child_age': ['3'],
        }
        
        client.post('/booking/101', data=form_data)

        # Проверяем, что в YooKassa ушел правильный chat_id
        args, kwargs = mock_payment_create.call_args
        payment_params = args[0]
        assert payment_params['metadata']['chat_id'] == 123456789
        assert payment_params['metadata']['source'] == 'WEBSITE'


def test_post_booking_form_skips_chat_id_for_admin(monkeypatch):
    # Мокаем YooKassa
    mock_payment = MagicMock()
    mock_payment.id = "pay_admin"
    mock_payment.confirmation.confirmation_url = "https://yookassa.ru/confirm"
    mock_payment_create = MagicMock(return_value=mock_payment)
    monkeypatch.setattr(Payment, "create", mock_payment_create)

    # Мокаем существующего администратора в Telegram
    mock_admin = MagicMock()
    mock_admin.user_id = 111
    mock_admin.status = MagicMock()
    mock_admin.status.role = UserRole.ADMIN  # Администратор

    with _create_web_client(monkeypatch) as client:
        # Мокаем функции БД, необходимые для бронирования
        mock_event, _ = _create_mock_theater_event()
        mock_ticket_type = MagicMock()
        mock_ticket_type.base_ticket_id = 1
        mock_ticket_type.flag_active = True
        mock_ticket_type.name = "1+1"
        mock_ticket_type.cost_main = 2400
        mock_ticket_type.quality_of_children = 1
        mock_ticket_type.quality_of_adult = 1
        mock_ticket_type.quality_of_add_adult = 0
        mock_ticket_type.to_dto = MagicMock(return_value={})

        monkeypatch.setattr(booking, 'get_base_tickets_by_event_or_all', AsyncMock(return_value=[mock_ticket_type]))
        monkeypatch.setattr(booking, 'get_ticket_price_for_web', AsyncMock(return_value=2400))
        monkeypatch.setattr(booking, 'publish_write_data_reserve', AsyncMock())
        monkeypatch.setattr(booking, 'publish_write_client_reserve', AsyncMock())

        # Мокаем сеанс с местами
        mock_s_event, _ = _create_mock_schedule_event(free_seats_child=10, free_seats_adult=10)
        monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
        monkeypatch.setattr(booking, 'get_user_by_phone', AsyncMock(return_value=mock_admin))
        
        form_data = {
            'ticket_type': '1',
            'adult_name': 'Админ',
            'phone': '+79001112233',
            'email': 'admin@example.com',
            'child_name': ['Миша'],
            'child_age': ['3'],
        }
        
        client.post('/booking/101', data=form_data)

        # Проверяем, что в YooKassa ушел chat_id = 0 (потому что админ)
        args, kwargs = mock_payment_create.call_args
        payment_params = args[0]
        assert payment_params['metadata']['chat_id'] == 0


def test_server_timing_and_request_id_headers(monkeypatch):
    mock_event, _ = _create_mock_theater_event()
    monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[mock_event]))
    with _create_web_client(monkeypatch) as client:
        response = client.get('/afisha', headers={'X-Request-ID': 'custom-req-123'})

    assert response.status_code == 200
    assert response.headers.get('X-Request-ID') == 'custom-req-123'
    assert 'Server-Timing' in response.headers
    server_timing = response.headers['Server-Timing']
    assert 'total;dur=' in server_timing
    assert 'db;dur=' in server_timing
    assert 'render;dur=' in server_timing


def test_prometheus_metrics_endpoint(monkeypatch):
    with _create_web_client(monkeypatch) as client:
        response = client.get('/metrics')

    assert response.status_code == 200
    assert '# HELP http_requests_total' in response.text
    assert '# HELP yookassa_requests_total' in response.text
    assert '# HELP db_query_duration_seconds' in response.text


def test_static_cache_control_header(monkeypatch):
    with _create_web_client(monkeypatch) as client:
        response = client.get('/static/css/site.css')

    assert response.status_code == 200
    assert 'public, max-age=86400' in response.headers.get('Cache-Control', '')


def test_booking_form_button_and_spinner_elements(monkeypatch):
    mock_s_event, _ = _create_mock_schedule_event()
    monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
    monkeypatch.setattr(booking, 'get_base_tickets_by_event_or_all', AsyncMock(return_value=[]))
    monkeypatch.setattr(booking, 'get_ticket_price_for_web', AsyncMock(return_value=2000))
    
    with _create_web_client(monkeypatch) as client:
        response = client.get('/booking/101')

    assert response.status_code == 200
    assert 'id="submit-btn"' in response.text
    assert 'id="submit-btn-spinner"' in response.text
    assert 'id="submit-btn-text"' in response.text


def test_post_booking_yookassa_success(monkeypatch):
    mock_payment = MagicMock()
    mock_payment.id = "pay_async_ok"
    mock_payment.confirmation.confirmation_url = "https://yookassa.ru/confirm/async_ok"
    mock_payment_create = MagicMock(return_value=mock_payment)
    monkeypatch.setattr(Payment, "create", mock_payment_create)

    with _create_web_client(monkeypatch) as client:
        mock_event, _ = _create_mock_theater_event()
        mock_ticket_type = MagicMock()
        mock_ticket_type.base_ticket_id = 1
        mock_ticket_type.flag_active = True
        mock_ticket_type.name = "1+1"
        mock_ticket_type.cost_main = 2400
        mock_ticket_type.quality_of_children = 1
        mock_ticket_type.quality_of_adult = 1
        mock_ticket_type.quality_of_add_adult = 0
        mock_ticket_type.to_dto = MagicMock(return_value={})

        monkeypatch.setattr(booking, 'get_base_tickets_by_event_or_all', AsyncMock(return_value=[mock_ticket_type]))
        monkeypatch.setattr(booking, 'get_ticket_price_for_web', AsyncMock(return_value=2400))
        monkeypatch.setattr(booking, 'publish_write_data_reserve', AsyncMock())
        monkeypatch.setattr(booking, 'publish_write_client_reserve', AsyncMock())

        mock_s_event, _ = _create_mock_schedule_event(free_seats_child=10, free_seats_adult=10)
        monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
        monkeypatch.setattr(booking, 'get_user_by_phone', AsyncMock(return_value=None))

        form_data = {
            'ticket_type': '1',
            'adult_name': 'Иван',
            'phone': '+79990001122',
            'email': 'ivan@example.com',
            'child_name': ['Аня'],
            'child_age': ['4'],
        }

        response = client.post('/booking/101', data=form_data, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers['Location'] == "https://yookassa.ru/confirm/async_ok"


def test_post_booking_yookassa_timeout_rolls_back_seats(monkeypatch):
    def timeout_create(*args, **kwargs):
        raise asyncio.TimeoutError()

    monkeypatch.setattr(Payment, "create", timeout_create)

    with _create_web_client(monkeypatch) as client:
        mock_event, _ = _create_mock_theater_event()
        mock_ticket_type = MagicMock()
        mock_ticket_type.base_ticket_id = 1
        mock_ticket_type.flag_active = True
        mock_ticket_type.name = "1+1"
        mock_ticket_type.cost_main = 2400
        mock_ticket_type.quality_of_children = 1
        mock_ticket_type.quality_of_adult = 1
        mock_ticket_type.quality_of_add_adult = 0
        mock_ticket_type.to_dto = MagicMock(return_value={})

        mock_publish_cancel = AsyncMock()
        monkeypatch.setattr(booking, 'get_base_tickets_by_event_or_all', AsyncMock(return_value=[mock_ticket_type]))
        monkeypatch.setattr(booking, 'get_ticket_price_for_web', AsyncMock(return_value=2400))
        monkeypatch.setattr(booking, 'publish_write_data_reserve', AsyncMock())
        monkeypatch.setattr(booking, 'publish_write_client_reserve', AsyncMock())
        monkeypatch.setattr(booking, 'publish_update_ticket', mock_publish_cancel)

        mock_s_event, _ = _create_mock_schedule_event(free_seats_child=10, free_seats_adult=10)
        monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
        monkeypatch.setattr(booking, 'get_user_by_phone', AsyncMock(return_value=None))

        form_data = {
            'ticket_type': '1',
            'adult_name': 'Иван',
            'phone': '+79990001122',
            'email': 'ivan@example.com',
            'child_name': ['Аня'],
            'child_age': ['4'],
        }

        response = client.post('/booking/101', data=form_data)
        assert response.status_code == 504
        assert "Сервис оплаты временно недоступен" in response.text
        assert mock_publish_cancel.called


def test_post_booking_yookassa_error_rolls_back_seats(monkeypatch):
    def error_create(*args, **kwargs):
        raise RuntimeError("YooKassa API connection error")

    monkeypatch.setattr(Payment, "create", error_create)

    with _create_web_client(monkeypatch) as client:
        mock_event, _ = _create_mock_theater_event()
        mock_ticket_type = MagicMock()
        mock_ticket_type.base_ticket_id = 1
        mock_ticket_type.flag_active = True
        mock_ticket_type.name = "1+1"
        mock_ticket_type.cost_main = 2400
        mock_ticket_type.quality_of_children = 1
        mock_ticket_type.quality_of_adult = 1
        mock_ticket_type.quality_of_add_adult = 0
        mock_ticket_type.to_dto = MagicMock(return_value={})

        mock_publish_cancel = AsyncMock()
        monkeypatch.setattr(booking, 'get_base_tickets_by_event_or_all', AsyncMock(return_value=[mock_ticket_type]))
        monkeypatch.setattr(booking, 'get_ticket_price_for_web', AsyncMock(return_value=2400))
        monkeypatch.setattr(booking, 'publish_write_data_reserve', AsyncMock())
        monkeypatch.setattr(booking, 'publish_write_client_reserve', AsyncMock())
        monkeypatch.setattr(booking, 'publish_update_ticket', mock_publish_cancel)

        mock_s_event, _ = _create_mock_schedule_event(free_seats_child=10, free_seats_adult=10)
        monkeypatch.setattr(booking, 'get_schedule_event', AsyncMock(return_value=mock_s_event))
        monkeypatch.setattr(booking, 'get_user_by_phone', AsyncMock(return_value=None))

        form_data = {
            'ticket_type': '1',
            'adult_name': 'Иван',
            'phone': '+79990001122',
            'email': 'ivan@example.com',
            'child_name': ['Аня'],
            'child_age': ['4'],
        }

        response = client.post('/booking/101', data=form_data)
        assert response.status_code == 500
        assert "Ошибка при создании платежа" in response.text
        assert mock_publish_cancel.called


def test_payment_result_with_payment_find_one(monkeypatch):
    mock_ticket = MagicMock()
    mock_ticket.schedule_event_id = 101
    mock_ticket.status = MagicMock()
    mock_ticket.status.value = 'created'
    mock_ticket.payment_id = "pay_check_123"

    mock_payment = MagicMock()
    mock_payment.status = "succeeded"
    monkeypatch.setattr(Payment, "find_one", MagicMock(return_value=mock_payment))
    monkeypatch.setattr(booking, 'get_ticket', AsyncMock(return_value=mock_ticket))

    with _create_web_client(monkeypatch) as client:
        response = client.get('/payment-result?ticket_id=456')

    assert response.status_code == 200
    assert "Оплата прошла успешно" in response.text


def test_fastapi_imports_without_telegram(monkeypatch):
    import sys
    import importlib
    monkeypatch.setitem(sys.modules, 'telegram', None)
    monkeypatch.setitem(sys.modules, 'telegram.error', None)
    monkeypatch.setitem(sys.modules, 'telegram.ext', None)
    
    # Verify utl_date, utl_text, utl_schedule_changes, db_postgres, booking and web modules can be imported without telegram
    import utilities.utl_date
    importlib.reload(utilities.utl_date)
    from utilities.utl_date import to_moscow_dt, MOSCOW_TZ
    assert MOSCOW_TZ is not None
    assert callable(to_moscow_dt)

    import utilities.utl_text
    importlib.reload(utilities.utl_text)
    from utilities.utl_text import format_receipt_description
    assert callable(format_receipt_description)
    
    import utilities.utl_schedule_changes
    importlib.reload(utilities.utl_schedule_changes)

    import db.db_postgres
    importlib.reload(db.db_postgres)

    import api.web.services.booking_service
    importlib.reload(api.web.services.booking_service)

    import api.web.routes.booking
    importlib.reload(api.web.routes.booking)

    import api.web.main
    importlib.reload(api.web.main)


def _nav_active_hrefs(html: str) -> set[str]:
    import re
    return set(re.findall(r'<a class="[^"]*" href="([^"]+)" aria-current="page"', html))


def test_afisha_filter_links_point_to_afisha(monkeypatch):
    mock_event, _ = _create_mock_theater_event()
    monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[mock_event]))
    with _create_web_client(monkeypatch) as client:
        response = client.get('/afisha')

    assert response.status_code == 200
    assert 'href="/?' not in response.text
    assert 'href="/afisha?age=3' in response.text


def test_event_details_back_link_to_afisha(monkeypatch):
    mock_event, _ = _create_mock_theater_event()
    monkeypatch.setattr(pages, 'get_theater_event', AsyncMock(return_value=mock_event))
    with _create_web_client(monkeypatch) as client:
        plain = client.get('/event/1')
        with_place = client.get('/event/1?place_id=2')

    assert 'href="/afisha"' in plain.text
    assert 'href="/afisha?place_id=2"' in with_place.text


def test_home_page_rendered_with_three_products(monkeypatch):
    from api.web.site_content import PRODUCTS
    with _create_web_client(monkeypatch) as client:
        response = client.get('/')

    assert response.status_code == 200
    for product in PRODUCTS:
        assert f'href="{product["url"]}"' in response.text
        assert product['title'] in response.text
        assert product['teaser'] in response.text


def test_home_page_does_not_query_db(monkeypatch):
    events_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(pages, 'get_all_theater_events_actual', events_mock)
    with _create_web_client(monkeypatch) as client:
        response = client.get('/?age=3')

    assert response.status_code == 200
    assert 'Почему выбирают Домик' in response.text
    events_mock.assert_not_called()


def test_custom_events_page_rendered(monkeypatch):
    with _create_web_client(monkeypatch) as client:
        response = client.get('/custom-events', headers={'Accept-Encoding': 'identity'})

    assert response.status_code == 200
    html = response.content.decode('utf-8')
    # Check key content rendered from CUSTOM_EVENTS
    assert 'Как подарить ребенку' in html
    assert 'Возраст 1+' in html
    assert 'Состав праздника и спектакль подбираются индивидуально' in html
    assert 'tel:+79308011103' in html
    assert 'https://t.me/BabyDomikBot' in html
    assert 'https://vk.com/baby_theater_domik' in html


def test_custom_events_page_has_no_prices(monkeypatch):
    with _create_web_client(monkeypatch) as client:
        pages_html = [client.get('/custom-events').text, client.get('/').text]

    for html in pages_html:
        assert '₽' not in html
        assert '23 000' not in html


def test_studio_page_rendered(monkeypatch):
    from api.web.site_content import STUDIO_GROUPS
    with _create_web_client(monkeypatch) as client:
        response = client.get('/studio')

    assert response.status_code == 200
    # Check that studio groups are rendered
    for group in STUDIO_GROUPS:
        assert group['name'] in response.text
        assert group['teacher'] in response.text
    # Check contacts are present
    assert 'tel:+79308011103' in response.text
    assert 'https://vk.com/baby_theater_domik' in response.text


@pytest.mark.parametrize('path,active', [
    ('/', '/'),
    ('/afisha', '/afisha'),
    ('/event/1', '/afisha'),
    ('/custom-events', '/custom-events'),
    ('/studio', '/studio'),
])
def test_navigation_active_item(monkeypatch, path, active):
    mock_event, _ = _create_mock_theater_event()
    monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[mock_event]))
    monkeypatch.setattr(pages, 'get_theater_event', AsyncMock(return_value=mock_event))
    with _create_web_client(monkeypatch) as client:
        response = client.get(path)

    assert response.status_code == 200
    for href in ('/', '/afisha', '/custom-events', '/studio'):
        assert f'href="{href}"' in response.text
    assert _nav_active_hrefs(response.text) == {active}


@pytest.mark.parametrize('path', ['/', '/afisha', '/custom-events', '/studio'])
def test_pages_have_seo_meta(monkeypatch, path):
    import re
    monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[]))
    with _create_web_client(monkeypatch) as client:
        response = client.get(path)

    html = response.text
    title = re.search(r'<title>(.*?)</title>', html, re.S).group(1).strip()
    assert f'<meta property="og:title" content="{title}">' in html
    assert '<meta name="description"' in html
    assert 'property="og:image"' in html
    assert 'property="og:url"' in html


# ── Return after Telegram login / logout ──────────────────────────────

from api.web.routes.auth import sanitize_next_url


def test_sanitize_next_url_valid():
    assert sanitize_next_url("/afisha") == "/afisha"
    assert sanitize_next_url("/booking/101") == "/booking/101"
    assert sanitize_next_url("/") == "/"


def test_sanitize_next_url_open_redirect():
    assert sanitize_next_url("//evil.com") == "/"
    assert sanitize_next_url("https://evil.com") == "/"


def test_sanitize_next_url_none():
    assert sanitize_next_url(None) == "/"
    assert sanitize_next_url("") == "/"


def test_auth_callback_redirects_to_next(monkeypatch):
    monkeypatch.setattr(
        "api.web.routes.auth.validate_telegram_data",
        lambda data, token: True,
    )
    with _create_web_client(monkeypatch) as client:
        resp = client.get(
            "/auth/telegram/callback",
            params={
                "id": "123",
                "first_name": "Test",
                "auth_date": str(int(__import__("time").time()) + 3600),
                "hash": "abc",
                "next": "/afisha",
            },
            follow_redirects=False,
        )
    assert resp.status_code in (307, 303, 302)
    assert resp.headers["location"].endswith("/afisha")


def test_auth_callback_blocks_open_redirect(monkeypatch):
    monkeypatch.setattr(
        "api.web.routes.auth.validate_telegram_data",
        lambda data, token: True,
    )
    with _create_web_client(monkeypatch) as client:
        resp = client.get(
            "/auth/telegram/callback",
            params={
                "id": "123",
                "first_name": "Test",
                "auth_date": str(int(__import__("time").time()) + 3600),
                "hash": "abc",
                "next": "//evil.com",
            },
            follow_redirects=False,
        )
    assert resp.status_code in (307, 303, 302)
    assert resp.headers["location"].endswith("/")


def test_logout_redirects_to_next(monkeypatch):
    with _create_web_client(monkeypatch) as client:
        resp = client.get("/logout?next=/afisha", follow_redirects=False)
    assert resp.status_code in (307, 303, 302)
    assert resp.headers["location"].endswith("/afisha")


def test_logout_blocks_open_redirect(monkeypatch):
    with _create_web_client(monkeypatch) as client:
        resp = client.get("/logout?next=//evil.com", follow_redirects=False)
    assert resp.status_code in (307, 303, 302)
    assert resp.headers["location"].endswith("/")


def test_layout_auth_url_contains_next(monkeypatch):
    monkeypatch.setattr(pages, 'get_all_theater_events_actual', AsyncMock(return_value=[]))
    with _create_web_client(monkeypatch) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert "next=/" in response.text