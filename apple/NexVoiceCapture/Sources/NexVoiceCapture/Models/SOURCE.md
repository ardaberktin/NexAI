# Wake model

The encoder, decoder, joiner and vocabulary come from the sherpa-onnx 3M Chinese and English Zipformer keyword spotting release dated December 20, 2025. Nex uses the chunk-8 encoder and joiner in INT8 and the corresponding floating-point decoder. The local keyword list accepts “Hey Nex” with or without a final T.

The upstream archive has SHA-256 `68447f4fbc67e70eee3a93961f36e81e98f47aef73ce7e7ca00885c6cd3616a6`. The author identifies the model license as Apache-2.0. [Model repository](https://www.modelscope.cn/models/pkufool/icefall-kws-zipformer-zh-en-3M-2025-12-20) · [Maintainer confirmation](https://github.com/k2-fsa/sherpa-onnx/issues/3802)

| Staged file | SHA-256 |
| --- | --- |
| `encoder.onnx` | `2ca84d6bfe73e1ea3c9c49f600f7cad1c9ddd423c53c906b8bfe802444dd78d5` |
| `decoder.onnx` | `63a22dd60f40fff082ac3e09afa507f6787da36df76ded2fbe145fa233e22c21` |
| `joiner.onnx` | `190d4067b4cc20b72a42a1916e69d92052000fb7051a427ebb1bc72a69207dc1` |
| `tokens.txt` | `2d3f32311f9b692b964da3c90e830258d3e78e013cb0c992dbfb15cd5a1a71b0` |

[Upstream model documentation](https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/index.html)
