
from db import service
from agent.fact_service import process_message

wedding = service.get_wedding_for_chat(
    # Replace this with your own Telegram chat ID
    6380948839
)

if not wedding:
    raise RuntimeError("Wedding not found")

message = "We have increased the guest count to 350."

results = process_message(
    wedding_id=wedding.id,
    wedding_name=wedding.name,
    text=message,
    source="Telegram customer message",
)

for result in results:
    print(result)
