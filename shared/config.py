import os

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///wedding.db")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
BOT_USERNAME = os.getenv("BOT_USERNAME", "your_bot")
PLANNER_CHAT_ID = os.getenv("PLANNER_CHAT_ID", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
HINDSIGHT_API_URL = os.getenv("HINDSIGHT_API_URL", "http://localhost:8888")

# Groq's free tier caps each model at 8,000 tokens/min and 100 requests/day, so work is
# spread over two models: quick yes/no routing on FAST_MODEL, everything else on AGENT_MODEL.
AGENT_MODEL = os.getenv("AGENT_MODEL", "openai/gpt-oss-120b")
FAST_MODEL = os.getenv("FAST_MODEL", "qwen/qwen3.8-27b")
