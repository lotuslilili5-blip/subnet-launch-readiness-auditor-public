import os
from protocol import DemoMessage, format_message

def main():
    wallet = os.environ.get("DEMO_WALLET", "demo")
    axon = os.environ.get("DEMO_AXON", "demo")
    message = DemoMessage(prompt="ping")
    print(wallet, axon, format_message(message))

if __name__ == "__main__":
    main()
