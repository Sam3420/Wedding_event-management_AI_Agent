
from agent.extractor import extract_facts

tests = [
    "We have increased the guest count to 300.",
    "The bride hates lilies. Use hydrangeas instead.",
    "The photographer promised to deliver the photos by 20 January.",
    "Hey, how are you?",
]

for message in tests:
    print(f"\nMessage: {message}")
    print("Extracted:", extract_facts(message, "Reddy wedding"))
