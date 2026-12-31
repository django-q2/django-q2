"""Two clusters report the same task and their save_task calls overlap."""

from threading import Thread

import pytest
from django.db import connection, transaction
from django.db.models.query import QuerySet
from django.db.models.signals import post_save
from django.utils import timezone

from django_q.humanhash import uuid
from django_q.models import Schedule, Task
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


@pytest.mark.django_db(transaction=True)
def test_a_model_instance_result_can_replace_a_failure():
    tag = uuid()
    schedule = Schedule.objects.create(func="math.copysign")
    save_task(_report(tag, success=False), None)

    save_task({**_report(tag, success=True), "result": schedule}, None)

    task = Task.objects.get(id=tag[1])
    assert task.success is True
    assert task.result.pk == schedule.pk


@pytest.mark.django_db(transaction=True)
def test_hook_signal_is_sent_if_the_row_is_pruned_meanwhile(monkeypatch):
    tag = uuid()
    save_task(_report(tag, success=False), None)
    original = QuerySet.update

    def update_then_prune(queryset, **kwargs):
        rows = original(queryset, **kwargs)
        if queryset.model is Task:
            Task.objects.filter(id=tag[1]).delete()
        return rows

    monkeypatch.setattr(QuerySet, "update", update_then_prune)
    seen = []

    def remember(sender, instance, **kwargs):
        seen.append(instance.id)

    post_save.connect(remember, sender=Task)
    try:
        save_task(_report(tag, success=True), None)
    finally:
        post_save.disconnect(remember, sender=Task)

    assert seen == [tag[1]]


@pytest.mark.django_db(transaction=True)
def test_recovers_when_the_caller_is_in_a_transaction(monkeypatch):
    if connection.vendor != "postgresql":
        pytest.skip("needs a second writer on its own connection")
    tag = uuid()

    def other_cluster():
        try:
            save_task(_report(tag, success=False), None)
        finally:
            connection.close()

    original = QuerySet.get
    pending = [Thread(target=other_cluster)]

    def get(queryset, *args, **kwargs):
        try:
            return original(queryset, *args, **kwargs)
        finally:
            if pending and queryset.model is Task:
                thread = pending.pop()
                thread.start()
                thread.join(timeout=10)

    monkeypatch.setattr(QuerySet, "get", get)

    with transaction.atomic():
        save_task({**_report(tag, success=True), "sync": True}, None)

    task = Task.objects.get(id=tag[1])
    assert task.success is True
    assert task.attempt_count == 2
