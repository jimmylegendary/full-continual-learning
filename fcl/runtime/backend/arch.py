"""모델에서 구조 상수를 세어 계약의 FLOPs 식(`ledger.ModelShape`, `estimate_tflop`)에 넣는다.

식은 계약의 것을 그대로 쓰고 여기서는 상수만 센다. 파라미터는 모델이 가진 것만 세고(공유한
파라미터는 한 번) 얹은 low-rank 변화량은 세지 않는다. 입력 embedding이 `n_emb`이고 나머지가
`n_body`다(출력 head를 입력 embedding과 공유하지 않는 모델은 head가 `n_body`에 든다).
"""

from __future__ import annotations

from fcl.contracts.adapter import Module
from fcl.contracts.ledger import ModelShape


def model_shape(model: Module) -> ModelShape:
    """Llama 계열 모델(`config`, `get_input_embeddings`)의 구조 상수. meta 장치의 모델도 된다."""
    total = sum(parameter.numel() for parameter in model.parameters())
    embedding = model.get_input_embeddings().weight.numel()
    return ModelShape(
        layers=model.config.num_hidden_layers,
        hidden=model.config.hidden_size,
        n_body=float(total - embedding),
        n_emb=float(embedding),
    )
