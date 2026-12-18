
import asyncio
import logging
from datetime import date

from agent.graph import run_agent
from db import service

logger = logging.getLogger(__name__)


async def start(update, context):
    """Register a customer using their wedding invite code."""

    if not update.message:
        return

    chat_id = update.effective_chat.id
    args = context.args

    if not args:
        await update.message.reply_text(
            "Welcome to the Wedding Planner Assistant!\n\n"
            "Please use your wedding invitation link to join."
        )
        return

    user = update.effective_user
    name = user.full_name if user else None

    wedding = service.register_customer(
        invite_code=args[0],
        chat_id=chat_id,
        name=name,
        role="customer",
    )

    if wedding is None:
        await update.message.reply_text(
            "Invalid invitation code. Please check your link and try again."
        )
        return

    await update.message.reply_text(
        f"Welcome! You've successfully joined {wedding.name}.\n\n"
        "I'm your wedding planning assistant. "
        "You can now send me your preferences, questions and updates."
    )


async def handle_message(update, context):
    """Hand customer messages to the LangGraph agent and reply with its answer."""

    if not update.message or not update.message.text:
        return

    chat_id = update.effective_chat.id
    message = update.message.text.strip()

    wedding = service.get_wedding_for_chat(chat_id)

    if not wedding:
        await update.message.reply_text(
            "Please join your wedding first using your invitation link."
        )
        return

    user = update.effective_user
    who = user.full_name if user else "customer"

    # Groq and Hindsight calls block, so keep them off the bot's event loop
    reply = await asyncio.to_thread(run_agent, {
        "wedding_id": wedding.id,
        "wedding_name": wedding.name,
        "chat_id": chat_id,
        "text": message,
        "source": f"Telegram, {who}, {date.today():%Y-%m-%d}",
    })

    await update.message.reply_text(reply)
