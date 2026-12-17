import audioop
import re
import threading
from pathlib import Path


def inputs():
    import sounddevice as sd

    return {
        i: d["name"]
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"]
    }


def capture(index, callback):
    import sounddevice as sd

    rate = int(sd.query_devices(index, "input")["default_samplerate"])
    stream = sd.RawInputStream(
        device=index,
        channels=1,
        samplerate=rate,
        dtype="int16",
        callback=lambda data, *_: callback(bytes(data)),
    )
    stream.start()
    return stream, rate


class WarmMic:
    def __init__(self, index):
        self.lock = threading.Lock()
        self.buffer = bytearray()
        self.limit = 0
        self.sink = None
        self.device, self.rate = capture(index, self.feed)
        self.limit = int(self.rate * 0.8) * 2

    def feed(self, data):
        with self.lock:
            if self.sink is not None:
                self.sink(data)
            else:
                self.buffer.extend(data)
                del self.buffer[: max(0, len(self.buffer) - self.limit)]

    def begin(self, callback):
        with self.lock:
            if self.buffer:
                callback(bytes(self.buffer))
                self.buffer.clear()
            self.sink = callback
        return self, self.rate

    def stop(self):
        with self.lock:
            self.sink = None
            self.buffer.clear()

    close = stop

    def shutdown(self):
        try:
            self.device.close()
        finally:
            self.stop()


_model = None
_engine_lock = threading.Lock()


def preload():
    try:
        engine()
    except Exception as exc:  # noqa: BLE001 - isolate optional audio backend
        print("SenseVoice 预加载失败", exc)


def engine():
    with _engine_lock:
        return _load_engine()


def _load_engine():
    import sherpa_onnx

    global _model
    if _model is None:
        root = Path(__file__).resolve().parent / "sensevoice"
        model = root / "model.int8.onnx"
        tokens = root / "tokens.txt"
        if not model.is_file() or not tokens.is_file():
            raise FileNotFoundError("缺少 SenseVoice 模型，请完整解压更新包")
        _model = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model),
            tokens=str(tokens),
            language="auto",
            use_itn=True,
            provider="cpu",
            num_threads=3,
        )
    return _model


def segments(pcm, rate):
    """Bound decoder memory by cutting long recordings at low-energy intervals."""
    second = 2 * rate
    window = 2 * (rate // 50)
    while len(pcm) > 25 * second:
        cut = min(
            range(17 * second, 22 * second, window),
            key=lambda pos: audioop.rms(pcm[pos : pos + window], 2),
        )
        cut += 2 * (window // 4)
        yield pcm[:cut]
        pcm = pcm[cut:]
    if pcm:
        yield pcm


def recognize(samples, rate):
    if not samples or audioop.rms(samples, 2) < 12:
        return ""
    rec = engine()
    parts = []
    for pcm in segments(samples, rate):
        if audioop.rms(pcm, 2) < 12:
            continue
        stream = rec.create_stream()
        stream.accept_waveform(rate, [v / 32768.0 for v in memoryview(pcm).cast("h")])
        rec.decode_stream(stream)
        text = re.sub(r"<\|[^|]*\|>", "", stream.result.text).strip()
        if text:
            parts.append(text)
    return " ".join(parts)
