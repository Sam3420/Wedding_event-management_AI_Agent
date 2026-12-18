
import logging

from db import service
from agent.classifier import classify_message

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
    """Classify and route incoming customer messages."""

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

    category = classify_message(message)
    logger.info("Message category: %s", category)

    if category == "booking":
        reply = service.handle_booking_message(chat_id, message)

    elif category == "faq":
        faq = service.get_wedding_faq(wedding.id)

        if faq:
            reply = "Here is the information I have:\n"
            reply += "\n".join(
                f"• {key.replace('_', ' ').title()}: {value}"
                for key, value in faq.items()
            )
        else:
            reply = (
                "I don't have that information recorded yet. "
                "Please check with your wedding planner."
            )

    elif category == "greeting":
        reply = (
            f"Hello! I'm here to help with {wedding.name}. "
            "You can share updates, ask questions or request bookings."
        )

    elif category == "update":
        reply = (
            "Got it! I've received your update. "
            "I'm preparing to save it to your wedding memory."
        )

    elif category == "question":
        reply = (
            "I'll check the previous wedding discussions for that. "
            "Memory retrieval is being connected."
        )

    else:
        reply = (
            "I can help with wedding bookings, arrangements, "
            "preferences and questions. What would you like to know?"
        )

    await update.message.reply_text(reply)
