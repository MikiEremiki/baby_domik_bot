from datetime import date, datetime, timedelta, timezone
from typing import Collection, List, Type, Sequence, Any, Dict

from sqlalchemy import select, func, DATE, and_, delete, or_, case, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload, Mapped

from db import (
    User, Person, Adult, TheaterEvent, Ticket, Child,
    ScheduleEvent, BaseTicket, Promotion, TypeEvent, BotSettings, UserStatus,
    FeedbackTopic, FeedbackMessage, SpecialTicketPrice, Place,
    ScheduleSyncRun, ScheduleChange, AutoSending, AutoSendingDelivery)
from db.enum import (
    PriceType, TicketStatus, TicketPriceType, AgeType, CustomMadeStatus, UserRole,
    AutoSendingTrigger, TicketSource)
from db.models import CustomMadeFormat, CustomMadeEvent, PersonTicket, UserTicket, Afisha, TheaterEventMaterial
from utilities.utl_schedule_changes import (
    normalize_schedule_snapshot, compute_schedule_diff)


async def get_places(session: AsyncSession) -> Sequence[Place]:
    result = await session.execute(select(Place).order_by(Place.id))
    return result.scalars().all()


async def get_place(session: AsyncSession, place_id: int) -> Place | None:
    if place_id is None:
        return None
    return await session.get(Place, place_id)


async def get_place_by_name(session: AsyncSession, name: str) -> Place | None:
    result = await session.execute(
        select(Place).where(func.lower(Place.name) == name.strip().lower())
    )
    return result.scalars().first()


async def get_default_place(session: AsyncSession) -> Place | None:
    # 1. Check BotSettings for 'DEFAULT_PLACE_ID'
    stmt = select(BotSettings).where(BotSettings.key == 'DEFAULT_PLACE_ID')
    res = await session.execute(stmt)
    setting = res.scalar_one_or_none()
    if setting and setting.value:
        place_id = int(setting.value)
        place = await session.get(Place, place_id)
        if place:
            return place

    # 2. Check Place with name 'Домик'
    place = await get_place_by_name(session, 'Домик')
    if place:
        return place

    raise ValueError('Default place not found')


async def create_place(
        session: AsyncSession,
        name: str,
        address: str,
        link_on_yndx_maps: str | None = None,
        link_about: str | None = None,
        place_id: int | None = None,
        auto_commit: bool = True
) -> Place:
    place_kwargs: Dict[str, str | int | None] = {
        'name': name.strip(),
        'address': address.strip(),
        'link_on_yndx_maps': link_on_yndx_maps.strip() if link_on_yndx_maps else None,
        'link_about': link_about.strip() if link_about else None,
    }
    if place_id is not None:
        place_kwargs['id'] = place_id
    place = Place(**place_kwargs)
    session.add(place)
    if auto_commit:
        await session.commit()
        await session.refresh(place)
    return place


async def update_place(
        session: AsyncSession,
        place_id: int,
        auto_commit: bool = True,
        **kwargs
) -> Place | None:
    place = await session.get(Place, place_id)
    if not place:
        return None
    for key, value in kwargs.items():
        setattr(place, key, value)
    if auto_commit:
        await session.commit()
        await session.refresh(place)
    return place


async def update_places_from_googlesheets(
        session: AsyncSession,
        places,
        auto_commit: bool = True
):
    for _place in places:
        dto_model = _place.to_dto()
        await session.merge(Place(**dto_model))
    if auto_commit:
        await session.commit()


async def attach_user_and_people_to_ticket(
        session: AsyncSession,
        ticket_id,
        user_id,
        people_ids,
        auto_commit: bool = True
):
    result = await (session.execute(
        select(Ticket)
        .where(Ticket.id == ticket_id)
        .options(selectinload(Ticket.people))
    ))
    ticket = result.scalar_one()
    for person_id in people_ids:
        person: Type[Person] | None = await session.get(Person, person_id)
        if person:
            ticket.people.append(person)

    user: Type[User] | None = await session.get(User, user_id)
    ticket.user = user
    if auto_commit:
        await session.commit()


async def sync_table_sequence(session: AsyncSession, table_name: str, pk_col: str = 'id') -> None:
    """
    Синхронизирует значение автоинкрементной последовательности (sequence) PostgreSQL
    с текущим максимальным значением первичного ключа в таблице.
    """
    try:
        bind = session.bind
        if bind is None and hasattr(session, 'get_bind'):
            bind = session.get_bind()
        dialect_name = getattr(getattr(bind, 'dialect', None), 'name', '')
        if dialect_name == 'postgresql':
            stmt = text(
                f"SELECT setval(pg_get_serial_sequence('{table_name}', '{pk_col}'), "
                f"COALESCE(max({pk_col}), 1), max({pk_col}) IS NOT NULL) FROM {table_name}"
            )
            await session.execute(stmt)
    except Exception:
        pass


async def update_base_tickets_from_googlesheets(session: AsyncSession, tickets):
    for _ticket in tickets:
        dto_model = _ticket.to_dto()
        await session.merge(BaseTicket(**dto_model))
    await sync_table_sequence(session, 'base_tickets', 'base_ticket_id')
    await session.commit()


async def update_theater_events_from_googlesheets(
        session: AsyncSession, theater_events):
    for _event in theater_events:
        dto_model = _event.to_dto()
        await session.merge(TheaterEvent(**dto_model))
    await sync_table_sequence(session, 'theater_events', 'id')
    await session.commit()


async def update_custom_made_format_from_googlesheets(
        session: AsyncSession, custom_made_formats):
    for _format in custom_made_formats:
        dto_model = _format.to_dto()
        await session.merge(CustomMadeFormat(**dto_model))
    await session.commit()


async def update_schedule_events_from_googlesheets(
        session: AsyncSession, schedule_events, auto_commit: bool = True
) -> set[int]:
    """
    Импортирует расписание из Google Sheets, пропуская сеансы с незавершенными или
    конфликтными изменениями в журнале PostgreSQL.
    Возвращает множество ID пропущенных сеансов.
    """
    unsynced_ids = await get_unsynced_schedule_event_ids(session)
    skipped_ids = set()

    for _event in schedule_events:
        dto_model = _event.to_dto()
        event_id = dto_model.get('id')
        if event_id in unsynced_ids:
            skipped_ids.add(event_id)
            continue

        # Прекращаем перезапись расчетных остатков свободных мест из Google Sheets
        dto_model.pop('qty_child_free_seat', None)
        dto_model.pop('qty_child_nonconfirm_seat', None)
        dto_model.pop('qty_adult_free_seat', None)
        dto_model.pop('qty_adult_nonconfirm_seat', None)
        await session.merge(ScheduleEvent(**dto_model))

    await sync_table_sequence(session, 'schedule_events', 'id')

    if auto_commit:
        await session.commit()
    return skipped_ids


async def get_email(session: AsyncSession, user_id):
    user = await session.get(User, user_id)
    if user.email:
        return user.email
    else:
        return None


async def get_phone(session: AsyncSession, user_id):
    """
    Возвращает последний сохраненный телефон взрослого пользователя, если он есть.
    Формат хранения: 10 цифр без префикса +7.
    """
    # Ищем любой последний (по person_id) телефон взрослого, связанного с пользователем
    result = await session.execute(
        select(Adult.phone)
        .join(Person, Adult.person_id == Person.id)
        .where(Person.user_id == user_id, Adult.phone.is_not(None))
        .order_by(Adult.person_id.desc())
    )
    phone = result.scalars().first()
    return phone or None


async def count_adult_phones(session: AsyncSession, user_id: int) -> int:
    """
    Возвращает количество уникальных телефонов взрослых, добавленных пользователем.
    """
    result = await session.execute(
        select(func.count(func.distinct(Adult.phone)))
        .join(Person, Adult.person_id == Person.id)
        .where(Person.user_id == user_id, Adult.phone.is_not(None))
    )
    return result.scalar() or 0


async def get_adult_name(session: AsyncSession, user_id):
    """
    Возвращает последнее введенное имя взрослого пользователя, если оно есть.
    """
    result = await session.execute(
        select(Person.name)
        .where(
            Person.user_id == user_id,
            Person.name.is_not(None),
            Person.age_type == AgeType.adult
        )
        .order_by(Person.id.desc())
    )
    adult_name = result.scalars().first()
    return adult_name or None


async def get_child(session: AsyncSession, user_id):
    """
    Возвращает последнее введенное имя ребенка, если оно есть.
    """
    result = await session.execute(
        select(Person.name, Child.age)
        .join(Child, Person.id == Child.person_id)
        .where(
            Person.user_id == user_id,
            Person.name.is_not(None),
            Person.age_type == AgeType.child
        )
        .order_by(Person.id.desc())
    )
    child = result.first()
    return child or None


async def get_children(session: AsyncSession, user_id):
    """
    Возвращает всех детей пользователя.
    """
    result = await session.execute(
        select(Person.name, Child.age, Person.id)
        .join(Child, Person.id == Child.person_id)
        .where(
            Person.user_id == user_id,
            Person.name.is_not(None),
            Person.age_type == AgeType.child
        )
        .order_by(Person.name)
    )
    children = result.all()
    return children


