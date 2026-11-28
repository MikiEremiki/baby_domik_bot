import asyncio
import logging
from datetime import timedelta
from typing import Any, Dict, List

import pytz
import sqlalchemy as sa
from faststream import FastStream, Depends, Logger
from faststream.nats import JStream, NatsBroker, PullSub, NatsMessage
from nats.js.api import DeliverPolicy, ConsumerConfig
from sqlalchemy.ext.asyncio import AsyncSession
from telegram import Bot, MessageEntity
from telegram.error import Forbidden, RetryAfter, BadRequest, TimedOut, \
    NetworkError

from db import create_sessionmaker_and_engine, db_postgres
from db.models import SalesCampaign, SalesCampaignSchedule, ScheduleEvent
from db.sales_crud import (
    iter_recipients_for_send, mark_recipient_status, get_free_places,
)
from settings.config_loader import parse_settings
from settings.settings import DICT_CONVERT_WEEKDAY_NUMBER_TO_STR, nats_url
from utilities.utl_event import get_full_name_event
from utilities.utl_sales_message import build_extra, send_campaign_message

sales_worker_logger = logging.getLogger('bot.sales_worker')

_settings = parse_settings()
_sessionmaker = create_sessionmaker_and_engine(str(_settings.postgres.db_url))

broker = NatsBroker(nats_url)
stream = JStream(name='baby_domik', max_msgs=100, max_age=60 * 60 * 24 * 7,
                 declare=False)
MSG_PROCESSING_TIME = 300  # allow long processing
BATCH_SIZE = 30
RATE_DELAY = 0.1  # seconds, ~10 msg/sec
TZ = pytz.timezone('Europe/Moscow')


async def _availability_block(session: AsyncSession, campaign_id: int) -> str:
    rows = (await session.execute(
        sa.select(SalesCampaignSchedule.schedule_event_id)
        .where(SalesCampaignSchedule.campaign_id == campaign_id)
    )).all()
    schedule_ids = [r[0] for r in rows]
    if not schedule_ids:
        return ''

    free = await get_free_places(session, schedule_ids)
    if not free:
        return 'Кол-во свободных мест: нет данных.'

    info = (await session.execute(
        sa.select(ScheduleEvent.id, ScheduleEvent.datetime_event)
        .where(ScheduleEvent.id.in_(list(map(int, schedule_ids))))
        .order_by(ScheduleEvent.datetime_event)
    )).all()

    # Only show sessions with at least 1 free children's seat.
    # The campaign is for children, so adult-only seats are irrelevant.
    valid_info = []
    for sid, dt in info:
        fc, fa = free.get(int(sid), (0, 0))
        if fc >= 1:
            valid_info.append((sid, dt))

    if not valid_info:
        return ''

    lines = ['Кол-во свободных мест:', '⬇️Дата Время — Детских | Взрослых⬇️']
    for sid, dt in valid_info:
        dt_local = dt.astimezone(TZ)
        weekday = int(dt_local.strftime('%w'))
        date_txt = dt_local.strftime('%d.%m ')
        time_txt = dt_local.strftime('%H:%M')
        fc, fa = free.get(int(sid), (0, 0))
        lines.append(
            f"{date_txt}({DICT_CONVERT_WEEKDAY_NUMBER_TO_STR[weekday]}) {time_txt} — {fc} дет | {fa} взр")
    # Use <br> for HTML storage so sulguk.transform_html() converts them
    # back to \n in the final Telegram text. Bare \n are ignored in HTML.
    return '<br>'.join(lines)


def _deserialize_entities(raw) -> List[MessageEntity]:
    try:
        return [MessageEntity(**e) for e in (raw or [])]
    except Exception:
        return []


