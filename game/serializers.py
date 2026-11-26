from rest_framework import serializers

from .levels import LEVELS
from .models import Question
from .truth_or_dare import KINDS


class QuestionInputSerializer(serializers.Serializer):
    """A couple's own question. Any other field (such as a couple id) is
    ignored: who it belongs to is never taken from the request body."""

    text = serializers.CharField(max_length=500)  # Trimmed; blank is rejected.
    # A real category: "Mixed" isn't one (prompts added there pick a category).
    mode = serializers.ChoiceField(choices=[(value, label) for value, label in Question.MODES if value != "mixed"])
    # Truth or Dare only; other modes ignore it.
    kind = serializers.ChoiceField(choices=KINDS, required=False)
    # Sweet or Spicy, picked by the author; the couple's level if left out.
    level = serializers.ChoiceField(choices=LEVELS, required=False)
