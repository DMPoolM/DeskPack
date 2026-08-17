import uuid

from deskpack import single_instance


def test_mutex_acquired_then_second_attempt_rejected() -> None:
    name = f"Local\\DeskPack-test-{uuid.uuid4()}"
    assert single_instance.try_become_primary(name) is True
    assert single_instance.try_become_primary(name) is False
