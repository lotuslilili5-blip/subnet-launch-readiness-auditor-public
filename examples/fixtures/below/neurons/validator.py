import os
from reward import reward

def set_weights(weights):
    return weights

def main():
    metagraph = os.environ.get("DEMO_METAGRAPH", "demo")
    dendrite = os.environ.get("DEMO_DENDRITE", "demo")
    score = reward("response")
    print(metagraph, dendrite, set_weights([score]))

if __name__ == "__main__":
    main()
