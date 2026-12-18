
import asyncio
import os

from dotenv import load_dotenv
from telegram import Bot

load_dotenv()

async def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN")

    async with Bot(token=token) as bot:
        info = await bot.get_me()
        print("Connected successfully!")
        print("Bot name:", info.first_name)
        print("Bot username:", info.username)

if __name__ == "__main__":
    asyncio.run(main())