async def get_children_by_phone(
    session: AsyncSession,
    phone: str,
    user_id: int | None = None,
    admin_mode: bool = False,
):
    """
    Возвращает всех детей, привязанных к родителю с указанным телефоном
    (через parent_id взрослого или user_id пользователя с этим телефоном).
    
    Если admin_mode=False и user_id указан, поиск ограничен аккаунтом текущего пользователя:
    взрослый должен быть привязан к этому user_id, а не просто иметь совпадающий телефон.
    Если admin_mode=True, поиск по всей базе (для администраторов).
    """
    if not admin_mode and user_id is not None:
        # Ограничиваем поиск взрослых текущим аккаунтом
        adult_res = await session.execute(
            select(Adult.person_id, Person.user_id)
            .join(Person, Adult.person_id == Person.id)
            .where(
                Adult.phone == phone,
                Person.user_id == user_id
            )
        )
    else:
        adult_res = await session.execute(
            select(Adult.person_id, Person.user_id)
            .join(Person, Adult.person_id == Person.id)
            .where(Adult.phone == phone)
        )
    adult_rows = adult_res.all()
    if not adult_rows:
        return []

    adult_person_ids = {row[0] for row in adult_rows if row[0] is not None}
    user_ids_from_adult = {row[1] for row in adult_rows if row[1] is not None}

    conditions = []
    if adult_person_ids:
        conditions.append(Person.parent_id.in_(adult_person_ids))
    if user_ids_from_adult:
        conditions.append(Person.user_id.in_(user_ids_from_adult))

    if not conditions:
        return []

    query = (
        select(Person.name, Child.age, Person.id)
        .join(Child, Person.id == Child.person_id)
        .where(
            Person.age_type == AgeType.child,
            Person.name.is_not(None),
            or_(*conditions)
        )
        .distinct()
        .order_by(Person.name)
    )
    if not admin_mode and user_id is not None:
        query = query.where(Person.user_id == user_id)
    result = await session.execute(query)
    children = result.all()
    return children


async def search_children(
    session: AsyncSession,
    name_query: str | None = None,
    age_query: float | int | None = None,
    limit: int = 50,
    user_id: int | None = None,
    admin_mode: bool = False,
):
    """
    Поиск детей по подстроке имени (ilike) или возрасту.
    
    Если admin_mode=False и user_id указан, поиск ограничен детьми текущего аккаунта.
    Если admin_mode=True, поиск по всей базе (для администраторов).
    """
    query = (
        select(Person.name, Child.age, Person.id)
        .join(Child, Person.id == Child.person_id)
        .where(
            Person.age_type == AgeType.child,
            Person.name.is_not(None),
        )
    )
    if name_query:
        query = query.where(Person.name.ilike(f"%{name_query.strip()}%"))
    if age_query is not None:
        try:
            query = query.where(Child.age == float(age_query))
        except (ValueError, TypeError):
            pass
    if not admin_mode and user_id is not None:
        query = query.where(Person.user_id == user_id)
    query = query.distinct().order_by(Person.name).limit(limit)
    result = await session.execute(query)
    return result.all()


async def get_adult_person_id_by_phone(session: AsyncSession, phone: str):
    """
    Возвращает ID Person для взрослого по его номеру телефона.
    """
    res = await session.execute(
        select(Person.id)
        .join(Adult)
        .where(Adult.phone == phone)
        .order_by(Person.id.desc())
    )
    return res.scalars().first()


async def get_user_by_phone(session: AsyncSession, phone: str) -> User | None:
    """Возвращает объект User по номеру телефона взрослого"""
    result = await session.execute(
        select(User)
        .join(Person, User.user_id == Person.user_id)
        .join(Adult, Person.id == Adult.person_id)
        .where(Adult.phone == phone)
        .limit(1)
    )
    return result.scalars().first()


async def create_people(
        session: AsyncSession,
        user_id,
        client_data,
):
    # TODO Исправить ошибку при вводе одинаковых имен
    session.autoflush = False

    people_ids = []
    name_adult = client_data['name_adult']
    phone = client_data['phone']
    data_children = client_data['data_children']
    user: Type[User] | None = await session.get(User, user_id)

    if user is None:
        raise ValueError(f"User with ID {user_id} does not exist")

    query = (
        select(Person)
        .where(
            Person.name == name_adult,
            Person.age_type == AgeType.adult,
            Person.user_id == user_id,
        )
    )
    res = await session.execute(query)
    res = res.scalars().all()
    if res:
        person = res[0]
        adult = person.adult
        adult.phone = phone
    else:
        person = Person(name=name_adult, age_type=AgeType.adult, user_id=user_id)
        session.add(person)
        adult = Adult(phone=phone)
        session.add(adult)
        person.adult = adult
        await session.flush()
    people_ids.append(adult.person_id)

    parent_id = adult.person_id

    if client_data.get('flag_stub_children'):
        await session.commit()
        return people_ids

    for item in data_children:
        name_child = item[0]
        age = item[1].replace(',', '.')
        query = (
            select(Person)
            .where(
                Person.name == name_child,
                Person.age_type == AgeType.child,
                Person.user_id == user_id,
            )
        )
        res = await session.execute(query)
        res = res.scalars().all()
        if res:
            person = res[0]
            child = person.child
            child.age = float(age)
            if person.parent_id is None:
                person.parent_id = parent_id
        else:
            person = Person(
                name=name_child,
                age_type=AgeType.child,
                user_id=user_id,
                parent_id=parent_id
            )
            session.add(person)
            child = Child(age=age)
            session.add(child)
            person.child = child
            await session.flush()
        people_ids.append(child.person_id)

    await session.commit()
    return people_ids


async def create_user(
        session: AsyncSession,
        user_id,
        chat_id,
        *,
        username=None,
        email=None,
        agreement_received=None,
        is_privilege=None,
):
    user = User(
        user_id=user_id,
        chat_id=chat_id,
        username=username,
        email=email,
        agreement_received=agreement_received,
        is_privilege=is_privilege,
    )
    session.add(user)
    await session.commit()
    return user


async def create_person(session: AsyncSession, user_id, name, age_type, parent_id=None):
    user: Type[User] | None = await session.get(User, user_id)

    if user is None:
        raise ValueError(f"User with ID {user_id} does not exist")

    person = Person(name=name, age_type=age_type, parent_id=parent_id)
    user.people.append(person)

    await session.commit()
    return person


async def create_adult(session: AsyncSession, user_id, name, phone):
    person = await create_person(session, user_id, name, AgeType.adult)
    await session.refresh(person)
    adult = Adult(phone=phone)
    person.adult = adult

    await session.commit()
    return adult


async def create_child(
        session: AsyncSession,
        user_id,
        name,
        age=None,
        birthdate=None,
        parent_id=None,
):
    person = await create_person(
        session, user_id, name, AgeType.child, parent_id=parent_id)
    await session.refresh(person)
    child = Child(age=age, birthdate=birthdate)
    person.child = child

    await session.commit()
    return child


async def create_base_ticket(
        session: AsyncSession,
        base_ticket_id,
        flag_active,
        name,
        cost_main,
        cost_privilege,
        period_start_change_price,
        period_end_change_price,
        cost_main_in_period,
        cost_privilege_in_period,
        quality_of_children,
        quality_of_adult,
        quality_of_add_adult,
        quality_visits,
):
    base_ticket = BaseTicket(
        base_ticket_id=base_ticket_id,
        flag_active=flag_active,
        name=name,
        cost_main=cost_main,
        cost_privilege=cost_privilege,
        period_start_change_price=period_start_change_price,
        period_end_change_price=period_end_change_price,
        cost_main_in_period=cost_main_in_period,
        cost_privilege_in_period=cost_privilege_in_period,
        quality_of_children=quality_of_children,
        quality_of_adult=quality_of_adult,
        quality_of_add_adult=quality_of_add_adult,
        quality_visits=quality_visits,
    )
    session.add(base_ticket)
    await session.commit()
    return base_ticket


async def create_ticket(
        session: AsyncSession,
        base_ticket_id,
        price,
        schedule_event_id,
        promo_id=None,
        status=TicketStatus.CREATED,
        notes=None,
        payment_id=None,
        idempotency_id=None,
        source: TicketSource | None = None,
        email: str | None = None,
        phone: int | None = None,
        auto_commit: bool = True,
):
    if source is None:
        source = TicketSource.BOT

    ticket = Ticket(
        base_ticket_id=base_ticket_id,
        price=price,
        schedule_event_id=schedule_event_id,
        promo_id=promo_id,
        status=status,
        notes=notes,
        email=email,
        phone=phone,
        payment_id=payment_id,
        idempotency_id=idempotency_id,
        source=source,
    )
    session.add(ticket)
    if auto_commit:
        await session.commit()
    else:
        await session.flush()
    return ticket


async def create_booking_ticket(
        session: AsyncSession,
        base_ticket_id: int,
        schedule_event_id: int,
        price: int,
        adult_name: str,
        phone: int,
        email: str,
        child_names: list[str] | None = None,
        child_ages: list[int] | None = None,
        promo_code: str | None = None,
        promo_id: int | None = None,
        found_chat_id: int | None = None,
) -> Ticket:
    """Создает билет через сайт: Ticket, Person (взрослый + дети), Adult, Child, PersonTicket, UserTicket.

    Возвращает созданный Ticket. Коммит не делает — вызывающий код решает, когда коммитить.
    """
    child_names = child_names or []
    child_ages = child_ages or []

    # Создаем взрослого
    person_adult = Person(
        name=adult_name,
        age_type=AgeType.adult,
        user_id=found_chat_id if found_chat_id else None,
    )
    session.add(person_adult)
    await session.flush()

    adult = Adult(phone=str(phone), person_id=person_adult.id)
    session.add(adult)

    # Создаем детей
    children_persons: list[Person] = []
    for i in range(len(child_names)):
        person_child = Person(
            name=child_names[i],
            age_type=AgeType.child,
            parent_id=person_adult.id,
        )
        session.add(person_child)
        await session.flush()

        child = Child(age=child_ages[i], person_id=person_child.id)
        session.add(child)
        children_persons.append(person_child)

    await session.flush()

    # Создаем билет
    ticket = Ticket(
        base_ticket_id=base_ticket_id,
        schedule_event_id=schedule_event_id,
        status=TicketStatus.CREATED,
        notes=f"Сайт: {email}\nPromo: {promo_code if promo_code else 'None'}",
        email=email.strip().lower() if email else None,
        phone=phone,
        payment_id=None,
        price=price,
        source=TicketSource.WEBSITE,
    )
    session.add(ticket)
    await session.flush()

    # Связываем персон с билетом
    session.add(PersonTicket(person_id=person_adult.id, ticket_id=ticket.id))
    for pc in children_persons:
        session.add(PersonTicket(person_id=pc.id, ticket_id=ticket.id))

    if found_chat_id:
        session.add(UserTicket(user_id=found_chat_id, ticket_id=ticket.id))

    return ticket


