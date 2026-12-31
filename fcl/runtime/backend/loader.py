"""고정 기반을 로컬 파일에서 연다(docs/18 §2.1 ①, §6.6, KS-03).

`open_backend`가 유일한 입구다. 앞의 두 인자는 계약의 `OpenBackend`와 같다.

- **고정 모델**(`PINNED_MODELS`): revision이 고정 값이어야 하고, 읽는 파일마다 sha256이 표와
  같아야 한다. 다르거나, 표에 없는 파일을 읽어야 하거나, 표의 파일이 없으면 REVISION_MISMATCH다.
- **무작위 초기화 모델**: 폴더에 `RANDOM_INIT.json`이 있다. revision 칸은 0이 40개인 표지 값이고
  `weights_origin`은 random-init이다. 고정 모델의 이름으로는 열 수 없다.
- 표에도 없고 표지도 없는 모델은 열지 않는다.

읽는 파일은 `REQUIRED_FILES`와, 있으면 `OPTIONAL_FILES`뿐이다. 폴더의 다른 파일은 읽지 않는다.
tokenizer는 그 파일들의 검사한 bytes만 옮긴 임시 폴더에서 읽고, 가중치는 검사한 bytes를 그대로
올린다. 네트워크를 쓰지 않는다: 폴더를 주지 않으면 Hugging Face의 로컬 cache에서만 찾는다.
오류 글에는 폴더의 경로를 싣지 않는다.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import torch

from fcl.contracts.adapter import BackendSpec, Meter
from fcl.contracts.canon import check_record, compile_schema, sha256_hex
from fcl.contracts.errors import BAD_REQUEST, REVISION_MISMATCH, ContractError
from fcl.contracts.protocol import DTYPES, OPS
from fcl.runtime.backend import arch
from fcl.runtime.backend.torch_backend import TorchBackend, enable_determinism

RANDOM_INIT_MARKER = "RANDOM_INIT.json"
RANDOM_INIT_REVISION = "0" * 40
DEFAULT_DEVICE = "cpu"
DEFAULT_DTYPE = "float32"
# served W의 기본값은 모델의 최대 context다(`read_model_max_context`).

CONFIG_FILE = "config.json"
WEIGHTS_FILE = "model.safetensors"
TOKENIZER_FILE = "tokenizer.json"
REQUIRED_FILES = (CONFIG_FILE, WEIGHTS_FILE, TOKENIZER_FILE, "tokenizer_config.json")
# 있으면 읽는 파일. tokenizer와 종료 token을 정하는 것들이다.
OPTIONAL_FILES = (
    "generation_config.json",
    "special_tokens_map.json",
    "added_tokens.json",
    "chat_template.jinja",
)


@dataclass(frozen=True)
class PinnedModel:
    revision: str
    files: Mapping[str, str]  # 파일 이름 → sha256


_SHARED_FILES = {
    "generation_config.json": "87b916edaaab66b3899b9d0dd0752727dff6666686da0504d89ae0a6e055a013",
    "tokenizer.json": "9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c",
    "tokenizer_config.json": "4ec77d44f62efeb38d7e044a1db318f6a939438425312dfa333b8382dbad98df",
    "special_tokens_map.json": "2b7379f3ae813529281a5c602bc5a11c1d4e0a99107aaa597fe936c1e813ca52",
}
PINNED_MODELS: Mapping[str, PinnedModel] = {
    "HuggingFaceTB/SmolLM2-135M-Instruct": PinnedModel(
        "12fd25f77366fa6b3b4b768ec3050bf629380bac",
        {
            **_SHARED_FILES,
            CONFIG_FILE: "8eb740e8bbe4cff95ea7b4588d17a2432deb16e8075bc5828ff7ba9be94d982a",
            WEIGHTS_FILE: "5af571cbf074e6d21a03528d2330792e532ca608f24ac70a143f6b369968ab8c",
        },
    ),
    "HuggingFaceTB/SmolLM2-360M-Instruct": PinnedModel(
        "a10cc1512eabd3dde888204e902eca88bddb4951",
        {
            **_SHARED_FILES,
            CONFIG_FILE: "224f72354f10d617a359cc82ad15a3c96e866b9b2ffadb81997eeea9e88e22ee",
            WEIGHTS_FILE: "e6bffe7435d7ddc10fd3b9a9efd429dafbacb1cb17015fb5562664e7532bf86e",
        },
    ),
}


def _refuse(message: str, code: str = BAD_REQUEST) -> ContractError:
    return ContractError(code, message)


@dataclass(frozen=True)
class _Source:
    """연 폴더와 그 모델의 revision·출처. `pinned`가 있으면 파일을 표와 견준다."""

    model_id: str
    folder: Path
    revision: str
    weights_origin: str
    pinned: PinnedModel | None


def _cached_folder(model_id: str, revision: str) -> Path:
    from huggingface_hub import snapshot_download

    try:
        return Path(
            snapshot_download(repo_id=model_id, revision=revision, local_files_only=True)
        )
    except Exception:  # 오류 글에 cache의 경로가 있다
        raise _refuse(
            f"{model_id}@{revision} is not in the local cache; nothing is downloaded"
        ) from None


def _wrong_revision(model_id: str, pinned: PinnedModel, revision: str) -> ContractError:
    return _refuse(
        f"{model_id} is pinned at {pinned.revision}, not at {revision}", REVISION_MISMATCH
    )


def _locate(model_id: str, revision: str | None, model_dir: str | Path | None) -> _Source:
    pinned = PINNED_MODELS.get(model_id)
    if model_dir is None:
        if pinned is None:
            raise _refuse(f"{model_id} is not a pinned model; give its folder", REVISION_MISMATCH)
        if revision not in (None, pinned.revision):
            raise _wrong_revision(model_id, pinned, revision)
        folder = _cached_folder(model_id, pinned.revision)
    else:
        folder = Path(model_dir)
        if not os.path.isdir(folder):  # 권한 오류에도 경로를 내지 않는다
            raise _refuse(f"the folder of {model_id} does not exist")
    if os.path.lexists(folder / RANDOM_INIT_MARKER):
        if pinned is not None:
            raise _refuse(
                f"{model_id} is a pinned model but the folder is marked as random-init",
                REVISION_MISMATCH,
            )
        if revision not in (None, RANDOM_INIT_REVISION):
            raise _refuse(f"a random-init model has no revision {revision}", REVISION_MISMATCH)
        return _Source(model_id, folder, RANDOM_INIT_REVISION, "random-init", None)
    if pinned is None:
        raise _refuse(
            f"{model_id} is not a pinned model and its folder has no random-init mark",
            REVISION_MISMATCH,
        )
    if revision not in (None, pinned.revision):
        raise _wrong_revision(model_id, pinned, revision)
    return _Source(model_id, folder, pinned.revision, "pinned-revision", pinned)


def _file_names(source: _Source) -> list[str]:
    """읽을 파일. 고정 모델은 표에 있는 읽을 파일이 모두 있어야 한다(표에 없는 것은 `_read`가)."""
    present = [n for n in OPTIONAL_FILES if os.path.exists(source.folder / n)]
    names = [*REQUIRED_FILES, *present]
    missing = [name for name in names if not os.path.isfile(source.folder / name)]
    if source.pinned is not None:
        missing += [
            name
            for name in OPTIONAL_FILES
            if name in source.pinned.files and name not in names
        ]
    if missing:
        code = BAD_REQUEST if source.pinned is None else REVISION_MISMATCH
        raise _refuse(f"{source.model_id}: missing model files {missing}", code)
    return names


def _read(source: _Source, name: str) -> tuple[bytes, str]:
    """파일의 bytes와 sha256. 고정 모델은 표에 없거나 표의 값과 다르면 거부한다."""
    try:
        data = (source.folder / name).read_bytes()
    except OSError:
        raise _refuse(f"{source.model_id}: cannot read {name}") from None
    digest = sha256_hex(data)
    if source.pinned is not None and digest != source.pinned.files.get(name):
        raise _refuse(
            f"{source.model_id}: {name} is not the file of the pinned revision", REVISION_MISMATCH
        )
    return data, digest


def _config(source: _Source, data: bytes):
    from transformers import LlamaConfig

    try:
        record = json.loads(data)
        if record["model_type"] != "llama":
            raise _refuse(f"{source.model_id}: only Llama models are supported")
        return LlamaConfig.from_dict(record)
    except ContractError:
        raise
    except Exception as error:
        raise _refuse(
            f"{source.model_id}: cannot read {CONFIG_FILE} ({type(error).__name__})"
        ) from None


def read_model_max_context(
    model_id: str, revision: str | None = None, *, model_dir: str | Path | None = None
) -> int:
    """모델이 받는 가장 긴 입력의 token 수. served W를 생략했을 때의 값이다.

    설정 파일만 읽고 가중치는 읽지 않는다. 고정 모델은 설정의 hash를 본다.
    """
    source = _locate(model_id, revision, model_dir)
    data, _ = _read(source, CONFIG_FILE)
    return _config(source, data).max_position_embeddings


def spec_from_base(
    base: str,
    *,
    device: str | None = None,
    dtype: str | None = None,
    served_w: int | None = None,
    model_dir: str | Path | None = None,
) -> BackendSpec:
    """`local:<모델 id>[@<revision>]`과 생략할 수 있는 자리에서 `BackendSpec`을 만든다.

    생략한 장치와 dtype은 `DEFAULT_DEVICE`, `DEFAULT_DTYPE`이고 served W는 모델의 최대
    context다. `base`의 꼴은 프로토콜의 것이다.
    """
    check_record(
        {"base": base}, compile_schema(OPS["models_check"].payload), "base"
    )  # 어긋나면 FormatError
    model_id, _, revision = base.removeprefix("local:").partition("@")
    if served_w is None:
        served_w = read_model_max_context(model_id, revision or None, model_dir=model_dir)
    return BackendSpec(
        model_id,
        revision or None,
        DEFAULT_DEVICE if device is None else device,
        DEFAULT_DTYPE if dtype is None else dtype,
        served_w,
    )


def _check_placement(spec: BackendSpec) -> None:
    device = compile_schema(OPS["models_check"].payload["properties"]["device"])
    check_record(spec.device, device, "device")
    if spec.dtype not in DTYPES:
        raise _refuse(f"dtype is one of {list(DTYPES)}")
    if type(spec.served_w) is not int or spec.served_w < 1:
        raise _refuse("served_w is a positive integer")
    if spec.device.startswith("cuda"):
        if not torch.cuda.is_available():
            raise _refuse(f"device {spec.device}: no CUDA device is available on this machine")
        number = int(spec.device.partition(":")[2] or 0)
        if number >= torch.cuda.device_count():
            raise _refuse(f"device {spec.device}: there is no CUDA device {number}")


def _model(source: _Source, config, weights: bytes, spec: BackendSpec):
    from safetensors.torch import load
    from transformers import LlamaForCausalLM

    try:
        model, info = LlamaForCausalLM.from_pretrained(
            None,
            config=config,
            state_dict=load(weights),
            dtype=getattr(torch, spec.dtype),
            attn_implementation="sdpa",
            output_loading_info=True,
        )
    except Exception as error:
        raise _refuse(
            f"{source.model_id}: cannot load the weights ({type(error).__name__})"
        ) from None
    wrong = [key for name in ("missing_keys", "unexpected_keys", "mismatched_keys")
             for key in info[name]]  # fmt: skip
    if wrong:
        raise _refuse(f"{source.model_id}: the weights do not match the config ({len(wrong)} keys)")
    model.requires_grad_(False)
    model.eval()
    return model.to(spec.device)


def _tokenizer(source: _Source, files: Mapping[str, bytes]):
    from transformers import AutoTokenizer

    with tempfile.TemporaryDirectory(prefix="fcl-tokenizer-") as work:
        for name, data in files.items():
            Path(work, name).write_bytes(data)
        try:
            tokenizer = AutoTokenizer.from_pretrained(
                work, local_files_only=True, trust_remote_code=False
            )
        except Exception as error:
            raise _refuse(
                f"{source.model_id}: cannot load the tokenizer ({type(error).__name__})"
            ) from None
    if not (tokenizer.chat_template is None or isinstance(tokenizer.chat_template, str)):
        raise _refuse(f"{source.model_id}: one chat template is supported")
    return tokenizer


def _end_tokens(source: _Source, tokenizer, config, files: Mapping[str, bytes]) -> set[int]:
    """종료 token. tokenizer, 모델 설정, 생성 설정의 eos를 모은다."""
    found = [tokenizer.eos_token_id, config.eos_token_id]
    if "generation_config.json" in files:
        try:
            found.append(json.loads(files["generation_config.json"]).get("eos_token_id"))
        except (ValueError, AttributeError):
            raise _refuse(f"{source.model_id}: cannot read generation_config.json") from None
    ids: set[int] = set()
    for value in found:
        if value is not None:
            ids.update(value if isinstance(value, list) else [value])
    return ids


def open_backend(
    spec: BackendSpec,
    meter: Meter,
    *,
    model_dir: str | Path | None = None,
    raw_sink: Callable[[dict], object] | None = None,
    before_op: Callable[[], object] | None = None,
) -> TorchBackend:
    """`spec`의 모델을 로컬 파일에서 연다. 계량기 없이는 열 수 없다.

    `model_dir`을 주지 않으면 고정 모델을 Hugging Face의 로컬 cache에서 찾는다. `raw_sink`는
    모델 연산마다 원시 출력 사전 하나를 받고, `before_op`는 모델 연산의 forward 앞마다 불려 받지
    않을 때 예외를 낸다(`torch_backend`).
    """
    if meter is None:
        raise _refuse("a backend needs a meter")
    _check_placement(spec)
    source = _locate(spec.model_id, spec.revision, model_dir)
    contents, hashes = {}, {}
    for name in _file_names(source):
        contents[name], hashes[name] = _read(source, name)
    config = _config(source, contents[CONFIG_FILE])
    max_context = config.max_position_embeddings
    if spec.served_w > max_context:
        raise _refuse(
            f"served_w {spec.served_w} is larger than the model's longest input {max_context}"
        )
    determinism = enable_determinism(spec.device)
    model = _model(source, config, contents.pop(WEIGHTS_FILE), spec)
    tokenizer = _tokenizer(source, contents)
    template = tokenizer.chat_template
    record = {
        "id": spec.model_id,
        "revision": source.revision,
        "files": hashes,
        "tokenizer_sha256": hashes[TOKENIZER_FILE],
        "chat_template_sha256": None if template is None else sha256_hex(template.encode()),
    }
    return TorchBackend(
        model,
        tokenizer,
        spec=BackendSpec(
            spec.model_id, source.revision, spec.device, spec.dtype, spec.served_w
        ),
        meter=meter,
        model_record=record,
        model_max_context=max_context,
        weights_origin=source.weights_origin,
        shape=arch.model_shape(model),
        eos_token_ids=_end_tokens(source, tokenizer, config, contents),
        determinism=determinism,
        raw_sink=raw_sink,
        before_op=before_op,
    )
