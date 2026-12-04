import sys
from faster_whisper import WhisperModel

audio, saida = sys.argv[1], sys.argv[2]
model = WhisperModel("small", device="cpu", compute_type="int8")
segments, info = model.transcribe(audio, language="pt", vad_filter=True)
with open(saida, "w", encoding="utf-8") as f:
    for s in segments:
        m, sec = divmod(int(s.start), 60)
        line = f"[{m:02d}:{sec:02d}] {s.text.strip()}"
        f.write(line + "\n")
        f.flush()
print("FIM")
