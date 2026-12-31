"""시험용 tokenizer의 counter와 만든 세계. 한 번만 만들고 읽기만 한다(고치는 시험은 사본을 쓴다).

시험용 소형 tokenizer로 만든 세계다. 실제 tokenizer로 만든 세계를 말하지 않는다.
"""

from __future__ import annotations

import pytest

from fcl.model.data_ext.worlds import make_world
from tests.p0.test_data_names import build_test_counter


@pytest.fixture(scope="session")
def tokenizer_folder(tmp_path_factory):
    return tmp_path_factory.mktemp("tokenizer")


@pytest.fixture(scope="session")
def counter(tokenizer_folder):
    return build_test_counter(tokenizer_folder)


@pytest.fixture(scope="session")
def made(counter, tmp_path_factory):
    """분할마다의 첫 세계. {이름: MadeWorld}."""
    root = tmp_path_factory.mktemp("worlds")
    first = {"dev-A": 1000000, "dev-B": 2000000, "train": 0}
    return {name: make_world(name, seed, counter, root / name) for name, seed in first.items()}
