"""Scenario model for the owner's 30-day month. Prices in CNY, not billing code."""
from decimal import Decimal as D

CAP = D("100")
FIXED = D("35")
OTHER = D("30")  # memory, vision, backup reserves; remote voice priced separately


def cost(turns, input_tokens, output_tokens, peak):
    if any(type(n) is not int or n < 0 for n in (turns, input_tokens, output_tokens)):
        raise ValueError("expected nonnegative integers")
    return D(turns * (input_tokens + 4 * output_tokens) * (2 if peak else 1)) / D(1000000)


def scenario(extra_voice_turns, prompt=3000, output=300):
    turns = 30 * (50 + extra_voice_turns)
    low, high = [cost(turns, prompt, output, peak) for peak in (False, True)]
    return turns, low, high, CAP - FIXED - OTHER - high


if __name__ == "__main__":
    for extra, prompt in ((0, 3000), (30, 3000), (60, 3000), (30, 6000)):
        print("calls, offpeak, peak, remaining after reserves:", *scenario(extra, prompt))