async def create_transferred_ticket(
        session: AsyncSession,
        original_ticket: Ticket,
        base_ticket_id: int,
        price: int,
        schedule_event_id: int,
) -> Ticket:
    """Создает новый билет при переносе: наследует source, email и phone из исходного билета.

    Возвращает созданный Ticket. Коммит не делает — вызывающий код решает, когда коммитить.
    """
    ticket = Ticket(
        base_ticket_id=base_ticket_id,
        price=price,
        schedule_event_id=schedule_event_id,
        promo_id=original_ticket.promo_id,
        status=TicketStatus.CREATED,
        notes=original_ticket.notes,
        email=original_ticket.email,
        phone=original_ticket.phone,
        source=original_ticket.source,
    )
    session.add(ticket)
    await session.flush()
    return ticket


async def create_type_event(
        session: AsyncSession,
        name,
        name_alias,
        base_price_gift=None,
        notes=None,
        type_event_id=None,
):
    type_event = TypeEvent(
        id=type_event_id,
        name=name,
        name_alias=name_alias,
        base_price_gift=base_price_gift,
        notes=notes,
    )
    session.add(type_event)
    await session.commit()
    return type_event


async def create_theater_event(
        session: AsyncSession,
        name,
        min_age_child=0,
        show_emoji='',
        duration=None,
        max_age_child=0,
        flag_premier=False,
        flag_active_repertoire=False,
        flag_active_bd=False,
        max_num_child_bd=8,
        max_num_adult_bd=10,
        flag_indiv_cost=False,
        price_type=PriceType.NONE,
        theater_event_id=None,
        note=None,
):
    if theater_event_id is None:
        await sync_table_sequence(session, 'theater_events', 'id')

    theater_event = TheaterEvent(
        id=theater_event_id,
        name=name,
        min_age_child=min_age_child,
        show_emoji=show_emoji,
        duration=duration,
        max_age_child=max_age_child,
        flag_premier=flag_premier,
        flag_active_repertoire=flag_active_repertoire,
        flag_active_bd=flag_active_bd,
        max_num_child_bd=max_num_child_bd,
        max_num_adult_bd=max_num_adult_bd,
        flag_indiv_cost=flag_indiv_cost,
        price_type=price_type,
        note=note
    )
    session.add(theater_event)
    await session.commit()
    return theater_event


async def create_schedule_event(
        session: AsyncSession,
        type_event_id,
        theater_event_id,
        flag_turn_in_bot,
        datetime_event,
        qty_child=0,
        qty_child_free_seat=None,
        qty_child_nonconfirm_seat=0,
        qty_adult=0,
        qty_adult_free_seat=None,
        qty_adult_nonconfirm_seat=0,
        flag_gift=False,
        flag_christmas_tree=False,
        flag_santa=False,
        ticket_price_type=TicketPriceType.NONE,
        schedule_event_id=None,
        base_ticket_ids: list[int] | None = None,
        place_id: int | None = None,
        auto_commit: bool = True,
        author_id: int | None = None,
        author_name: str | None = None,
        source: str = 'schedule_hl',
        operation_key: str | None = None,
        record_change: bool = True,
):
    # Защита от повторного создания по стабильному ключу операции
    if operation_key:
        res = await session.execute(
            select(ScheduleChange).where(ScheduleChange.operation_key == operation_key)
        )
        existing_change = res.scalars().first()
        if existing_change:
            existing_event = await session.get(ScheduleEvent, existing_change.schedule_event_id)
            if existing_event:
                return existing_event

    # Автоинициализация свободных мест, если не заданы явно
    if qty_child_free_seat is None:
        qty_child_free_seat = qty_child
    if qty_adult_free_seat is None:
        qty_adult_free_seat = qty_adult

    if schedule_event_id is None:
        await sync_table_sequence(session, 'schedule_events', 'id')

    se_kwargs = {
        'type_event_id': type_event_id,
        'theater_event_id': theater_event_id,
        'place_id': place_id,
        'flag_turn_in_bot': flag_turn_in_bot,
        'datetime_event': datetime_event,
        'qty_child': qty_child,
        'qty_child_free_seat': qty_child_free_seat,
        'qty_child_nonconfirm_seat': qty_child_nonconfirm_seat,
        'qty_adult': qty_adult,
        'qty_adult_free_seat': qty_adult_free_seat,
        'qty_adult_nonconfirm_seat': qty_adult_nonconfirm_seat,
        'flag_gift': flag_gift,
        'flag_christmas_tree': flag_christmas_tree,
        'flag_santa': flag_santa,
        'ticket_price_type': ticket_price_type,
    }
    if schedule_event_id is not None:
        se_kwargs['id'] = schedule_event_id

    schedule_event = ScheduleEvent(**se_kwargs)

    # Привязка базовых билетов (Many-to-Many) при наличии
    if base_ticket_ids:
        res = await session.execute(
            select(BaseTicket).where(BaseTicket.base_ticket_id.in_(base_ticket_ids))
        )
        schedule_event.base_tickets = list(res.scalars().all())

    session.add(schedule_event)
    await session.flush()

    if record_change:
        snapshot_after = normalize_schedule_snapshot(schedule_event, base_ticket_ids=base_ticket_ids)
        changed_fields, _ = compute_schedule_diff(None, snapshot_after)
        change = ScheduleChange(
            schedule_event_id=schedule_event.id,
            author_id=author_id,
            author_name=author_name,
            source=source,
            operation_key=operation_key,
            operation_type='create',
            snapshot_before=None,
            snapshot_after=snapshot_after,
            changed_fields=changed_fields,
            report_status='pending',
            sync_status='pending',
        )
        session.add(change)

    if auto_commit:
        await session.commit()
    return schedule_event


async def create_custom_made_event(
        session: AsyncSession,
        place,
        address,
        date,
        time,
        age,
        qty_child,
        qty_adult,
        name_child,
        name,
        phone,
        user_id,
        custom_made_format_id,
        theater_event_id,
        *,
        note=None,
        status=CustomMadeStatus.CREATED,
        ticket_id=None,
):
    custom_made_event = CustomMadeEvent(
        place=place,
        address=address,
        date=date,
        time=time,
        age=age,
        qty_child=qty_child,
        qty_adult=qty_adult,
        name_child=name_child,
        name=name,
        phone=phone,
        note=note,
        status=status,
        user_id=user_id,
        custom_made_format_id=custom_made_format_id,
        theater_event_id=theater_event_id,
        ticket_id=ticket_id,
    )
    session.add(custom_made_event)
    await session.commit()
    return custom_made_event


async def get_user(session: AsyncSession,
                   user_id: int):
    return await session.get(User, user_id)


async def get_person(session: AsyncSession,
                      person_id: int):
    return await session.get(Person, person_id)


async def get_base_ticket(session: AsyncSession,
                          base_ticket_id: int):
    return await session.get(BaseTicket, base_ticket_id)


async def get_or_create_custom_base_ticket(
    session: AsyncSession,
    quality_of_children: int,
    quality_of_adult: int,
    cost: int | float,
) -> BaseTicket:
    """
    Находит или создает индивидуальный базовый билет с base_ticket_id >= 1000.
    """
    cost_int = int(cost)
    query = select(BaseTicket).where(
        BaseTicket.flag_individual.is_(True),
        BaseTicket.quality_of_children == quality_of_children,
        BaseTicket.quality_of_adult == quality_of_adult,
        BaseTicket.cost_main == cost_int,
        BaseTicket.base_ticket_id >= 1000,
    )
    res = await session.execute(query)
    existing = res.scalars().first()
    if existing:
        return existing

    max_id_query = select(func.max(BaseTicket.base_ticket_id)).where(
        BaseTicket.base_ticket_id >= 1000
    )
    max_id_res = await session.execute(max_id_query)
    max_id = max_id_res.scalar()
    new_base_ticket_id = (max_id + 1) if max_id is not None else 1000

    name = f"Индивидуальный ({quality_of_children} дет. + {quality_of_adult} взр.)"
    new_ticket = BaseTicket(
        base_ticket_id=new_base_ticket_id,
        flag_active=True,
        flag_individual=True,
        name=name,
        cost_main=cost_int,
        cost_privilege=cost_int,
        cost_main_in_period=cost_int,
        cost_privilege_in_period=cost_int,
        quality_of_children=quality_of_children,
        quality_of_adult=quality_of_adult,
        quality_of_add_adult=0,
        quality_visits=1,
    )
    session.add(new_ticket)
    await session.commit()
    return new_ticket


async def get_ticket(session: AsyncSession,
                     ticket_id: int):
    result = await session.execute(
        select(Ticket)
        .where(Ticket.id == ticket_id)
        .options(
            selectinload(Ticket.people).selectinload(Person.adult),
            selectinload(Ticket.people).selectinload(Person.child),
            selectinload(Ticket.user),
            selectinload(Ticket.schedule_event)
                .selectinload(ScheduleEvent.theater_event)
                .selectinload(TheaterEvent.base_tickets),
            selectinload(Ticket.schedule_event).selectinload(ScheduleEvent.place),
            selectinload(Ticket.base_ticket),
        )
    )
    return result.scalar_one_or_none()


async def get_type_event(
        session: AsyncSession,
        type_event_id: Mapped[int] | int
) -> TypeEvent | None:
    result = await session.execute(
        select(TypeEvent)
        .where(TypeEvent.id == type_event_id)
    )
    return result.scalar_one_or_none()


