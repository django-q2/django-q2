import pytest
from django.core.exceptions import ValidationError

from django_q.conf import Conf
from django_q.models import Schedule, validate_func, validate_hook


def test_validate_func(monkeypatch):
    func_choices = {
        "django_q.tests.tasks.word_multiply": "Word Multiply",
        "django_q.tests.tasks.word_count": "Word Count",
    }

    monkeypatch.setattr(Conf, "SCHEDULE_FUNC_CHOICES", func_choices)

    try:
        validate_func("django_q.tests.tasks.word_multiply")
    except Exception:
        pytest.fail("validate_func raised unexpected Exception!")

    with pytest.raises(ValidationError):
        validate_func("django_q.tests.tasks.invalid_func")


def test_validate_hook(monkeypatch):
    hook_choices = {"django_q.tests.tasks.result_hook": "Result Hook"}

    monkeypatch.setattr(Conf, "SCHEDULE_HOOK_CHOICES", hook_choices)

    try:
        validate_hook("django_q.tests.tasks.result_hook")
    except Exception:
        pytest.fail("validate_hook raised unexpected Exception!")

    with pytest.raises(ValidationError):
        validate_hook("django_q.tests.tasks.invalid_hook")


def test_model_validators():
    assert validate_func in Schedule._meta.get_field("func").validators
    assert validate_hook in Schedule._meta.get_field("hook").validators
