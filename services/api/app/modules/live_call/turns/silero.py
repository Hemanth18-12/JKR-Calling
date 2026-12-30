"""Optional CPU-only 8 kHz detector. Model is shared, recurrent state is per call."""
from functools import lru_cache

from .signals import TurnSignal, TurnSignalType


@lru_cache(maxsize=1)
def load_model(path: str):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    return ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])


class SileroVAD:
    """Use 32 ms windows. Start after 96 ms, release after 320 ms below threshold."""

    def __init__(self, model):
        import numpy as np

        self.model = model
        self.np = np
        self.reset()

    def reset(self):
        np = self.np
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.context = np.zeros(32, dtype=np.float32)
        self.buffer = bytearray()
        self.speaking = False
        self.run = 0

    def process_frame(self, frame: bytes, *, sample_rate: int, now: float) -> TurnSignal | None:
        if sample_rate != 8000 or len(frame) % 2:
            raise ValueError("Expected 8 kHz mono PCM16")
        self.buffer.extend(frame)
        np = self.np
        signal = None
        while len(self.buffer) >= 512:
            samples = np.frombuffer(self.buffer[:512], dtype="<i2").astype(np.float32) / 32768
            del self.buffer[:512]
            probability, self.state = self.model.run(None, {
                "input": np.concatenate([self.context, samples])[None, :],
                "state": self.state, "sr": np.array(8000, dtype=np.int64),
            })
            self.context = samples[-32:]
            score = float(probability.item())
            transition = score < .35 if self.speaking else score >= .5
            self.run = self.run + 1 if transition else 0
            if self.run >= (10 if self.speaking else 3):
                self.speaking = not self.speaking
                self.run = 0
                signal = TurnSignal(
                    type=TurnSignalType.LOCAL_VAD_SPEECH_START if self.speaking else TurnSignalType.LOCAL_VAD_SPEECH_END,
                    timestamp=now, confidence=score if self.speaking else 1 - score, source="silero",
                )
        return signal
