# MINDER custom wake phrase

## Current behaviour

The bundled openWakeWord model is **Hey Jarvis**, not Hey MINDER. MINDER reports the phrase actually selected by the detector in its activity log and repeats it in the sleep prompt.

At startup, MINDER checks for this optional local file:

```text
models/wake/hey_minder.onnx
```

When it exists, the detector loads it and listens for **Hey MINDER**. When it does not exist, MINDER deliberately falls back to the pretrained **Hey Jarvis** model. Renaming the phrase in the UI or configuration cannot change what an acoustic model recognises.

## Train a Hey MINDER model

Use the upstream openWakeWord custom-model notebook rather than running model training inside the desktop assistant:

- [Official openWakeWord README — Training New Models](https://github.com/dscripka/openWakeWord#training-new-models)
- [Official custom-model training notebook](https://colab.research.google.com/drive/1q1oe2zOyZp7UsB3jJiQ1IFn8z5YfjwEb?usp=sharing)
- [Official training configuration example](https://github.com/dscripka/openWakeWord/blob/main/examples/custom_model.yml)

Set the target phrase to `hey minder` and the model name to `hey_minder`. Use the notebook's ONNX export. Keep the generated training assets and intermediate datasets outside the MINDER source tree.

A useful wake phrase model needs both positive examples (different voices, pronunciations and recording conditions saying the phrase) and negative examples (ordinary conversation, similar-sounding phrases, music and background noise). The upstream README recommends at least several thousand generated positive examples; its sample configuration recommends 20,000 or more. The upstream pretrained models were trained with a very large negative corpus, so a quick toy model should not be treated as production-ready.

The simple upstream Colab workflow is a practical starting point, but its README warns that model performance can be lower than the more detailed training workflow. Evaluate the exported model with recordings that were not used in training and check false activations in the actual room before relying on it.

## Install the trained model

1. Create the folder `models/wake/` in the MINDER repository directory.
2. Copy the exported ONNX file there as `hey_minder.onnx`.
3. Restart MINDER and enable WAKE WORD.
4. Confirm the activity log says it is listening for **Hey MINDER**. If it says **Hey Jarvis**, the custom file was not found or could not be selected.
5. Test it with several pronunciations and background sounds. Disable wake-word mode if false activations or missed detections are frequent.

The file is intentionally local and is ignored by Git. Do not commit your voice recordings, generated datasets, or personal wake-word model to the public repository.

## Runtime constraints

Training and inference are separate. The trained ONNX model is loaded by openWakeWord for local inference; it does not need a hosted inference API. MINDER's wake-word audio path uses 16 kHz mono microphone frames and runs inference on a background thread.

openWakeWord's upstream documentation currently describes its pretrained training-data pipeline as English-focused. Treat **Hey MINDER** as an English wake phrase for this workflow; recognition accuracy for other languages or pronunciations must be measured rather than assumed.
