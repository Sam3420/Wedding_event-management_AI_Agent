
async def start(update, context):
    """Handle customer onboarding through an invite code."""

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

    invite_code = args[0]

    # TODO: Connect this to Builder B's database function.
    await update.message.reply_text(
        f"Invite code received: {invite_code}\n"
        f"Your Telegram chat ID: {chat_id}\n\n"
        "Wedding registration will be connected soon."
    )
