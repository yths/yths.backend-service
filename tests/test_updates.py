import json
from unittest.mock import Mock, patch

import pytest

import update_count
from jobs import updates


def published(side_effect: object = None, return_value: int = 0) -> dict[str, object]:
    r = Mock()
    with patch("jobs.updates.update_count.count_outstanding_updates", side_effect=side_effect) as count:
        count.return_value = return_value
        updates.run(r)
    stream, fields = r.xadd.call_args.args
    assert stream == "updates"
    measurement: dict[str, object] = json.loads(fields["measurement"])
    return measurement


def test_the_count_is_published() -> None:
    assert published(return_value=12) == {"outstanding_updates": 12}


# Both used to be published as 0, which a client draws as an up-to-date system.
@pytest.mark.parametrize("error", [update_count.UncountableError("no package manager known for alpine"), OSError()])
def test_a_count_that_cannot_be_taken_is_published_as_unknown(error: Exception) -> None:
    assert published(side_effect=error) == {"outstanding_updates": None}
