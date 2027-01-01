"""The order of a template's instances. A rotation counts from the newest (design doc section 6.3)."""

from collections import defaultdict
from collections.abc import Collection

from calcify.model.tasks import ListId, Task, TaskUid, TemplateId, age_rank


def newest_instance(tasks: Collection[Task], template_id: TemplateId, *, just_finished: Task | None) -> Task | None:
    """The newest of the instances of ``template_id`` in ``tasks``, one-time ones left out. ``None`` if it has none.

    The latest ``created`` wins. Of those that tie, one that another follows is older, then ``just_finished`` wins,
    then the greatest UID and list id.
    """
    instances = [task for task in tasks if task.template_id == template_id and not task.one_time]
    return None if not instances else newest_of(instances, tasks, just_finished=just_finished)


def oldest_first(instances: Collection[Task], tasks: Collection[Task]) -> list[Task]:
    """``instances``, of one template and held in ``tasks``, oldest first.

    That is the order in which each is the newest of those before it, with nothing just finished.
    """
    left = list(instances)
    newest_first: list[Task] = []
    while left:
        newest = newest_of(left, tasks, just_finished=None)
        left.remove(newest)
        newest_first.append(newest)
    return newest_first[::-1]


def newest_of(instances: Collection[Task], tasks: Collection[Task], *, just_finished: Task | None) -> Task:
    """The newest of ``instances``, of one template and held in ``tasks``, as ``newest_instance`` has it.

    ``instances`` must not be empty.
    """
    latest = max(age_rank(task.created) for task in instances)
    tied = [task for task in instances if age_rank(task.created) == latest]
    followed = _followed(tied, tasks)
    # a loop can leave none
    newest = [task for task in tied if (task.list_id, task.uid) not in followed] or tied
    if just_finished is not None:
        for task in newest:
            if (task.list_id, task.uid) == (just_finished.list_id, just_finished.uid):
                return task
    return max(newest, key=lambda task: (task.uid, task.list_id))


def _followed(tied: Collection[Task], tasks: Collection[Task]) -> set[tuple[ListId, TaskUid]]:
    """Those of ``tied`` that another of them follows along ``prev_uid``, through any of ``tasks``."""
    # every task with a UID, as the first one would depend on the order of the copy
    previous: defaultdict[TaskUid, list[TaskUid]] = defaultdict(list)
    for task in tasks:
        if task.prev_uid is not None:
            previous[task.uid].append(task.prev_uid)

    followed: set[tuple[ListId, TaskUid]] = set()
    for later in tied:
        reached: set[TaskUid] = set()
        ahead = [] if later.prev_uid is None else [later.prev_uid]
        while ahead:
            # another client can write a loop
            if (uid := ahead.pop()) not in reached:
                reached.add(uid)
                ahead.extend(previous.get(uid, ()))
        followed.update((task.list_id, task.uid) for task in tied if task.uid in reached and task is not later)
    return followed