async def get_theater_event(
        session: AsyncSession,
        theater_event_id: Mapped[int] | int
) -> TheaterEvent | None:
    result = await session.execute(
        select(TheaterEvent)
        .where(TheaterEvent.id == theater_event_id)
        .options(
            selectinload(TheaterEvent.schedule_events),
            selectinload(TheaterEvent.materials)
        )
    )
    event = result.scalar_one_or_none()
    if event and event.schedule_events:
        await populate_schedule_events_seats(session, event.schedule_events)
    return event


async def get_schedule_event(
        session: AsyncSession,
        schedule_event_id: Mapped[int] | int,
        actual_only: bool = False,
        from_datetime: datetime | None = None,
) -> ScheduleEvent | None:
    query = (
        select(ScheduleEvent)
        .where(ScheduleEvent.id == schedule_event_id)
        .options(
            selectinload(ScheduleEvent.theater_event).selectinload(TheaterEvent.base_tickets),
            selectinload(ScheduleEvent.type_event).selectinload(TypeEvent.base_tickets),
            selectinload(ScheduleEvent.base_tickets)
        )
    )
    if actual_only:
        query = query.where(
            ScheduleEvent.flag_turn_in_bot == True,
            ScheduleEvent.datetime_event >= (from_datetime or datetime.now())
        )
    result = await session.execute(query)
    event = result.scalar_one_or_none()
    if event:
        await populate_schedule_events_seats(session, [event])
    return event


async def get_users_by_ids(session: AsyncSession,
                           user_id: Collection[int]):
    query = select(User).where(
        User.user_id.in_(user_id))
    result = await session.execute(query)
    return result.scalars().all()


async def get_usernames_by_ids(session: AsyncSession,
                               user_ids: Collection[int]) -> dict:
    """Возвращает {user_id: username | None} без загрузки связей User."""
    if not user_ids:
        return {}
    query = select(User.user_id, User.username).where(
        User.user_id.in_(user_ids))
    result = await session.execute(query)
    return {row[0]: row[1] for row in result.all()}


async def get_persons_by_user_ids(session: AsyncSession,
                                  user_id: Collection[int]):
    query = select(Person).where(
        Person.user_id.in_(user_id))
    result = await session.execute(query)
    return result.scalars().all()


async def get_base_tickets_by_ids(session: AsyncSession,
                                  base_ticket_id: Collection[int]):
    query = select(BaseTicket).where(
        BaseTicket.base_ticket_id.in_(base_ticket_id))
    result = await session.execute(query)
    return result.scalars().all()


async def get_tickets_by_ids(session: AsyncSession,
                             ticket_id: Collection[int]):
    query = select(Ticket).where(
        Ticket.id.in_(ticket_id))
    result = await session.execute(query)
    return result.scalars().all()


async def get_theater_events_by_ids(session: AsyncSession,
                                    theater_event_ids: Collection[int]):
    query = select(TheaterEvent).where(
        TheaterEvent.id.in_(theater_event_ids))
    result = await session.execute(query)
    return result.scalars().all()


async def get_schedule_events_by_ids(session: AsyncSession,
                                     schedule_event_ids: Collection[int],
                                     actual_only: bool = False,
                                     from_datetime: datetime | None = None):
    query = select(ScheduleEvent).where(
        ScheduleEvent.id.in_(schedule_event_ids)
    )
    if actual_only:
        query = query.where(
            ScheduleEvent.flag_turn_in_bot == True,
            ScheduleEvent.datetime_event >= (from_datetime or datetime.now())
        )
    query = query.order_by(ScheduleEvent.datetime_event)
    result = await session.execute(query)
    events = result.scalars().all()
    if events:
        await populate_schedule_events_seats(session, events)
    return events


async def get_promotion(session: AsyncSession,
                        promotion_id: int):
    query = select(Promotion).where(Promotion.id == promotion_id).options(
        selectinload(Promotion.type_events),
        selectinload(Promotion.theater_events),
        selectinload(Promotion.base_tickets),
        selectinload(Promotion.schedule_events)
    )
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def get_custom_made_format(session: AsyncSession,
                                 custom_made_format_id: int):
    return await session.get(CustomMadeFormat, custom_made_format_id)


async def get_custom_made_event(session: AsyncSession,
                                custom_made_event_id: int):
    return await session.get(CustomMadeEvent, custom_made_event_id)


async def get_all_tickets_by_status(session: AsyncSession,
                                    status: TicketStatus):
    query = select(Ticket).where(Ticket.status == status)
    result = await session.execute(query)
    return result.scalars().all()


async def get_all_base_tickets(session: AsyncSession):
    query = select(BaseTicket).order_by(BaseTicket.base_ticket_id)
    result = await session.execute(query)
    return result.scalars().all()


async def get_all_base_tickets_actual(session: AsyncSession):
    query = select(BaseTicket).where(BaseTicket.flag_active == True).order_by(BaseTicket.base_ticket_id)
    result = await session.execute(query)
    return result.scalars().all()


async def get_all_theater_events(session: AsyncSession):
    query = select(TheaterEvent)
    result = await session.execute(query)
    return result.scalars().all()


async def get_all_theater_events_actual(session: AsyncSession):
    query = select(TheaterEvent).where(
        or_(TheaterEvent.flag_active_repertoire == True, TheaterEvent.flag_active_bd == True),
    ).options(
        selectinload(TheaterEvent.schedule_events).selectinload(ScheduleEvent.type_event),
    )
    result = await session.execute(query)
    theater_events = result.scalars().all()
    all_schedules = []
    for te in theater_events:
        if te.schedule_events:
            all_schedules.extend(te.schedule_events)
    if all_schedules:
        await populate_schedule_events_seats(session, all_schedules)
    return theater_events


async def get_all_type_events(session: AsyncSession):
    query = select(TypeEvent).order_by(TypeEvent.id)
    result = await session.execute(query)
    return result.scalars().all()


async def get_all_schedule_events(session: AsyncSession):
    query = select(ScheduleEvent).options(
        selectinload(ScheduleEvent.theater_event),
        selectinload(ScheduleEvent.type_event)
    )
    result = await session.execute(query)
    return result.scalars().all()


async def get_all_schedule_events_actual(session: AsyncSession):
    query = select(ScheduleEvent).where(
        ScheduleEvent.datetime_event >= datetime.now()
    ).options(
        selectinload(ScheduleEvent.theater_event),
        selectinload(ScheduleEvent.type_event)
    ).order_by(ScheduleEvent.datetime_event)
    result = await session.execute(query)
    events = result.scalars().all()
    if events:
        await populate_schedule_events_seats(session, events)
    return events


async def get_schedule_events_filtered(
        session: AsyncSession,
        actual_only: bool = True,
        type_id: int | str | None = None,
        month: int | str | None = None,
        from_datetime: datetime | None = None,
        to_datetime: datetime | None = None,
        flag_turn_in_bot: str | None = None,
        populate_seats: bool = True
):
    query = select(ScheduleEvent).options(
        selectinload(ScheduleEvent.theater_event),
        selectinload(ScheduleEvent.type_event)
    )
    if actual_only:
        query = query.where(ScheduleEvent.datetime_event >= datetime.now())

    if type_id and type_id != 'all':
        query = query.where(ScheduleEvent.type_event_id == int(type_id))

    if month and month != 'all':
        query = query.where(func.extract('month', ScheduleEvent.datetime_event) == int(month))

    if from_datetime:
        query = query.where(ScheduleEvent.datetime_event >= from_datetime)

    if to_datetime:
        query = query.where(ScheduleEvent.datetime_event <= to_datetime)

    if flag_turn_in_bot and flag_turn_in_bot != 'none':
        query = query.where(ScheduleEvent.flag_turn_in_bot == True)

    query = query.order_by(ScheduleEvent.datetime_event)
    result = await session.execute(query)
    events = result.scalars().all()
    if events and populate_seats:
        await populate_schedule_events_seats(session, events)
    return events


async def get_promotion_by_code(session: AsyncSession,
                               code: str):
    query = select(Promotion).where(Promotion.code == code).options(
        selectinload(Promotion.type_events),
        selectinload(Promotion.theater_events),
        selectinload(Promotion.base_tickets),
        selectinload(Promotion.schedule_events)
    )
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def get_active_promotions_as_options(session: AsyncSession):
    query = select(Promotion).where(
        Promotion.flag_active == True,
        Promotion.is_visible_as_option == True
    )
    result = await session.execute(query)
    return result.scalars().all()


async def increment_promotion_usage(session: AsyncSession, promotion_id: int):
    promo = await session.get(Promotion, promotion_id)
    if promo:
        promo.count_of_usage = (promo.count_of_usage or 0) + 1
        await session.commit()


async def get_promotion_usage_count_by_user(session: AsyncSession, promotion_id: int, user_id: int) -> int:
    # Считаем количество успешных оплат (уникальных payment_id), где был применен этот промокод
    query = (
        select(func.count(func.distinct(Ticket.payment_id)))
        .join(Ticket.user)
        .where(
            Ticket.promo_id == promotion_id,
            User.user_id == user_id,
            Ticket.status.in_([TicketStatus.PAID, TicketStatus.APPROVED])
        )
    )
    result = await session.execute(query)
    return result.scalar() or 0


async def update_promotions_from_googlesheets(session: AsyncSession, promotions):
    # Обновляем только простые поля промоакций, ограничения по связям не загружаем из таблиц
    allowed_fields = {
        'id', 'name', 'code', 'discount', 'start_date', 'expire_date',
        'for_who_discount', 'flag_active', 'is_visible_as_option',
        'count_of_usage', 'max_count_of_usage', 'max_usage_per_user',
        'min_purchase_sum', 'description_user', 'requires_verification',
        'verification_text', 'discount_type'
    }
    for _promotion in promotions:
        dto_model = {k: v for k, v in _promotion.to_dto().items() if k in allowed_fields}
        await session.merge(Promotion(**dto_model))
    await session.commit()


