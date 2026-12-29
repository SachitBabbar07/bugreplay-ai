"""Short-lived CPU inference worker. Only the parent supplies model settings."""

import hashlib
import json
import sys
from contextlib import closing
from importlib.metadata import version


def main() -> int:
    request = json.loads(sys.stdin.buffer.read(32768))
    with open(request["path"], "rb") as weights:
        if hashlib.file_digest(weights, "sha256").hexdigest() != request["sha256"]:
            return 3
    if version("llama-cpp-python") != "0.3.19":
        return 1
    from llama_cpp import Llama

    with closing(
        Llama(
            model_path=request["path"],
            chat_format="chatml",
            n_ctx=2048,
            n_threads=4,
            n_threads_batch=4,
            n_gpu_layers=0,
            seed=17,
            verbose=False,
        )
    ) as model:
        # Fixed ChatML framing is covered by the extra allowance.
        prompt_bytes = (request["system"] + request["data"]).encode()
        if len(model.tokenize(prompt_bytes, special=False)) + 64 > request["input_limit"]:
            return 2
        response = model.create_chat_completion(
            messages=[
                {"role": "system", "content": request["system"]},
                {"role": "user", "content": request["data"]},
            ],
            response_format={"type": "json_object", "schema": request["schema"]},
            temperature=0,
            max_tokens=request["output_limit"],
        )
        usage = response.get("usage")
        print(
            json.dumps(
                {
                    "content": response["choices"][0]["message"]["content"],
                    "usage": {
                        "input_tokens": usage["prompt_tokens"],
                        "output_tokens": usage["completion_tokens"],
                    }
                    if usage
                    else None,
                }
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
