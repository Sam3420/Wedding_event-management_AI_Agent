
from agent.classifier import classify_message

messages = [
    "Book the Royal Caterers for January 15",
    "Where is the wedding reception?",
    "We have increased the guest count to 300",
    "What did we decide about the flowers?",
    "Hey, hello!",
    "Tell me a joke",
]

for message in messages:
    print(f"{message}\n -> {classify_message(message)}\n")
