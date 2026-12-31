"""Two clusters report the same task and their save_task calls overlap."""

import pytest
from django.db.models.query import QuerySet
from django.utils import timezone

from django_q.humanhash import uuid
from django_q.models import Task
from django_q.monitor import save_task


def _report(tag, success):
    return {
        "id": tag[1],
        "name": tag[0],
        "func": "math.copysign",
        "args": (1, -1),
        "kwargs": {},
        "started": timezone.now(),
        "stopped": timezone.now(),
        "success": success,
        "result": "ok" if success else "boom",
    }


def _save_in_between(monkeypatch, other):
    """Run save_task(other) right after the next Task read, before its write."""
    original = QuerySet.get
    pending = [other]

    def get(queryset, *args, **kwargs):
        try:
            return original(queryset, *args, **kwargs)
        finally:
            if pending and queryset.model is Task:
                save_task(pending.pop(), None)

    monkeypatch.setattr(QuerySet, "get", get)


@pytest.mark.django_db(transaction=True)
def test_first_report_success_is_not_lost(monkeypatch):
    tag = uuid()
    _save_in_between(monkeypatch, _report(tag, success=False))

    save_task(_report(tag, success=True), None)

    task = Task.objects.get(id=tag[1])
    assert task.success is True
    assert task.result == "ok"
    assert task.attempt_count == 2


@pytest.mark.django_db(transaction=True)
def test_success_is_not_overwritten_by_failure(monkeypatch):
    tag = uuid()
    save_task(_report(tag, success=False), None)
    _save_in_between(monkeypatch, _report(tag, success=True))

    save_task(_report(tag, success=False), None)

    task = Task.objects.get(id=tag[1])
    assert task.success is True
    assert task.result == "ok"


@pytest.mark.django_db(transaction=True)
def test_overlapping_failures_are_both_counted(monkeypatch):
    tag = uuid()
    save_task(_report(tag, success=False), None)
    _save_in_between(monkeypatch, _report(tag, success=False))

    save_task(_report(tag, success=False), None)

    assert Task.objects.get(id=tag[1]).attempt_count == 3