async def _send_to_chat(
        bot: Bot,
        campaign: SalesCampaign,
        chat_id: int,
        full_name: str,
        availability_block: str,
        reserve_text: str
) -> None:
    extra = ''
    if campaign.theater_event_id:
        extra = build_extra(full_name, availability_block, reserve_text)

    # Build media list from extra_payload (new format)
    extra_payload = campaign.extra_payload or {}
    media = extra_payload.get('media', [])
    text_mode = extra_payload.get('text_mode', 'caption')

    # Fallback: if no extra_payload, use old fields
    if not media:
        kind = campaign.message_kind
        if kind == 'photo' and campaign.photo_file_id:
            media = [{'type': 'photo', 'file_id': campaign.photo_file_id}]
        elif kind == 'video' and campaign.video_file_id:
            media = [{'type': 'video', 'file_id': campaign.video_file_id}]
        elif kind == 'animation' and campaign.animation_file_id:
            media = [{'type': 'animation', 'file_id': campaign.animation_file_id}]

    text = campaign.message_text or campaign.caption_text or ''

    await send_campaign_message(
        bot,
        chat_id,
        media=media,
        text=text,
        extra=extra,
        text_mode=text_mode,
    )


async def progress_sender(message: NatsMessage):
    async def in_progress_task():
        while True:
            await asyncio.sleep(5.0)
            await message.in_progress()

    task = asyncio.create_task(in_progress_task())
    yield
    task.cancel()


