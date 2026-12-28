class TimeoutException(SystemExit):
    """
    Exception for when a worker takes too long to complete a task
    Raising SystemExit will make sure the function terminates gracefully.
    """

    pass


class TaskFailed(Exception):
    """
    A django.tasks task failed in run_django_task.

    The message is the task's exception class path (e.g. "builtins.ValueError"),
    so Q2 saves "<class path> : <traceback>" and get_result() can build Django's
    TaskError from it. The task's exception stays in the traceback as the cause.
    """

    pass
