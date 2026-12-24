"""How a few old cards read on screen (jury round 2, 2026-12-24). The bank
keeps the owner's files word for word; only what a player is shown changes.

- "s*x", "s*xual" and "s**y" are written out: the stars hid nothing.
- Some cards that could out someone, push them to undress or send something
  intimate, or make light of phone checking or of being hurt say something
  kinder, in the same place, at the same level."""

import re

STARS = [(re.compile(r"s\*x", re.IGNORECASE), "ex"), (re.compile(r"s\*\*y", re.IGNORECASE), "exy")]
KINDER = {
    "Have you ever kissed someone of the same gender? Tell us about it.": "What's the most surprising kiss you've ever had?",
    "Have you ever wanted to try s*x with someone of the same gender?": "What have you always been curious about but never said out loud?",
    "Have you ever kissed someone of the same sex?": "Which kiss do you still think about?",
    "Challenge: Let your partner control your phone for 2 minutes.":
        "Challenge: Put both your phones face down. The first to touch one makes the drinks.",
    "Remove one piece of clothing right now, no questions asked.": "Take off one piece of clothing, only if you feel like it.",
    "Send me a voice note of you moaning (or pretending to).": "Whisper something you'd only ever say to me.",
    "Send me a voice note of you moaning (or pretending).": "Lean in and whisper what you like most about tonight.",
    "Send me your sexiest selfie right now (or describe how you'd pose).":
        "Describe the outfit you'd wear to make me forget my own name.",
    "Send me your sexiest selfie or describe your pose.": "Strike the pose you'd use on a magazine cover for me.",
    "When did you first realise I could hurt you, and why did you stay?":
        "When did you first feel you could be completely yourself with me?",
    "Remove one piece of clothing right here and now.":
        "Take off one thing you're wearing, only if you want to.",
    "Have you ever sent nudes? Who to?":
        "What's the boldest message you've ever sent me?",
    "Have you ever sent nudes? How did you feel afterward?":
        "What's the boldest picture you've ever wanted to send?",
    "Do your best sexy walk and send a video.":
        "Do your best runway walk across the room.",
    "Send me a photo showing more skin than you'd ever share anywhere else. For my eyes only.":
        "Tell me the part of you that you wish I'd kiss more often.",
    "Send me a photo in the underwear you'd most like me to take off you.":
        "Describe the outfit you'd most like me to notice you in.",
    "What’s a secret desire you’ve had since you were a teenager?":
        "What's a secret wish you've never told me?",
    "Would you rather try public s*x or s*x in a moving car?":
        "Would you rather spend a night in a hotel or a night under the stars?",
}
# Never a Daily Question, or not one for the first days.
NOT_DAILY = ["When did you first realise I could hurt you, and why did you stay?"]
LATER_DAILY = ["Are you scared of getting hurt again?", "What's been weighing on you lately?"]


def shown(text):
    """The words a player sees for a bank card."""
    if text in KINDER:
        return KINDER[text]
    for pattern, rest in STARS:
        text = pattern.sub(lambda match, rest=rest: match.group(0)[0] + rest, text)
    return text