async def update_special_ticket_prices_from_googlesheets(
    session: AsyncSession,
    special_ticket_prices: dict
):
    """
    Обновляет таблицу special_ticket_prices на основе словаря, полученного из Google Sheets.
    Ожидаемый формат словаря:
    {
        option: {
            'будни': { base_ticket_id: price },
            'выходные': { base_ticket_id: price }
        }
    }
    """
    await session.execute(delete(SpecialTicketPrice))

    for option, types in special_ticket_prices.items():
        weekday_prices = types.get('будни', {})
        weekend_prices = types.get('выходные', {})

        # Собираем все base_ticket_id для этой опции
        all_ids = set(weekday_prices.keys()) | set(weekend_prices.keys())

        for bt_id in all_ids:
            price_weekday = weekday_prices.get(bt_id)
            price_weekend = weekend_prices.get(bt_id)

            new_price = SpecialTicketPrice(
                option=str(option),
                base_ticket_id=bt_id,
                price_weekday=price_weekday,
                price_weekend=price_weekend
            )
            session.add(new_price)

    await session.commit()


async def get_special_ticket_price(
    session: AsyncSession,
    option: Any,
    base_ticket_id: int,
    type_ticket_price: str
):
    query = select(SpecialTicketPrice).where(
        SpecialTicketPrice.option == str(option),
        SpecialTicketPrice.base_ticket_id == base_ticket_id
    )
    result = await session.execute(query)
    spec_price = result.scalar_one_or_none()

    if spec_price:
        if type_ticket_price == 'будни':
            return spec_price.price_weekday
        else:
            return spec_price.price_weekend
    return None


async def get_all_promotions(session: AsyncSession):
    query = select(Promotion).order_by(Promotion.id)
    result = await session.execute(query)
    return result.scalars().all()


async def get_all_promotions_actual(session: AsyncSession):
    query = select(Promotion).where(
        Promotion.flag_active == True,
        or_(Promotion.expire_date == None, Promotion.expire_date >= datetime.now())
    ).order_by(Promotion.id)
    result = await session.execute(query)
    return result.scalars().all()


async def create_promotion(session: AsyncSession, promotion_data: dict):
    # Извлекаем списки ID для связей Many-to-Many
    type_event_ids = promotion_data.pop('type_event_ids', []) or []
    theater_event_ids = promotion_data.pop('theater_event_ids', []) or []
    base_ticket_ids = promotion_data.pop('base_ticket_ids', []) or []
    schedule_event_ids = promotion_data.pop('schedule_event_ids', []) or []

    promotion = Promotion(**promotion_data)

    if type_event_ids:
        res = await session.execute(select(TypeEvent).where(TypeEvent.id.in_(type_event_ids)))
        promotion.type_events = list(res.scalars().all())
    if theater_event_ids:
        res = await session.execute(select(TheaterEvent).where(TheaterEvent.id.in_(theater_event_ids)))
        promotion.theater_events = list(res.scalars().all())
    if base_ticket_ids:
        res = await session.execute(select(BaseTicket).where(BaseTicket.base_ticket_id.in_(base_ticket_ids)))
        promotion.base_tickets = list(res.scalars().all())
    if schedule_event_ids:
        res = await session.execute(select(ScheduleEvent).where(ScheduleEvent.id.in_(schedule_event_ids)))
        promotion.schedule_events = list(res.scalars().all())

    session.add(promotion)
    await session.commit()
    await session.refresh(promotion)
    return promotion


async def update_promotion(session: AsyncSession, promotion_id: int, promotion_data: dict):
    # Используем selectinload для загрузки связей
    query = select(Promotion).where(Promotion.id == promotion_id).options(
        selectinload(Promotion.type_events),
        selectinload(Promotion.theater_events),
        selectinload(Promotion.base_tickets),
        selectinload(Promotion.schedule_events)
    )
    result = await session.execute(query)
    promotion = result.scalar_one_or_none()

    if promotion:
        if 'code' in promotion_data:
            promotion_data['code'] = promotion_data['code'].strip().upper()

        # Обработка связей M2M
        if 'type_event_ids' in promotion_data:
            ids = promotion_data.pop('type_event_ids') or []
            res = await session.execute(select(TypeEvent).where(TypeEvent.id.in_(ids)))
            promotion.type_events = list(res.scalars().all())

        if 'theater_event_ids' in promotion_data:
            ids = promotion_data.pop('theater_event_ids') or []
            res = await session.execute(select(TheaterEvent).where(TheaterEvent.id.in_(ids)))
            promotion.theater_events = list(res.scalars().all())

        if 'base_ticket_ids' in promotion_data:
            ids = promotion_data.pop('base_ticket_ids') or []
            res = await session.execute(select(BaseTicket).where(BaseTicket.base_ticket_id.in_(ids)))
            promotion.base_tickets = list(res.scalars().all())

        if 'schedule_event_ids' in promotion_data:
            ids = promotion_data.pop('schedule_event_ids') or []
            res = await session.execute(select(ScheduleEvent).where(ScheduleEvent.id.in_(ids)))
            promotion.schedule_events = list(res.scalars().all())

        for key, value in promotion_data.items():
            setattr(promotion, key, value)
        await session.commit()
        await session.refresh(promotion)
    return promotion


async def toggle_promotion_active(session: AsyncSession, promotion_id: int):
    promotion = await session.get(Promotion, promotion_id)
    if promotion:
        promotion.flag_active = not promotion.flag_active
        await session.commit()
        await session.refresh(promotion)
    return promotion


async def toggle_promotion_visible(session: AsyncSession, promotion_id: int):
    promotion = await session.get(Promotion, promotion_id)
    if promotion:
        promotion.is_visible_as_option = not promotion.is_visible_as_option
        await session.commit()
        await session.refresh(promotion)
    return promotion


async def get_person_ticket_by_ticket_id(session: AsyncSession, ticket_id: int):
    result = await session.execute(
        select(PersonTicket).where(PersonTicket.ticket_id == ticket_id)
    )
    return result.scalars().first()


async def get_all_custom_made_format(session: AsyncSession):
    query = select(CustomMadeFormat)
    result = await session.execute(query)
    return result.scalars().all()


async def get_base_tickets_by_event_or_all(
        schedule_event: ScheduleEvent,
        theater_event: TheaterEvent,
        type_event: TypeEvent,
        session: AsyncSession
) -> List[BaseTicket] | None:
    if schedule_event.base_tickets:
        base_tickets = schedule_event.base_tickets
    elif theater_event.base_tickets:
        base_tickets = theater_event.base_tickets
    elif type_event.base_tickets:
        base_tickets = type_event.base_tickets
    else:
        base_tickets = await get_all_base_tickets(session)
        sorted(base_tickets, key=lambda x: x.base_ticket_id)
    base_tickets = sorted(base_tickets, key=lambda x: x.base_ticket_id)
    return base_tickets


async def get_schedule_events_by_theater_event_ids(
        session: AsyncSession, theater_event_ids: List[int]):
    query = select(ScheduleEvent).where(
        ScheduleEvent.theater_event_id.in_(theater_event_ids))
    result = await session.execute(query)
    return result.scalars().all()


async def get_schedule_events_by_type(
        session: AsyncSession, type_event_id: List[int]):
    query = select(ScheduleEvent).where(
        ScheduleEvent.type_event_id.in_(type_event_id))
    result = await session.execute(query)
    return result.scalars().all()


async def get_schedule_events_by_type_actual(
        session: AsyncSession,
        type_event_id: List[int],
        from_datetime: datetime | None = None,
):
    query = select(ScheduleEvent).where(
        ScheduleEvent.type_event_id.in_(type_event_id),
        ScheduleEvent.datetime_event >= (from_datetime or datetime.now())
    ).order_by(ScheduleEvent.datetime_event)
    result = await session.execute(query)
    events = result.scalars().all()
    if events:
        await populate_schedule_events_seats(session, events)
    return events


async def get_last_schedule_update_time(session: AsyncSession) -> datetime:
    """Возвращает время последнего изменения любого события в расписании."""
    stmt = select(func.max(ScheduleEvent.updated_at))
    result = await session.execute(stmt)
    return result.scalar() or datetime.min


async def get_schedule_events_by_theater_ids_actual(
        session: AsyncSession,
        theater_event_ids: List[int],
        from_datetime: datetime | None = None,
):
    query = select(ScheduleEvent).where(
        ScheduleEvent.theater_event_id.in_(theater_event_ids),
        ScheduleEvent.datetime_event >= (from_datetime or datetime.now())
    ).order_by(ScheduleEvent.datetime_event)
    result = await session.execute(query)
    events = result.scalars().all()
    if events:
        await populate_schedule_events_seats(session, events)
    return events


async def get_schedule_events_by_ids_and_theater(
        session: AsyncSession,
        schedule_event_ids: List[int],
        theater_event_ids: List[int],
        actual_only: bool = False,
        from_datetime: datetime | None = None,
):
    query = select(ScheduleEvent).where(
        ScheduleEvent.id.in_(schedule_event_ids),
        ScheduleEvent.theater_event_id.in_(theater_event_ids),
    )
    if actual_only:
        query = query.where(
            ScheduleEvent.flag_turn_in_bot == True,
            ScheduleEvent.datetime_event >= (from_datetime or datetime.now())
        )
    query = query.order_by(ScheduleEvent.datetime_event)
    result = await session.execute(query)
    events = result.scalars().all()
    if events:
        await populate_schedule_events_seats(session, events)
    return events


async def get_actual_schedule_events_by_date(
        session: AsyncSession, date_event: date):
    query = select(ScheduleEvent).where(
        and_(func.cast(ScheduleEvent.datetime_event, DATE) == date_event))
    result = await session.execute(query)
    events = result.scalars().all()
    if events:
        await populate_schedule_events_seats(session, events)
    return events


