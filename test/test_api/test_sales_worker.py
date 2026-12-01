import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from telegram.error import RetryAfter

from api import sales_worker


def test_retry_after_accepts_timedelta():
    asyncio.run(_test_retry_after_accepts_timedelta())


async def _test_retry_after_accepts_timedelta():
    session = AsyncMock()
    campaign = MagicMock()
    campaign.theater_event_id = None
    campaign.created_by_admin_id = None
    session.get.return_value = campaign

    recipient = MagicMock()
    recipient.id = 7
    recipient.user_id = None
    recipient.chat_id = 123

    send_to_chat = AsyncMock(
        side_effect=[RetryAfter(timedelta(seconds=2)), None],
    )
    get_recipients = AsyncMock(side_effect=[[recipient], []])
    mark_status = AsyncMock()
    sleep = AsyncMock()
    broker = MagicMock()
    broker.publish = AsyncMock()

    with (
        patch.object(sales_worker, '_sessionmaker', return_value=session),
        patch.object(sales_worker, 'Bot', return_value=MagicMock()),
        patch.object(sales_worker, '_send_to_chat', new=send_to_chat),
        patch.object(sales_worker, 'iter_recipients_for_send', new=get_recipients),
        patch.object(sales_worker, 'mark_recipient_status', new=mark_status),
        patch.object(sales_worker, 'broker', new=broker),
        patch('api.sales_worker.asyncio.sleep', new=sleep),
    ):
        await sales_worker.handle_sales_task(
            {'campaign_id': 1}, MagicMock(),
        )

    assert send_to_chat.await_count == 2
    sleep.assert_any_await(2.0)
    mark_status.assert_awaited_once_with(session, recipient.id, 'sent')