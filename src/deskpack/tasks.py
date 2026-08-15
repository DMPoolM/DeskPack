"""后台任务封装:把阻塞的捕获/保存/恢复工作移出 Qt 主线程。"""
from __future__ import annotations

from typing import Any, Callable, List, Optional

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot


class TaskSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class Task(QRunnable):
    """把一个可调用对象放到全局线程池执行,通过信号回传结果或错误文本。"""

    def __init__(self, function: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.function = function
        self.args = args
        self.kwargs = kwargs
        self.signals = TaskSignals()

    @Slot()
    def run(self) -> None:
        try:
            self.signals.finished.emit(self.function(*self.args, **self.kwargs))
        except Exception as exc:  # noqa: BLE001 - 槽内异常必须回传给 UI 展示
            self.signals.failed.emit(str(exc))


def run_task(
    function: Callable[..., Any],
    *args: Any,
    on_done: Optional[Callable[[Any], None]] = None,
    on_error: Optional[Callable[[str], None]] = None,
    **kwargs: Any,
) -> Task:
    task = Task(function, *args, **kwargs)
    if on_done:
        task.signals.finished.connect(on_done)
    if on_error:
        task.signals.failed.connect(on_error)
    QThreadPool.globalInstance().start(task)
    return task


def keep_alive(task: Task, tasks: List[Task]) -> None:
    """持有任务引用直到回调,防止 Python 对象提前回收导致信号丢失。"""
    tasks.append(task)
    task.signals.finished.connect(lambda _result, _task=task: _discard(_task, tasks))
    task.signals.failed.connect(lambda _error, _task=task: _discard(_task, tasks))


def _discard(task: Task, tasks: List[Task]) -> None:
    if task in tasks:
        tasks.remove(task)
