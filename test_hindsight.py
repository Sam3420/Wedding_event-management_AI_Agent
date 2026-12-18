
from agent.memory_service import remember, recall_for

print("Storing Reddy's flower preference...")
result = remember(
    wedding_id=1,
    text="The bride dislikes lilies and prefers hydrangeas.",
    source="Telegram customer message",
)
print(result)

print("\nRecalling Reddy's flower preference...")
result = recall_for(
    wedding_id=1,
    query="Which flowers does the bride prefer?",
)
print(result)

print("\nRecalling the same information from Sharma...")
result = recall_for(
    wedding_id=2,
    query="Which flowers does the bride prefer?",
)
print(result)
