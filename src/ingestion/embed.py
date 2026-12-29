"""Turn text into normalised vectors with the BGE model named in the settings.

The model runs in ONNX Runtime. PyTorch gives the same vectors, but needs about 300 MB
more memory, which would not fit on a small server.
"""

import numpy as np

# BGE v1.5 expects this before questions, but not before the chunks being searched.
QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class Embedder:
    max_tokens = 512  # for every BGE v1.5 model

    def __init__(self, model_name: str, revision: str):
        """Load the model, downloading it the first time."""
        import onnxruntime  # these are slow to import
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        tokenizer = hf_hub_download(model_name, "tokenizer.json", revision=revision)
        self._counter = Tokenizer.from_file(tokenizer)
        self._counter.no_truncation()  # so that text over the limit is noticed
        self._counter.no_padding()
        self._tokenizer = Tokenizer.from_file(tokenizer)
        self._tokenizer.enable_truncation(self.max_tokens)
        self._tokenizer.enable_padding()

        options = onnxruntime.SessionOptions()
        # Plenty for one question. By default there is a thread for each of the machine's
        # cores, which slows things down on a server that may use only part of one.
        options.intra_op_num_threads = 1
        self._session = onnxruntime.InferenceSession(
            hf_hub_download(model_name, "onnx/model.onnx", revision=revision),
            options,
            providers=["CPUExecutionProvider"],
        )

    def count_tokens(self, text: str) -> int:
        return len(self._counter.encode(text).ids)

    def embed_chunks(self, texts: list[str]) -> np.ndarray:
        """One row per text."""
        encoded = self._tokenizer.encode_batch(texts)
        inputs = {
            "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
            "token_type_ids": np.array([e.type_ids for e in encoded], dtype=np.int64),
        }
        tokens = self._session.run(["last_hidden_state"], inputs)[0]
        vectors = tokens[:, 0]  # BGE uses the first token's vector for the whole text
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    def embed_query(self, question: str) -> np.ndarray:
        return self.embed_chunks([QUERY_INSTRUCTION + question])[0]
