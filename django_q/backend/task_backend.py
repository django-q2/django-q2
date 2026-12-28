from django_q.conf import Conf
from django_q.exceptions import TaskFailed
from django_q.tasks import async_task, result

if not Conf.SUPPORTS_TASK_BACKEND:
    raise NotImplementedError("Task backend support requires Django ≥ 6.0")

from django.tasks import DEFAULT_TASK_QUEUE_NAME, Task
from django.tasks.backends.base import BaseTaskBackend
from django.tasks.base import TaskResult, TaskResultStatus
from django.tasks.signals import task_enqueued
from django.utils import timezone
from django.utils.json import normalize_json
from django.utils.module_loading import import_string


def run_django_task(module_path, args, kwargs):
    """Run a django.tasks Task. Q2's worker calls it like any Q2 function."""
    try:
        task = import_string(module_path)  # get the Task object from django task's path
        if not isinstance(task, Task):
            raise TypeError(f"{module_path} is not a django.tasks Task")
        # task.call() also runs async def tasks.
        return normalize_json(task.call(*args, **kwargs))  # the value must be JSON-safe
    except Exception as e:
        # The message is the exception's class path: see TaskFailed.
        exception_type = type(e)
        raise TaskFailed(
            f"{exception_type.__module__}.{exception_type.__qualname__}"
        ) from e


# The dotted path Q2 stores in the "Function" field and get_result() filters on it
RUN_DJANGO_TASK_PATH = f"{run_django_task.__module__}.{run_django_task.__qualname__}"


class DjangoQ2Backend(BaseTaskBackend):
    supports_get_result = True
    supports_async_task = True  # run_django_task's task.call() runs async tasks too

    def __init__(self, alias, params):
        super().__init__(alias, params)

    def get_result(self, result_id, *args, **kwargs):
        wait = kwargs.pop("wait", 0)
        cached = kwargs.pop("cached", Conf.CACHED)

        if args or kwargs:
            raise TypeError("get_result() received unsupported arguments")

        return result(task_id=result_id, wait=wait, cached=cached)

    def enqueue(self, task, args, kwargs):
        self.validate_task(task)

        # Normalize so a non-JSON value fails before anything is queued
        args, kwargs = normalize_json(args), normalize_json(kwargs)

        # Q2 options go as keywords, the task's args/kwargs as two plain values,
        # so the two never mix.
        q_options = {}
        if task.queue_name != DEFAULT_TASK_QUEUE_NAME:
            # Non-"default" queues map to the ALT_CLUSTERS entry of the same name.
            q_options["cluster"] = task.queue_name

        # Queue the task in Q2 and get its id. Q2's worker later calls run_django_task
        # with the plain values: the task's path and its own args and kwargs.
        result_id = async_task(
            RUN_DJANGO_TASK_PATH, task.module_path, args, kwargs, **q_options
        )

        task_result = TaskResult(
            task=task,
            id=result_id,
            status=TaskResultStatus.READY,
            enqueued_at=timezone.now(),
            started_at=None,
            finished_at=None,
            last_attempted_at=None,
            args=args,
            kwargs=kwargs,
            backend=self.alias,
            errors=[],
            worker_ids=[],
        )

        # Tell django.tasks listeners the task is queued, with its TaskResult.
        task_enqueued.send(type(self), task_result=task_result)
        return task_result