async def get_schedule_theater_base_tickets(
        context,
        choice_event_id: int,
        actual_only: bool = False
):
    schedule_event = await get_schedule_event(context.session,
                                              int(choice_event_id),
                                              actual_only=actual_only)
    if not schedule_event:
        raise ValueError("Schedule event not found")
    theater_event = await get_theater_event(context.session,
                                            schedule_event.theater_event_id)
    if not theater_event:
        raise ValueError("Theater event not found")
    type_event = await get_type_event(context.session,
                                      schedule_event.type_event_id)
    if not type_event:
        raise ValueError("Type event not found")
    base_tickets = await get_base_tickets_by_event_or_all(schedule_event,
                                                          theater_event,
                                                          type_event,
                                                          context.session)
    return base_tickets, schedule_event, theater_event, type_event


async def get_theater_events_on_cme(session: AsyncSession):
    query = select(TheaterEvent).where(TheaterEvent.flag_active_bd)
    result = await session.execute(query)
    return result.scalars().all()


async def update_user(
        session: AsyncSession,
        user_id,
        **kwargs
):
    user = await session.get(User, user_id)
    for key, value in kwargs.items():
        setattr(user, key, value)
    await session.commit()
    return user


async def update_base_ticket(
        session: AsyncSession,
        base_ticket_id,
        **kwargs
):
    ticket = await session.get(BaseTicket, base_ticket_id)
    for key, value in kwargs.items():
        setattr(ticket, key, value)
    await session.commit()
    return ticket


async def update_ticket(
        session: AsyncSession,
        ticket_id,
        auto_commit: bool = True,
        **kwargs
):
    ticket = await session.get(Ticket, ticket_id)
    for key, value in kwargs.items():
        setattr(ticket, key, value)
    if auto_commit:
        await session.commit()
    return ticket


async def update_type_event(
        session: AsyncSession,
        type_event_id,
        **kwargs
):
    type_event = await session.get(TypeEvent, type_event_id)
    for key, value in kwargs.items():
        setattr(type_event, key, value)
    await session.commit()
    return type_event


async def update_theater_event(
        session: AsyncSession,
        theater_event_id,
        **kwargs
):
    theater_event = await session.get(TheaterEvent, theater_event_id)
    for key, value in kwargs.items():
        setattr(theater_event, key, value)
    await session.commit()
    return theater_event


async def update_schedule_event(
        session: AsyncSession,
        schedule_event_id: int,
        auto_commit: bool = True,
        author_id: int | None = None,
        author_name: str | None = None,
        source: str = 'schedule_hl',
        operation_key: str | None = None,
        record_change: bool = True,
        **kwargs
):
    stmt = (
        select(ScheduleEvent)
        .where(ScheduleEvent.id == schedule_event_id)
        .with_for_update()
        .options(selectinload(ScheduleEvent.base_tickets))
    )
    res = await session.execute(stmt)
    schedule_event = res.scalar_one_or_none()
    if not schedule_event:
        return None

    snapshot_before = normalize_schedule_snapshot(schedule_event) if record_change else None

    base_ticket_ids = kwargs.pop('base_ticket_ids', None)
    for key, value in kwargs.items():
        setattr(schedule_event, key, value)

    if base_ticket_ids is not None:
        if base_ticket_ids:
            res_bt = await session.execute(
                select(BaseTicket).where(BaseTicket.base_ticket_id.in_(base_ticket_ids))
            )
            schedule_event.base_tickets = list(res_bt.scalars().all())
        else:
            schedule_event.base_tickets = []

    await session.flush()

    if record_change and snapshot_before is not None:
        current_bt_ids = (
            base_ticket_ids
            if base_ticket_ids is not None
            else [bt.base_ticket_id for bt in schedule_event.base_tickets]
        )
        snapshot_after = normalize_schedule_snapshot(
            schedule_event,
            base_ticket_ids=current_bt_ids
        )
        changed_fields, _ = compute_schedule_diff(snapshot_before, snapshot_after)
        if changed_fields:
            change = ScheduleChange(
                schedule_event_id=schedule_event.id,
                author_id=author_id,
                author_name=author_name,
                source=source,
                operation_key=operation_key,
                operation_type='update',
                snapshot_before=snapshot_before,
                snapshot_after=snapshot_after,
                changed_fields=changed_fields,
                report_status='pending',
                sync_status='pending',
            )
            session.add(change)

    if auto_commit:
        await session.commit()
        await session.refresh(schedule_event)
    return schedule_event


async def update_custom_made_event(
        session: AsyncSession,
        custom_made_event_id,
        **kwargs
):
    cme = await session.get(CustomMadeEvent, custom_made_event_id)
    for key, value in kwargs.items():
        setattr(cme, key, value)
    await session.commit()
    return cme


# ===== Helpers for Person/Adult/Child updates and deletion =====
async def update_person(
        session: AsyncSession,
        person_id: int,
        **kwargs
):
    person = await session.get(Person, person_id)
    for key, value in kwargs.items():
        setattr(person, key, value)
    await session.commit()
    return person


async def update_adult_by_person_id(
        session: AsyncSession,
        person_id: int,
        **kwargs
):
    # Find Adult by person_id; create if missing
    result = await session.execute(
        select(Adult).where(Adult.person_id == person_id))
    adult = result.scalar_one_or_none()
    if adult is None:
        adult = Adult(person_id=person_id)
        session.add(adult)
        await session.flush()
    for key, value in kwargs.items():
        setattr(adult, key, value)
    await session.commit()
    return adult


async def update_child_by_person_id(
        session: AsyncSession,
        person_id: int,
        **kwargs
):
    result = await session.execute(
        select(Child).where(Child.person_id == person_id))
    child = result.scalar_one_or_none()
    if child is None:
        child = Child(person_id=person_id)
        session.add(child)
        await session.flush()
    for key, value in kwargs.items():
        setattr(child, key, value)
    await session.commit()
    return child


async def delete_person(
        session: AsyncSession,
        person_id: int,
):
    person = await session.get(Person, person_id)
    await session.delete(person)
    await session.commit()
    return person


async def del_ticket(
        session: AsyncSession,
        ticket_id,
):
    result = await session.get(Ticket, ticket_id)
    await session.delete(result)
    await session.commit()
    return result


async def del_theater_event(session: AsyncSession, theater_event_id: int):
    result = await session.get(TheaterEvent, theater_event_id)
    await session.delete(result)
    await session.commit()
    return result


async def del_schedule_event(session: AsyncSession, schedule_event_id: int):
    result = await session.get(ScheduleEvent, schedule_event_id)
    await session.delete(result)
    await session.commit()
    return result


async def del_promotion(session: AsyncSession, promotion_id: int):
    result = await session.get(Promotion, promotion_id)
    await session.delete(result)
    await session.commit()
    return result


async def update_bot_setting(session: AsyncSession, key, value):
    stmt = select(BotSettings).where(BotSettings.key == key)
    result = await session.execute(stmt)
    setting = result.scalar_one_or_none()
    if setting:
        setting.value = value
    else:
        setting = BotSettings(key=key, value=value)
        session.add(setting)
    await session.commit()


async def get_bot_settings(session: AsyncSession):
    stmt = select(BotSettings)
    result = await session.execute(stmt)
    return result.scalars().all()

async def get_or_create_user_status(
        session: AsyncSession,
        user_id: int
) -> Type[UserStatus] | UserStatus:
    status = await session.get(UserStatus, user_id)
    if status is None:
        status = UserStatus(user_id=user_id, role=UserRole.USER)
        session.add(status)
        await session.flush()
    return status


async def update_user_status(
        session: AsyncSession,
        user_id: int,
        **kwargs
) -> Type[UserStatus] | UserStatus:
    status = await get_or_create_user_status(session, user_id)
    for key, value in kwargs.items():
        if hasattr(status, key):
            setattr(status, key, value)
    await session.commit()
    return status


async def get_feedback_topic_by_user_id(session: AsyncSession, user_id: int):
    query = select(FeedbackTopic).where(FeedbackTopic.user_id == user_id)
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def get_feedback_topic_by_topic_id(session: AsyncSession, topic_id: int):
    query = select(FeedbackTopic).where(FeedbackTopic.topic_id == topic_id)
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def create_feedback_topic(session: AsyncSession, user_id: int, topic_id: int):
    feedback_topic = FeedbackTopic(user_id=user_id, topic_id=topic_id)
    session.add(feedback_topic)
    await session.commit()
    return feedback_topic


async def update_feedback_topic(session: AsyncSession, user_id: int, topic_id: int):
    feedback_topic = await get_feedback_topic_by_user_id(session, user_id)
    if feedback_topic:
        feedback_topic.topic_id = topic_id
        await session.commit()
    return feedback_topic


async def del_feedback_topic_by_topic_id(session: AsyncSession, topic_id: int):
    query = delete(FeedbackTopic).where(FeedbackTopic.topic_id == topic_id)
    await session.execute(query)
    await session.commit()


async def create_feedback_message(session: AsyncSession, user_id: int, user_message_id: int, admin_message_id: int):
    feedback_message = FeedbackMessage(
        user_id=user_id,
        user_message_id=user_message_id,
        admin_message_id=admin_message_id
    )
    session.add(feedback_message)
    await session.commit()
    return feedback_message


async def get_feedback_message_by_admin_id(session: AsyncSession, admin_message_id: int):
    query = select(FeedbackMessage).where(FeedbackMessage.admin_message_id == admin_message_id)
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def get_feedback_message_by_user_message_id(session: AsyncSession, user_message_id: int):
    query = select(FeedbackMessage).where(FeedbackMessage.user_message_id == user_message_id)
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def get_expired_tickets(session: AsyncSession, minutes: int = 10):
    threshold = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    result = await session.execute(
        select(Ticket).where(
            Ticket.status == TicketStatus.CREATED,
            Ticket.created_at < threshold
        )
    )
    return result.scalars().all()


async def get_afisha(session: AsyncSession, month: int) -> Afisha | None:
    query = select(Afisha).where(Afisha.month == month)
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def get_afishas(session: AsyncSession) -> Sequence[Afisha]:
    query = select(Afisha)
    result = await session.execute(query)
    return result.scalars().all()