@broker.subscriber(
    subject='sales',
    durable='sales',
    config=ConsumerConfig(ack_wait=MSG_PROCESSING_TIME),
    deliver_policy=DeliverPolicy.NEW,
    pull_sub=PullSub(),
    stream=stream,
    dependencies=[Depends(progress_sender)]
)
async def handle_sales_task(data: Dict[str, Any], logger: Logger):
    session: AsyncSession = _sessionmaker()
    try:
        campaign_id = int(data['campaign_id'])
        logger.info(f'sales:received campaign_id={campaign_id}')

        campaign: SalesCampaign | None = await session.get(SalesCampaign,
                                                           campaign_id)
        if not campaign:
            logger.warning(f'Campaign not found: id={campaign_id}')
            return

        bot = Bot(token=_settings.bot.token.get_secret_value())

        # Use <br> for HTML storage so sulguk.transform_html() converts them
        # back to \n in the final Telegram text. Bare \n are ignored in HTML.
        reserve_text = (f"👉 /reserve команда для покупки билетов<br>"
                        f"Выбирайте подходящий спектакль и следуйте инструкциям")

        total_sent = 0
        total_failed = 0
        total_blocked = 0

        while True:
            recipients = await iter_recipients_for_send(
                session, campaign_id, batch_size=BATCH_SIZE)
            if not recipients:
                break

            full_name = ""
            availability_block = ""
            if campaign.theater_event_id:
                # Recalculate availability before batch
                availability_block = await _availability_block(session,
                                                               campaign_id)
                # Only show the show name if there's at least one session with
                # available children's seats. Otherwise the name is misleading.
                if availability_block:
                    theater_event = await db_postgres.get_theater_event(
                        session, campaign.theater_event_id)
                    if theater_event:
                        full_name = get_full_name_event(theater_event)

            for r in recipients:
                try:
                    # Check user status before sending
                    if r.user_id:
                        status = await db_postgres.get_or_create_user_status(session, int(r.user_id))
                        if status.is_blacklisted or status.is_blocked_by_admin or status.is_blocked_by_user:
                            reason = "blacklisted" if status.is_blacklisted else "blocked_by_admin" if status.is_blocked_by_admin else "blocked_by_user"
                            await mark_recipient_status(session, r.id, 'blocked', last_error=f"User is {reason}")
                            total_blocked += 1
                            continue

                    await _send_to_chat(
                        bot,
                        campaign,
                        int(r.chat_id),
                        full_name,
                        availability_block,
                        reserve_text
                    )
                    await mark_recipient_status(session, r.id, 'sent')
                    total_sent += 1
                except Forbidden as e:
                    await mark_recipient_status(session, r.id, 'blocked',
                                                last_error=str(e))
                    total_blocked += 1
                except RetryAfter as e:
                    retry_after = getattr(e, 'retry_after', 1)
                    if isinstance(retry_after, timedelta):
                        retry_after = retry_after.total_seconds()
                    await asyncio.sleep(float(retry_after))
                    # simple retry once
                    try:
                        await _send_to_chat(
                            bot,
                            campaign,
                            int(r.chat_id),
                            full_name,
                            availability_block,
                            reserve_text
                        )
                        await mark_recipient_status(session, r.id, 'sent')
                        total_sent += 1
                    except Exception as e2:
                        await mark_recipient_status(session, r.id, 'failed',
                                                    last_error=str(e2))
                        total_failed += 1
                except (BadRequest, TimedOut, NetworkError, Exception) as e:
                    await mark_recipient_status(session, r.id, 'failed',
                                                last_error=str(e))
                    total_failed += 1
                await session.flush()
                await asyncio.sleep(RATE_DELAY)

            await session.commit()

        # Mark campaign as done
        campaign.status = 'done'
        await session.commit()
        logger.info(
            f'sales:done campaign_id={campaign_id} sent={total_sent} failed={total_failed} blocked={total_blocked}')

        # Publish a summary for the bot (sales_report)
        try:
            # Try to determine the admin chat_id who created the campaign
            created_chat_id = None
            try:
                if campaign.created_by_admin_id:
                    row = (await session.execute(
                        sa.text(
                            'SELECT chat_id FROM users WHERE user_id = :uid'),
                        {'uid': int(campaign.created_by_admin_id)}
                    )).first()
                    if row and row[0]:
                        created_chat_id = int(row[0])
            except Exception as e_lookup:
                sales_worker_logger.warning(
                    'Failed to lookup creator chat_id: %s', e_lookup)

            summary = {
                'action': 'sales_done',
                'campaign_id': campaign_id,
                'status': 'done',
                'totals': {
                    'sent': total_sent,
                    'failed': total_failed,
                    'blocked': total_blocked,
                },
            }
            if created_chat_id:
                summary['chat_id'] = created_chat_id

            await broker.publish(summary, subject='sales_report',
                                 stream='baby_domik')
            logger.info('sales_report published: %s', summary)
        except Exception as e:
            logger.exception('Failed to publish sales_report: %s', e)
    except Exception as e:
        logger.exception(f'Failed to handle sales task: {e} | payload={data}')
        # mark campaign failed
        try:
            if 'campaign_id' in data:
                campaign = await session.get(SalesCampaign,
                                             int(data['campaign_id']))
                if campaign:
                    campaign.status = 'failed'
                    await session.commit()
                    try:
                        # Try include creator chat_id for targeted notification
                        created_chat_id = None
                        try:
                            if campaign and campaign.created_by_admin_id:
                                row = (await session.execute(
                                    sa.text(
                                        'SELECT chat_id FROM users WHERE user_id = :uid'),
                                    {'uid': int(campaign.created_by_admin_id)}
                                )).first()
                                if row and row[0]:
                                    created_chat_id = int(row[0])
                        except Exception as e_lookup:
                            sales_worker_logger.warning(
                                'Failed to lookup creator chat_id on failed report: %s',
                                e_lookup)

                        summary = {
                            'action': 'sales_failed',
                            'campaign_id': int(data['campaign_id']),
                            'status': 'failed',
                        }
                        if created_chat_id:
                            summary['chat_id'] = created_chat_id

                        await broker.publish(summary, subject='sales_report',
                                             stream='baby_domik')
                        sales_worker_logger.info(
                            'sales_report (failed) published: %s', summary)
                    except Exception as e2:
                        sales_worker_logger.exception(
                            'Failed to publish failed sales_report: %s', e2)
        except Exception:
            pass
    finally:
        await session.close()


fast_stream = FastStream(broker)

if __name__ == "__main__":
    asyncio.run(fast_stream.run())
