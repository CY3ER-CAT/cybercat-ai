from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [("app/database/migrations", "app/database/migrations"), ("app/remote/remote.html", "app/remote"), ("vendor", "vendor")]
binaries, hidden = [], collect_submodules("app") + collect_submodules("uvicorn") + collect_submodules("keyring.backends") + ["logging.config"]
for package in ("faster_whisper", "ctranslate2", "onnxruntime", "kokoro_onnx", "phonemizer", "espeakng_loader", "language_tags", "segments", "csvw", "sounddevice", "_sounddevice_data", "av"):
    try:
        d, b, h = collect_all(package)
        datas, binaries, hidden = datas + d, binaries + b, hidden + h
    except Exception:
        print("optional package missing:", package)

a = Analysis(["run.py"], pathex=["."], datas=datas, binaries=binaries, hiddenimports=hidden, excludes=["tkinter", "pytest"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="cy3er-backend", console=True)
COLLECT(exe, a.binaries, a.datas, name="cy3er-backend")