async def create_or_update_afisha(
    session: AsyncSession, month: int, file_id: str, file_path: str, zones: dict = None
) -> Afisha:
    afisha = await get_afisha(session, month)
    if afisha:
        afisha.file_id = file_id
        afisha.file_path = file_path
        if zones is not None:
            afisha.zones = zones
    else:
        afisha = Afisha(
            month=month, file_id=file_id, file_path=file_path, zones=zones
        )
        session.add(afisha)
    await session.commit()
    return afisha


async def delete_afisha(session: AsyncSession, month: int):
    query = delete(Afisha).where(Afisha.month == month)
    await session.execute(query)
    await session.commit()


async def get_event_materials(session: AsyncSession, theater_event_id: int) -> Sequence[TheaterEventMaterial]:
    query = select(TheaterEventMaterial).where(
        TheaterEventMaterial.theater_event_id == theater_event_id
    ).order_by(TheaterEventMaterial.sort_order, TheaterEventMaterial.id)
    result = await session.execute(query)
    return result.scalars().all()


async def create_event_material(
    session: AsyncSession,
    theater_event_id: int,
    image_url: str,
    title: str | None = None,
    description: str | None = None,
    sort_order: int | None = None,
) -> TheaterEventMaterial:
    if sort_order is None:
        materials = await get_event_materials(session, theater_event_id)
        sort_order = max((material.sort_order for material in materials), default=-1) + 1
    material = TheaterEventMaterial(
        theater_event_id=theater_event_id,
        title=title,
        description=description,
        image_url=image_url,
        sort_order=sort_order,
    )
    session.add(material)
    await session.commit()
    await session.refresh(material)
    return material


async def delete_event_material(session: AsyncSession, material_id: int) -> TheaterEventMaterial | None:
    material = await session.get(TheaterEventMaterial, material_id)
    if material is None:
        return None
    await session.delete(material)
    await session.commit()
    return material


async def get_schedule_events_with_seats(
    session: AsyncSession,
    schedule_event_ids: Collection[int]
) -> dict[int, dict]:
    """
    Пакетный динамический расчет свободных и занятых мест для списка сеансов.
    Источник истины — таблица tickets (активные билеты PAID/APPROVED, либо CREATED <= 10 мин).
    """
    if not schedule_event_ids:
        return {}

    ids = list(schedule_event_ids)
    cutoff_time = datetime.now(timezone.utc) - timedelta(minutes=10)

    # Активные билеты, удерживающие места
    active_ticket_filter = or_(
        Ticket.status.in_([TicketStatus.PAID, TicketStatus.APPROVED, TicketStatus.RESERVED]),
        and_(
            Ticket.status == TicketStatus.CREATED,
            Ticket.created_at >= cutoff_time
        )
    )

    subq = (
        select(
            Ticket.schedule_event_id.label('schedule_event_id'),
            func.coalesce(func.sum(BaseTicket.quality_of_children), 0).label('occupied_child'),
            func.coalesce(
                func.sum(BaseTicket.quality_of_adult + BaseTicket.quality_of_add_adult), 0
            ).label('occupied_adult'),
            func.coalesce(
                func.sum(case((Ticket.status == TicketStatus.CREATED, BaseTicket.quality_of_children), else_=0)), 0
            ).label('nonconfirm_child'),
            func.coalesce(
                func.sum(case((Ticket.status == TicketStatus.CREATED, BaseTicket.quality_of_adult + BaseTicket.quality_of_add_adult), else_=0)), 0
            ).label('nonconfirm_adult'),
        )
        .join(BaseTicket, Ticket.base_ticket_id == BaseTicket.base_ticket_id)
        .where(
            Ticket.schedule_event_id.in_(ids),
            active_ticket_filter
        )
        .group_by(Ticket.schedule_event_id)
        .subquery()
    )

    query = (
        select(
            ScheduleEvent.id,
            ScheduleEvent.qty_child,
            ScheduleEvent.qty_adult,
            func.coalesce(subq.c.occupied_child, 0).label('occupied_child'),
            func.coalesce(subq.c.occupied_adult, 0).label('occupied_adult'),
            func.coalesce(subq.c.nonconfirm_child, 0).label('nonconfirm_child'),
            func.coalesce(subq.c.nonconfirm_adult, 0).label('nonconfirm_adult'),
        )
        .outerjoin(subq, ScheduleEvent.id == subq.c.schedule_event_id)
        .where(ScheduleEvent.id.in_(ids))
    )

    result = await session.execute(query)
    seats_map = {}
    for row in result:
        total_child = int(row.qty_child or 0)
        total_adult = int(row.qty_adult or 0)
        occupied_child = int(row.occupied_child or 0)
        occupied_adult = int(row.occupied_adult or 0)
        nonconfirm_child = int(row.nonconfirm_child or 0)
        nonconfirm_adult = int(row.nonconfirm_adult or 0)
        free_child = max(0, total_child - occupied_child)
        free_adult = max(0, total_adult - occupied_adult)

        seats_map[row.id] = {
            'schedule_event_id': row.id,
            'total_child': total_child,
            'total_adult': total_adult,
            'occupied_child': occupied_child,
            'occupied_adult': occupied_adult,
            'free_child': free_child,
            'free_adult': free_adult,
            'nonconfirm_child': nonconfirm_child,
            'nonconfirm_adult': nonconfirm_adult,
        }
    return seats_map


async def get_schedule_event_available_seats(
    session: AsyncSession,
    schedule_event_id: int
) -> dict:
    """
    Динамический расчет свободных мест для одного сеанса.
    """
    seats_map = await get_schedule_events_with_seats(session, [schedule_event_id])
    if schedule_event_id in seats_map:
        return seats_map[schedule_event_id]

    se = await session.get(ScheduleEvent, schedule_event_id)
    if not se:
        return {
            'schedule_event_id': schedule_event_id,
            'total_child': 0,
            'total_adult': 0,
            'occupied_child': 0,
            'occupied_adult': 0,
            'free_child': 0,
            'free_adult': 0,
            'nonconfirm_child': 0,
            'nonconfirm_adult': 0,
        }

    return {
        'schedule_event_id': schedule_event_id,
        'total_child': int(se.qty_child or 0),
        'total_adult': int(se.qty_adult or 0),
        'occupied_child': 0,
        'occupied_adult': 0,
        'free_child': int(se.qty_child or 0),
        'free_adult': int(se.qty_adult or 0),
        'nonconfirm_child': 0,
        'nonconfirm_adult': 0,
    }


async def populate_schedule_events_seats(
    session: AsyncSession,
    schedule_events: Sequence[ScheduleEvent]
) -> Sequence[ScheduleEvent]:
    """
    Заполняет расчетные поля свободных/неподтвержденных мест для коллекции событий.
    """
    if not schedule_events:
        return schedule_events

    event_ids = [e.id for e in schedule_events if e and e.id is not None]
    if not event_ids:
        return schedule_events

    seats_map = await get_schedule_events_with_seats(session, event_ids)
    for event in schedule_events:
        if event and event.id in seats_map:
            s = seats_map[event.id]
            event.qty_child_free_seat = s['free_child']
            event.qty_adult_free_seat = s['free_adult']
            event.qty_child_nonconfirm_seat = s['nonconfirm_child']
            event.qty_adult_nonconfirm_seat = s['nonconfirm_adult']
    return schedule_events


# ===== Helpers for Schedule Changes and Sync Runs =====
async def get_schedule_change(
        session: AsyncSession,
        change_id: int
) -> ScheduleChange | None:
    return await session.get(ScheduleChange, change_id)


async def get_pending_schedule_changes_for_report(
        session: AsyncSession,
        limit: int = 50
) -> Sequence[ScheduleChange]:
    stmt = (
        select(ScheduleChange)
        .where(ScheduleChange.report_status.in_(['pending', 'failed']))
        .order_by(ScheduleChange.id.asc())
        .limit(limit)
    )
    res = await session.execute(stmt)
    return res.scalars().all()


async def update_schedule_change_report_status(
        session: AsyncSession,
        change_id: int,
        report_status: str,
        telegram_message_id: int | None = None,
        telegram_chat_id: int | None = None,
        telegram_thread_id: int | None = None,
        report_error: str | None = None,
        auto_commit: bool = True
) -> ScheduleChange | None:
    change = await session.get(ScheduleChange, change_id)
    if not change:
        return None
    change.report_status = report_status
    if telegram_message_id is not None:
        change.telegram_message_id = telegram_message_id
    if telegram_chat_id is not None:
        change.telegram_chat_id = telegram_chat_id
    if telegram_thread_id is not None:
        change.telegram_thread_id = telegram_thread_id
    if report_error is not None:
        change.report_error = report_error
    if auto_commit:
        await session.commit()
    return change


async def get_pending_schedule_changes_for_sync(
        session: AsyncSession,
        event_id: int | None = None
) -> Sequence[ScheduleChange]:
    conditions = [ScheduleChange.sync_status.in_(['pending', 'conflict', 'failed'])]
    if event_id is not None:
        conditions.append(ScheduleChange.schedule_event_id == event_id)

    stmt = (
        select(ScheduleChange)
        .where(and_(*conditions))
        .order_by(ScheduleChange.id.asc())
    )
    res = await session.execute(stmt)
    return res.scalars().all()


async def get_active_schedule_sync_run(
        session: AsyncSession,
        spreadsheet_id: str
) -> ScheduleSyncRun | None:
    stmt = (
        select(ScheduleSyncRun)
        .where(
            ScheduleSyncRun.spreadsheet_id == spreadsheet_id,
            ScheduleSyncRun.status.in_(['created', 'running'])
        )
        .order_by(ScheduleSyncRun.created_at.desc())
    )
    res = await session.execute(stmt)
    return res.scalars().first()


