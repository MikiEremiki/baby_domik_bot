import asyncio
from unittest.mock import AsyncMock, MagicMock

from handlers import main_hl


def test_feedback_handler_skips_active_ticket_admin_workflow(monkeypatch):
    async def run():
        feedback_topic = AsyncMock(
            side_effect=AssertionError('admin input reached feedback'))
        monkeypatch.setattr(
            main_hl.db_postgres,
            'get_feedback_topic_by_user_id',
            feedback_topic,
        )
        update = MagicMock()
        update.edited_message = None
        update.effective_user.id = 123
        context = MagicMock()
        context.user_data = {'command': 'tickets_admin:create'}
        context.bot_data = {'feedback_group_id': 456}

        await main_hl.feedback_send_msg(update, context)

        feedback_topic.assert_not_awaited()

    asyncio.run(run())