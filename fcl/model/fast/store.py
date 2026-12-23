"""가지의 저장, 불러오기, 복원 검사. 형식은 toy_world_spec.md 9.4절이다.

가지 하나의 폴더(`branches/<가지 id>/`. 부르는 쪽이 준다)에는 다음을 한 번만 쓴다.

    branch.safetensors   텐서를 저장하는 가지만. fp32
    meta.json            `META_KEYS`가 모두 있어야 쓴다

**텐서 이름의 규칙.** `<모듈 경로>.A`와 `<모듈 경로>.B`다. 모듈 경로는 기반 모델의
`named_modules()`가 내는 그 행렬의 이름이다. A는 rank × 입력 차원, B는 출력 차원 × rank이고
더하는 가중치는 `B @ A`다(docs/22 C2의 「이름 붙은 low-rank 변화량」과 맞출 자리).

meta.json의 key는 9.4절의 항목이다. 이름은 docs/21 §7.5의 bundle manifest를 따른다
(`base_model_revision`, `source_root_ids`, `parent_versions`, `content_hashes`).
`matrices`, `content_hashes`, `restore_check`는 여기서 만들고 나머지(`CALLER_KEYS`)는
부르는 쪽이 준다. 코드 경로의 내용 hash(`code_sha256`)와 쓰기 설정 hash
(`write_settings_sha256`)도 부르는 쪽의 값이다. JSON에 적을 수 없는 유한하지 않은 손실과
비율은 문자열 `nan`, `inf`, `-inf`로 적는다.

복원 검사의 결과: `{"content_sha256": bool, "logits": bool 또는 「건너뜀(발산)」,
"passed": bool}`. 통과하지 못하면 부르는 쪽이 그 실행 단위를 INVALID로 만든다.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from safetensors.torch import load_file, save_file

from fcl.model.fast.attach import Attachment, bit_differences, full_logits
from fcl.model.fast.branch import BranchSpec, State, tensor_sha256

TENSOR_NAME = "branch.safetensors"
META_NAME = "meta.json"
SKIPPED_DIVERGED = "건너뜀(발산)"

CALLER_KEYS = (
    "branch_id",
    "base_model_revision",
    "base_weights_sha256",  # sha256 하나, 또는 {가중치 파일 이름: sha256}
    "site",
    "rank",
    "k",
    "write_settings",
    "write_settings_sha256",
    "init_seed",
    "a0_sha256",
    "source_root_ids",  # 쓴 조각 id, 쓴 순서
    "parent_versions",  # 부모 가지 id의 배열(없으면 빈 배열)
    "losses",
    "clip_ratios",
    "diverged",
    "diverged_step",
    "aux_nonfinite_generations",
    "code_sha256",
    "code_commit",
)
COMPUTED_KEYS = ("matrices", "content_hashes", "restore_check")
META_KEYS = CALLER_KEYS + COMPUTED_KEYS
WRITE_SETTING_KEYS = (
    "a0_rule",
    "augmentation",
    "dtype",
    "eta",
    "loss",
    "norm_clip",
    "ol1_checkpoint_sha256",
    "write_method",
)
_NULLABLE = ("diverged_step", "restore_check")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _exact_keys(record: Mapping, keys: Sequence[str], what: str) -> None:
    missing, extra = sorted(set(keys) - set(record)), sorted(set(record) - set(keys))
    if missing or extra:
        raise ValueError(f"{what}: missing {missing}, unexpected {extra}")


def check_meta(meta: Mapping, keys: Sequence[str] = META_KEYS) -> None:
    """항목이 모두 있는가. 하나라도 빠지면 `ValueError`."""
    _exact_keys(meta, keys, "meta")
    empty = [key for key in keys if meta[key] is None and key not in _NULLABLE]
    if empty:
        raise ValueError(f"meta: no value for {empty}")
    settings = meta["write_settings"]
    _exact_keys(settings, WRITE_SETTING_KEYS, "write settings")
    BranchSpec(meta["site"], meta["rank"], settings["write_method"])
    weights = meta["base_weights_sha256"]
    hashes = list(weights.values()) if isinstance(weights, Mapping) else [weights]
    hashes += [meta[key] for key in ("write_settings_sha256", "a0_sha256", "code_sha256")]
    if not weights or not all(isinstance(h, str) and _SHA256.fullmatch(h) for h in hashes):
        raise ValueError("meta: a sha256 is 64 lowercase hex digits")
    step = meta["diverged_step"]
    if type(meta["diverged"]) is not bool or meta["diverged"] != (step is not None):
        raise ValueError("meta: diverged_step is set exactly when diverged is true")


def _jsonable(number):
    return number if math.isfinite(number) else str(float(number))


def write_meta(folder: str | Path, meta: Mapping) -> None:
    """모든 항목이 있는 meta.json을 한 번만 쓴다."""
    check_meta(meta)
    record = dict(meta)
    for key in ("losses", "clip_ratios"):
        record[key] = [_jsonable(number) for number in record[key]]
    text = json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    with open(Path(folder) / META_NAME, "x", encoding="utf-8") as handle:
        handle.write(text + "\n")


def read_meta(folder: str | Path) -> dict:
    meta = json.loads((Path(folder) / META_NAME).read_text(encoding="utf-8"))
    check_meta(meta)
    return meta


def load_tensors(folder: str | Path) -> State:
    """branch.safetensors를 읽어 상태로 준다."""
    tensors = load_file(Path(folder) / TENSOR_NAME)
    paths = {name[:-2] for name in tensors}
    if set(tensors) != {f"{path}.{side}" for path in paths for side in "AB"}:
        raise ValueError("tensor names are <module path>.A and <module path>.B pairs")
    return {path: (tensors[f"{path}.A"], tensors[f"{path}.B"]) for path in sorted(paths)}


def restore_check(
    folder: str | Path,
    meta: Mapping,
    *,
    attachment: Attachment | None = None,
    state: State | None = None,
    token_ids: Sequence[int] | None = None,
) -> dict:
    """9.4절의 복원 검사.

    1. 파일을 다시 읽은 텐서 내용의 sha256이 `meta`의 값과 같은가.
    2. 읽은 텐서를 붙인 모델과 저장 직전의 상태(`state`)를 붙인 모델에 그 가지에 쓴 첫 조각
       (`token_ids`)을 넣어 두 logit이 bit까지 같은가. 발산한 가지는 건너뛴다.
    """
    loaded = load_tensors(folder)
    content = tensor_sha256(loaded) == meta["content_hashes"]["tensors"]
    if meta["diverged"]:
        logits: bool | str = SKIPPED_DIVERGED
    else:
        if attachment is None or state is None or token_ids is None or not attachment.attached:
            raise ValueError("the logit check needs the attachment, the state and the first piece")
        with attachment.using(state):
            before = full_logits(attachment.model, token_ids)
        with attachment.using(loaded):
            after = full_logits(attachment.model, token_ids)
        logits = bit_differences(before, after) == 0
    return {
        "content_sha256": content,
        "logits": logits,
        "passed": content and logits in (True, SKIPPED_DIVERGED),
    }


def save_branch(
    folder: str | Path,
    state: State,
    meta: Mapping,
    *,
    store_tensors: bool,
    attachment: Attachment | None = None,
    token_ids: Sequence[int] | None = None,
) -> dict:
    """가지를 저장하고 쓴 meta를 준다.

    `meta`는 `CALLER_KEYS`를 정확히 가진다. 빠진 항목이 있으면 아무것도 쓰지 않는다.
    `store_tensors`면 텐서를 쓰고 곧바로 복원 검사를 한다(발산하지 않은 가지는 `attachment`와
    첫 조각의 `token_ids`가 필요하다). 아니면 meta.json만 남고 복원 검사의 결과는 null이다.
    """
    folder = Path(folder)
    check_meta(meta, CALLER_KEYS)
    if store_tensors and not meta["diverged"] and (attachment is None or token_ids is None):
        raise ValueError("a stored branch is checked with its attachment and first piece")
    if (folder / META_NAME).exists() or (folder / TENSOR_NAME).exists():
        raise FileExistsError("this branch folder is already written")
    matrices = [
        {"module_path": path, "in_dim": a.shape[1], "out_dim": b.shape[0], "rank": a.shape[0]}
        for path, (a, b) in sorted(state.items())
    ]
    if not matrices or any(matrix["rank"] != meta["rank"] for matrix in matrices):
        raise ValueError("the state does not have the rank meta names")
    full = {
        **meta,
        "matrices": matrices,
        "content_hashes": {"tensors": tensor_sha256(state)},
        "restore_check": None,
    }
    folder.mkdir(parents=True, exist_ok=True)
    if store_tensors:
        tensors = {
            f"{path}.{side}": tensor.detach().cpu().float().contiguous().clone()
            for path, pair in state.items()
            for side, tensor in zip("AB", pair)
        }
        save_file(tensors, folder / TENSOR_NAME)
        full["restore_check"] = restore_check(
            folder, full, attachment=attachment, state=state, token_ids=token_ids
        )
    write_meta(folder, full)
    return full