async def create_schedule_sync_run(
        session: AsyncSession,
        run_id: str,
        initiator_id: int | None,
        initiator_name: str | None,
        spreadsheet_id: str,
        change_ids: list[int],
        payload: dict,
        auto_commit: bool = True
) -> ScheduleSyncRun:
    sync_run = ScheduleSyncRun(
        id=run_id,
        initiator_id=initiator_id,
        initiator_name=initiator_name,
        spreadsheet_id=spreadsheet_id,
        status='created',
        change_ids=change_ids,
        payload=payload,
        report_status='pending',
    )
    session.add(sync_run)
    if auto_commit:
        await session.commit()
    return sync_run


async def get_schedule_sync_run(
        session: AsyncSession,
        run_id: str
) -> ScheduleSyncRun | None:
    return await session.get(ScheduleSyncRun, run_id)


async def update_schedule_sync_run(
        session: AsyncSession,
        run_id: str,
        status: str | None = None,
        results: dict | None = None,
        report_status: str | None = None,
        telegram_message_id: int | None = None,
        telegram_chat_id: int | None = None,
        telegram_thread_id: int | None = None,
        report_error: str | None = None,
        auto_commit: bool = True
) -> ScheduleSyncRun | None:
    sync_run = await session.get(ScheduleSyncRun, run_id)
    if not sync_run:
        return None
    if status is not None:
        sync_run.status = status
    if results is not None:
        sync_run.results = results
    if report_status is not None:
        sync_run.report_status = report_status
    if telegram_message_id is not None:
        sync_run.telegram_message_id = telegram_message_id
    if telegram_chat_id is not None:
        sync_run.telegram_chat_id = telegram_chat_id
    if telegram_thread_id is not None:
        sync_run.telegram_thread_id = telegram_thread_id
    if report_error is not None:
        sync_run.report_error = report_error
    if auto_commit:
        await session.commit()
    return sync_run


async def update_schedule_changes_sync_status(
        session: AsyncSession,
        change_ids: list[int],
        sync_status: str,
        sync_run_id: str | None = None,
        auto_commit: bool = True
):
    if not change_ids:
        return
    stmt = select(ScheduleChange).where(ScheduleChange.id.in_(change_ids))
    res = await session.execute(stmt)
    changes = res.scalars().all()
    for ch in changes:
        ch.sync_status = sync_status
        if sync_run_id is not None:
            ch.sync_run_id = sync_run_id
    if auto_commit:
        await session.commit()


async def get_unsynced_schedule_event_ids(session: AsyncSession) -> set[int]:
    """
    Возвращает множество ID сеансов, у которых есть незавершенные, выполняющиеся,
    конфликтные или ошибочные правки в журнале изменений.
    """
    stmt = (
        select(ScheduleChange.schedule_event_id)
        .where(ScheduleChange.sync_status.in_(['pending', 'in_progress', 'conflict', 'failed']))
        .distinct()
    )
    res = await session.execute(stmt)
    return set(res.scalars().all())


# ─── AutoSending CRUD ─────────────────────────────────────────────────────────

async def get_auto_sending_by_name_event(
        session: AsyncSession,
        name: str,
        trigger: AutoSendingTrigger,
        theater_event_id: int | None = None
) -> AutoSending | None:
    """
    Возвращает рассылку по имени и триггеру.
    Сначала ищем запись для конкретного спектакля, затем общую (theater_event_id IS NULL).
    """
    stmt = (
        select(AutoSending)
        .where(
            AutoSending.name == name,
            AutoSending.trigger == trigger,
            AutoSending.theater_event_id == theater_event_id
        )
        .order_by(AutoSending.theater_event_id.desc())
    )
    res = await session.execute(stmt)
    return res.scalars().first()


async def get_all_auto_sendings(
        session: AsyncSession,
) -> Sequence[AutoSending]:
    """Return all auto-sendings, regardless of active status."""
    stmt = select(AutoSending).order_by(AutoSending.id)
    res = await session.execute(stmt)
    return res.scalars().all()


async def get_all_active_auto_sendings(
        session: AsyncSession,
        trigger: AutoSendingTrigger | None = None
) -> Sequence[AutoSending]:
    stmt = select(AutoSending).where(AutoSending.is_active == True)
    if trigger is not None:
        stmt = stmt.where(AutoSending.trigger == trigger)
    stmt = stmt.order_by(AutoSending.id)
    res = await session.execute(stmt)
    return res.scalars().all()


async def get_auto_sending_by_id(
        session: AsyncSession,
        sending_id: int,
) -> AutoSending | None:
    """Get a single AutoSending by ID."""
    return await session.get(AutoSending, sending_id)


async def create_auto_sending(
        session: AsyncSession,
        name: str,
        trigger: AutoSendingTrigger,
        text: str,
        offset_minutes: int = 0,
        window_start: Any | None = None,
        window_end: Any | None = None,
        precise: bool = False,
        conditions: dict | None = None,
        theater_event_id: int | None = None,
        send_via_bot: bool = True,
        send_via_website: bool = False,
        is_active: bool = True,
        auto_commit: bool = True
) -> AutoSending:
    sending = AutoSending(
        name=name,
        trigger=trigger,
        text=text,
        offset_minutes=offset_minutes,
        window_start=window_start,
        window_end=window_end,
        precise=precise,
        conditions=conditions,
        theater_event_id=theater_event_id,
        send_via_bot=send_via_bot,
        send_via_website=send_via_website,
        is_active=is_active,
    )
    session.add(sending)
    if auto_commit:
        await session.commit()
        await session.refresh(sending)
    return sending


async def update_auto_sending(
        session: AsyncSession,
        sending_id: int,
        auto_commit: bool = True,
        **kwargs
) -> AutoSending | None:
    sending = await session.get(AutoSending, sending_id)
    if not sending:
        return None
    for key, value in kwargs.items():
        setattr(sending, key, value)
    if auto_commit:
        await session.commit()
        await session.refresh(sending)
    return sending


async def delete_auto_sending(
        session: AsyncSession,
        sending_id: int,
        auto_commit: bool = True
) -> bool:
    sending = await session.get(AutoSending, sending_id)
    if not sending:
        return False
    await session.delete(sending)
    if auto_commit:
        await session.commit()
    return True


# ─── AutoSendingDelivery CRUD ─────────────────────────────────────────────────

async def get_delivery(
        session: AsyncSession,
        auto_sending_id: int,
        user_id: int,
        dedup_key: str
) -> AutoSendingDelivery | None:
    stmt = (
        select(AutoSendingDelivery)
        .where(
            AutoSendingDelivery.auto_sending_id == auto_sending_id,
            AutoSendingDelivery.user_id == user_id,
            AutoSendingDelivery.dedup_key == dedup_key
        )
    )
    res = await session.execute(stmt)
    return res.scalars().first()


async def create_delivery(
        session: AsyncSession,
        auto_sending_id: int,
        user_id: int,
        dedup_key: str,
        sent_at: datetime,
        schedule_event_id: int | None = None,
        auto_commit: bool = True
) -> AutoSendingDelivery:
    delivery = AutoSendingDelivery(
        auto_sending_id=auto_sending_id,
        user_id=user_id,
        dedup_key=dedup_key,
        sent_at=sent_at,
        schedule_event_id=schedule_event_id,
    )
    session.add(delivery)
    if auto_commit:
        await session.commit()
        await session.refresh(delivery)
    return delivery


async def update_delivery(
        session: AsyncSession,
        auto_sending_id: int,
        user_id: int,
        dedup_key: str,
        sent_at: datetime,
        auto_commit: bool = True
) -> AutoSendingDelivery | None:
    """Update sent_at of an existing delivery record (for force resend)."""
    stmt = (
        select(AutoSendingDelivery)
        .where(
            AutoSendingDelivery.auto_sending_id == auto_sending_id,
            AutoSendingDelivery.user_id == user_id,
            AutoSendingDelivery.dedup_key == dedup_key
        )
    )
    res = await session.execute(stmt)
    delivery = res.scalars().first()
    if not delivery:
        return None
    delivery.sent_at = sent_at
    if auto_commit:
        await session.commit()
        await session.refresh(delivery)
    return delivery


async def get_deliveries_by_keys(
        session: AsyncSession,
        auto_sending_id: int,
        user_id: int,
        dedup_keys: list[str],
) -> set[str]:
    """Batch-check delivery dedup keys.

    Returns the set of dedup_keys that already have a delivery record.
    """
    stmt = (
        select(AutoSendingDelivery.dedup_key)
        .where(
            AutoSendingDelivery.auto_sending_id == auto_sending_id,
            AutoSendingDelivery.user_id == user_id,
            AutoSendingDelivery.dedup_key.in_(dedup_keys),
        )
    )
    res = await session.execute(stmt)
    return {row[0] for row in res.all()}


# ─── Public ticket search (web "My Tickets" page) ──────────────────────

ACTIVE_TICKET_STATUSES = (TicketStatus.PAID, TicketStatus.APPROVED, TicketStatus.RESERVED)


async def get_tickets_by_contacts(
    session: AsyncSession,
    email: str,
    phone: int,
    limit: int = 50,
) -> List[Ticket]:
    """Search tickets by exact email + phone match for future sessions only.

    Returns only active tickets (PAID, APPROVED, RESERVED) with future
    session datetime, sorted by session datetime ascending, limited to *limit*.
    """
    now = datetime.now(timezone.utc)
    stmt = (
        select(Ticket)
        .join(ScheduleEvent, Ticket.schedule_event_id == ScheduleEvent.id)
        .where(
            Ticket.email == email,
            Ticket.phone == phone,
            ScheduleEvent.datetime_event > now,
            Ticket.status.in_(ACTIVE_TICKET_STATUSES),
        )
        .options(
            selectinload(Ticket.schedule_event).selectinload(ScheduleEvent.theater_event),
            selectinload(Ticket.schedule_event).selectinload(ScheduleEvent.place),
            selectinload(Ticket.base_ticket),
        )
        .order_by(ScheduleEvent.datetime_event.asc(), Ticket.id.asc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return result.scalars().all()
