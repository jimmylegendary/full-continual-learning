"""loader의 시험. 모델이 필요한 시험은 **무작위 초기화 소형 모델**로 돈다.

여기서 보이는 것은 파일을 고르고 견주고 여는 코드의 동작뿐이다. 실제 두 기반의 가중치로의
대조는 하지 않았다(NOT RUN). 고정 모델의 시험은 소형 모델의 폴더를 주입한 표의 고정 모델로
여는 것이다.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest
import torch

from fcl.contracts import errors
from fcl.contracts.adapter import BackendSpec
from fcl.contracts.clock import SegmentClock
from fcl.contracts.errors import ContractError, FormatError
from fcl.contracts.meter import MeterContext, MeterRecorder
from fcl.contracts.protocol import Request, Response
from fcl.runtime.backend import loader
from fcl.runtime.backend.loader import (
    PINNED_MODELS,
    RANDOM_INIT_REVISION,
    PinnedModel,
    open_backend,
    read_model_max_context,
    spec_from_base,
)
from tests.p0 import tiny_model

TINY = "fcl-tests/random-init-tiny"
PINNED_TINY = "fcl-tests/pinned-tiny"
REVISION_A = "a" * 40
REVISION_B = "b" * 40


@pytest.fixture(scope="module")
def tiny_dirs(tmp_path_factory) -> tuple[Path, Path]:
    """seed가 다른 무작위 초기화 소형 모델 폴더 둘."""
    root = tmp_path_factory.mktemp("tiny")
    tiny_model.build_tiny_tokenizer(tiny_model.default_corpus()[:400], root / "tokenizer", 700)
    first = tiny_model.build_tiny_model(root / "tokenizer", root / "seed0", 0)
    second = tiny_model.build_tiny_model(root / "tokenizer", root / "seed1", 1)
    return first, second


def recorder(served_w: int = 8192):
    """계약의 기록기와 행 목록. 과제 구간이 열려 있고 문항 id가 있다."""
    rows: list[dict] = []
    clock = SegmentClock("r1")
    clock.open("task", "in")
    context = MeterContext(item_or_piece_id="q1", context_limit=served_w)
    return MeterRecorder(clock, rows.append, context), rows


def spec(model_id=TINY, revision=None, device="cpu", dtype="float32", served_w=8192):
    return BackendSpec(model_id, revision, device, dtype, served_w)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table_of(folder: Path, revision: str = REVISION_A, **changes) -> PinnedModel:
    """폴더의 파일로 만든 고정 표의 항목. `changes`는 이름 → hash(None이면 뺀다)."""
    files = {p.name: sha(p) for p in folder.iterdir() if p.name != "RANDOM_INIT.json"}
    for name, value in changes.items():
        if value is None:
            del files[name]
        else:
            files[name] = value
    return PinnedModel(revision, files)


def pinned_copy(source: Path, target: Path) -> Path:
    """표지를 뺀 사본. 고정 모델의 폴더 꼴이다."""
    shutil.copytree(source, target)
    (target / "RANDOM_INIT.json").unlink()
    return target


def pin(monkeypatch, table: dict):
    monkeypatch.setattr(loader, "PINNED_MODELS", table)


def refused(code: str, *args, **kwargs) -> ContractError:
    with pytest.raises(ContractError) as caught:
        open_backend(*args, **kwargs)
    assert caught.value.code == code, caught.value
    return caught.value


# --- 고정 표 ------------------------------------------------------------------------


def test_the_pinned_table_holds_the_values_of_the_two_bases():
    """docs/18 §6.6의 revision과 파일별 sha256(옮긴 고정 값)."""
    shared = {
        "generation_config.json": "87b916edaaab66b3899b9d0dd0752727dff6666686da0504d89ae0a6e055a013",
        "tokenizer.json": "9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c",
        "tokenizer_config.json": "4ec77d44f62efeb38d7e044a1db318f6a939438425312dfa333b8382dbad98df",
        "special_tokens_map.json": "2b7379f3ae813529281a5c602bc5a11c1d4e0a99107aaa597fe936c1e813ca52",
    }
    assert dict(PINNED_MODELS) == {
        "HuggingFaceTB/SmolLM2-135M-Instruct": PinnedModel(
            "12fd25f77366fa6b3b4b768ec3050bf629380bac",
            {
                **shared,
                "config.json": "8eb740e8bbe4cff95ea7b4588d17a2432deb16e8075bc5828ff7ba9be94d982a",
                "model.safetensors": "5af571cbf074e6d21a03528d2330792e532ca608f24ac70a143f6b369968ab8c",
            },
        ),
        "HuggingFaceTB/SmolLM2-360M-Instruct": PinnedModel(
            "a10cc1512eabd3dde888204e902eca88bddb4951",
            {
                **shared,
                "config.json": "224f72354f10d617a359cc82ad15a3c96e866b9b2ffadb81997eeea9e88e22ee",
                "model.safetensors": "e6bffe7435d7ddc10fd3b9a9efd429dafbacb1cb17015fb5562664e7532bf86e",
            },
        ),
    }
    assert tiny_model.MARKER_NAME == loader.RANDOM_INIT_MARKER


# --- 무작위 초기화 모델 --------------------------------------------------------------


def test_a_random_init_folder_opens_with_the_mark_values(tiny_dirs):
    """무작위 초기화 소형 모델."""
    folder, _ = tiny_dirs
    meter, rows = recorder()
    backend = open_backend(spec(), meter, model_dir=folder)

    assert backend.weights_origin == "random-init"
    assert backend.spec == spec(revision="0" * 40)
    assert RANDOM_INIT_REVISION == "0" * 40
    assert backend.model_max_context == 8192
    assert backend.abilities == ("generate", "loglik", "hidden", "train")
    assert backend.model_record == {
        "id": TINY,
        "revision": "0" * 40,
        "files": {
            name: sha(folder / name)
            for name in (
                "config.json",
                "model.safetensors",
                "tokenizer.json",
                "tokenizer_config.json",
                "generation_config.json",
                "special_tokens_map.json",
                "chat_template.jinja",
            )
        },
        "tokenizer_sha256": sha(folder / "tokenizer.json"),
        "chat_template_sha256": sha(folder / "chat_template.jinja"),
    }
    assert rows == []  # 여는 것은 모델 호출이 아니다


def test_the_model_record_and_placement_fit_the_protocol_response(tiny_dirs):
    """무작위 초기화 소형 모델. `models_check` 응답의 형식과 요청 대조를 지난다."""
    folder, _ = tiny_dirs
    meter, _ = recorder()
    backend = open_backend(spec(), meter, model_dir=folder)
    request = Request(
        "r1",
        "models_check",
        {"base": f"local:{TINY}@{'0' * 40}", "device": "cpu", "dtype": "float32", "served_w": 8192},
    )
    Response.from_record(
        {
            "req_id": "r1",
            "ok": True,
            "data": {
                "model": backend.model_record,
                "device": backend.spec.device,
                "dtype": backend.spec.dtype,
                "served_w": backend.spec.served_w,
                "model_max_context": backend.model_max_context,
                "abilities": list(backend.abilities),
            },
            "usage": None,
            "error": None,
        },
        request,
    )


def test_the_random_init_revision_is_the_mark_value(tiny_dirs):
    folder, _ = tiny_dirs
    meter, _ = recorder()
    assert open_backend(spec(revision="0" * 40), meter, model_dir=folder).spec.revision == "0" * 40
    refused(errors.REVISION_MISMATCH, spec(revision=REVISION_A), meter, model_dir=folder)


@pytest.mark.parametrize(
    "model_id",
    ["HuggingFaceTB/SmolLM2-135M-Instruct", "HuggingFaceTB/SmolLM2-360M-Instruct"],
)
def test_a_marked_folder_does_not_open_as_a_pinned_model(tiny_dirs, model_id):
    folder, _ = tiny_dirs
    meter, _ = recorder()
    error = refused(errors.REVISION_MISMATCH, spec(model_id), meter, model_dir=folder)
    assert "random-init" in str(error)


def test_a_model_outside_the_table_without_the_mark_is_refused(tiny_dirs, tmp_path):
    folder = pinned_copy(tiny_dirs[0], tmp_path / "unmarked")
    meter, _ = recorder()
    refused(errors.REVISION_MISMATCH, spec(), meter, model_dir=folder)
    refused(errors.REVISION_MISMATCH, spec(), meter)  # 폴더 없이


def test_weights_that_do_not_match_the_config_are_refused(tiny_dirs, tmp_path):
    """무작위 초기화 소형 모델에서 tensor 하나를 뺀 것."""
    from safetensors.torch import load_file, save_file

    folder = tmp_path / "short"
    shutil.copytree(tiny_dirs[0], folder)
    state = load_file(folder / "model.safetensors")
    del state["model.layers.0.mlp.down_proj.weight"]
    save_file(state, folder / "model.safetensors", metadata={"format": "pt"})
    meter, _ = recorder()
    error = refused(errors.BAD_REQUEST, spec(), meter, model_dir=folder)
    assert "do not match" in str(error)


def test_a_missing_file_or_folder_is_refused_without_the_path(tiny_dirs, tmp_path):
    folder = tmp_path / "no-weights"
    shutil.copytree(tiny_dirs[0], folder)
    (folder / "model.safetensors").unlink()
    meter, _ = recorder()
    for model_dir in (folder, tmp_path / "absent"):
        error = refused(errors.BAD_REQUEST, spec(), meter, model_dir=model_dir)
        assert str(tmp_path) not in str(error)


# --- 고정 모델의 내용 확인 -----------------------------------------------------------


@pytest.fixture
def pinned_dir(tiny_dirs, tmp_path, monkeypatch) -> Path:
    """소형 모델의 폴더를 고정 모델로 만든 것. 주입한 표는 그 폴더의 hash다."""
    folder = pinned_copy(tiny_dirs[0], tmp_path / "pinned")
    pin(monkeypatch, {PINNED_TINY: table_of(folder)})
    return folder


def test_a_folder_equal_to_the_table_opens_at_the_pinned_revision(pinned_dir):
    meter, _ = recorder()
    for revision in (None, REVISION_A):
        backend = open_backend(spec(PINNED_TINY, revision), meter, model_dir=pinned_dir)
        assert backend.spec.revision == REVISION_A
        assert backend.weights_origin == "pinned-revision"
        assert backend.model_record["revision"] == REVISION_A


def test_another_requested_revision_is_refused(pinned_dir):
    meter, _ = recorder()
    refused(errors.REVISION_MISMATCH, spec(PINNED_TINY, REVISION_B), meter, model_dir=pinned_dir)
    refused(errors.REVISION_MISMATCH, spec(PINNED_TINY, RANDOM_INIT_REVISION), meter,
            model_dir=pinned_dir)  # fmt: skip


@pytest.mark.parametrize(
    "name",
    [
        "config.json",
        "model.safetensors",
        "tokenizer.json",
        "tokenizer_config.json",
        "generation_config.json",
        "special_tokens_map.json",
        "chat_template.jinja",
    ],
)
def test_one_changed_byte_in_any_read_file_is_refused(pinned_dir, name):
    path = pinned_dir / name
    data = bytearray(path.read_bytes())
    data[-1] ^= 1
    path.write_bytes(bytes(data))
    meter, _ = recorder()
    error = refused(errors.REVISION_MISMATCH, spec(PINNED_TINY), meter, model_dir=pinned_dir)
    assert name in str(error)


def test_a_folder_of_another_revision_is_refused(tiny_dirs, tmp_path, monkeypatch):
    """seed가 다른 두 소형 모델을 두 revision으로 친다."""
    older = pinned_copy(tiny_dirs[0], tmp_path / "older")
    newer = pinned_copy(tiny_dirs[1], tmp_path / "newer")
    pin(monkeypatch, {PINNED_TINY: table_of(newer, REVISION_B)})
    meter, _ = recorder()
    refused(errors.REVISION_MISMATCH, spec(PINNED_TINY), meter, model_dir=older)
    opened = open_backend(spec(PINNED_TINY), meter, model_dir=newer)
    assert opened.spec.revision == REVISION_B


@pytest.mark.parametrize("name", ["chat_template.jinja", "special_tokens_map.json"])
def test_a_file_that_would_be_read_and_is_not_listed_is_refused(pinned_dir, monkeypatch, name):
    pin(monkeypatch, {PINNED_TINY: table_of(pinned_dir, **{name: None})})
    meter, _ = recorder()
    error = refused(errors.REVISION_MISMATCH, spec(PINNED_TINY), meter, model_dir=pinned_dir)
    assert name in str(error)


@pytest.mark.parametrize("name", ["model.safetensors", "generation_config.json"])
def test_a_listed_file_that_is_missing_is_refused(pinned_dir, name):
    (pinned_dir / name).unlink()
    meter, _ = recorder()
    error = refused(errors.REVISION_MISMATCH, spec(PINNED_TINY), meter, model_dir=pinned_dir)
    assert name in str(error)


def test_the_longest_input_is_read_only_from_the_listed_config(pinned_dir):
    assert read_model_max_context(PINNED_TINY, model_dir=pinned_dir) == 8192
    config = pinned_dir / "config.json"
    config.write_text(config.read_text(encoding="utf-8").replace("8192", "16384"), "utf-8")
    with pytest.raises(ContractError) as caught:
        read_model_max_context(PINNED_TINY, model_dir=pinned_dir)
    assert caught.value.code == errors.REVISION_MISMATCH


def test_files_the_loader_does_not_read_do_not_matter(pinned_dir):
    (pinned_dir / "README.md").write_text("x", encoding="utf-8")
    (pinned_dir / "vocab.json").write_text("{}", encoding="utf-8")
    (pinned_dir / "additional_chat_templates").mkdir()
    (pinned_dir / "additional_chat_templates" / "x.jinja").write_text("x", encoding="utf-8")
    meter, _ = recorder()
    assert "vocab.json" not in open_backend(
        spec(PINNED_TINY), meter, model_dir=pinned_dir
    ).model_record["files"]


# --- 로컬 cache ----------------------------------------------------------------------


@pytest.fixture
def hf_cache(tiny_dirs, tmp_path, monkeypatch) -> Path:
    """소형 모델을 고정 모델로 놓은 Hugging Face cache(임시 폴더)."""
    from huggingface_hub import constants

    cache = tmp_path / "hub"
    folder = cache / "models--fcl-tests--pinned-tiny" / "snapshots" / REVISION_A
    pinned_copy(tiny_dirs[0], folder)
    pin(monkeypatch, {PINNED_TINY: table_of(folder)})
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(cache))
    return folder


def test_a_pinned_model_opens_from_the_local_cache(hf_cache):
    meter, _ = recorder()
    assert open_backend(spec(PINNED_TINY), meter).spec.revision == REVISION_A
    assert read_model_max_context(PINNED_TINY) == 8192


def test_a_model_not_in_the_cache_is_not_downloaded(monkeypatch, tmp_path):
    from huggingface_hub import constants

    pin(monkeypatch, {PINNED_TINY: PinnedModel(REVISION_A, {})})
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path / "empty"))
    meter, _ = recorder()
    error = refused(errors.BAD_REQUEST, spec(PINNED_TINY), meter)
    assert "nothing is downloaded" in str(error)
    assert str(tmp_path) not in str(error)


def test_the_cache_and_the_tokenizer_are_opened_from_local_files_only(hf_cache, monkeypatch):
    """두 라이브러리의 진짜 함수를 부르되, 네트워크를 막는 인자를 받았는지 적는다."""
    import huggingface_hub
    import transformers

    seen = []

    def watch(owner, name):
        original = getattr(owner, name)

        def call(*args, **kwargs):
            seen.append((name, kwargs.get("local_files_only")))
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, call)

    watch(huggingface_hub, "snapshot_download")
    watch(transformers.AutoTokenizer, "from_pretrained")
    meter, _ = recorder()
    open_backend(spec(PINNED_TINY), meter)
    assert {name for name, _ in seen} == {"snapshot_download", "from_pretrained"}
    assert all(only is True for _, only in seen), seen


# --- 장치, dtype, served W -----------------------------------------------------------


def test_omitted_placement_takes_the_defaults(tiny_dirs):
    folder, _ = tiny_dirs
    assert (loader.DEFAULT_DEVICE, loader.DEFAULT_DTYPE) == ("cpu", "float32")
    assert read_model_max_context(TINY, model_dir=folder) == 8192
    built = spec_from_base(f"local:{TINY}", model_dir=folder)
    assert built == BackendSpec(TINY, None, "cpu", "float32", 8192)
    given = spec_from_base(
        f"local:{TINY}@{'0' * 40}", device="cpu", dtype="bfloat16", served_w=100, model_dir=folder
    )
    assert given == BackendSpec(TINY, "0" * 40, "cpu", "bfloat16", 100)
    with pytest.raises(FormatError):
        spec_from_base("fcl-tests/random-init-tiny", model_dir=folder)


def test_the_served_window_is_at_most_the_longest_input(tiny_dirs):
    folder, _ = tiny_dirs
    meter, _ = recorder()
    assert open_backend(spec(served_w=8192), meter, model_dir=folder).spec.served_w == 8192
    refused(errors.BAD_REQUEST, spec(served_w=8193), meter, model_dir=folder)
    refused(errors.BAD_REQUEST, spec(served_w=0), meter, model_dir=folder)


@pytest.mark.parametrize(
    ("changes", "message"),
    [({"dtype": "int8"}, "dtype"), ({"device": "tpu"}, "device"), ({"device": "cuda:x"}, "device")],
)
def test_an_unknown_device_or_dtype_is_refused(tiny_dirs, changes, message):
    folder, _ = tiny_dirs
    meter, _ = recorder()
    error = refused(errors.BAD_REQUEST, spec(**changes), meter, model_dir=folder)
    assert message in str(error)


def test_cuda_without_a_gpu_is_refused_clearly(tiny_dirs, monkeypatch):
    folder, _ = tiny_dirs
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    meter, _ = recorder()
    for device in ("cuda", "cuda:0"):
        error = refused(errors.BAD_REQUEST, spec(device=device), meter, model_dir=folder)
        assert "no CUDA device" in str(error)


def test_a_cuda_number_that_does_not_exist_is_refused(tiny_dirs, monkeypatch):
    folder, _ = tiny_dirs
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "device_count", lambda: 1)
    meter, _ = recorder()
    error = refused(errors.BAD_REQUEST, spec(device="cuda:1"), meter, model_dir=folder)
    assert "no CUDA device 1" in str(error)


def test_a_backend_needs_a_meter(tiny_dirs):
    refused(errors.BAD_REQUEST, spec(), None, model_dir=tiny_dirs[0])


@pytest.mark.parametrize("dtype", ["float32", "bfloat16"])
def test_both_cpu_dtypes_run_every_call(tiny_dirs, dtype):
    """무작위 초기화 소형 모델."""
    folder, _ = tiny_dirs
    meter, rows = recorder()
    backend = open_backend(spec(dtype=dtype), meter, model_dir=folder)
    assert backend.spec.dtype == dtype
    assert next(backend._model.parameters()).dtype == getattr(torch, dtype)
    backend.generate("Who reports to Kade?", max_new_tokens=3)
    backend.loglik("Kade reports to", [" Bo"])
    backend.activations("Kade", hidden=[0], ffn=[1])
    assert [row["call_kind"] for row in rows] == ["generate", "loglik", "hidden"]


def test_determinism_settings_are_switched_on_and_reported(tiny_dirs):
    meter, _ = recorder()
    backend = open_backend(spec(), meter, model_dir=tiny_dirs[0])
    assert torch.are_deterministic_algorithms_enabled()
    assert backend.determinism == {
        "manual_seed": 0,
        "use_deterministic_algorithms": True,
        "cudnn_benchmark": False,
        "cudnn_deterministic": True,
        "torch_num_threads": torch.get_num_threads(),
    }
