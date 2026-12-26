"""Check the runtime and model files locally, without opening the microphone."""
from pathlib import Path
import hashlib
import importlib
import struct
import sys

ROOT = Path(__file__).resolve().parent
MODEL_FILES = {
    'model.int8.onnx': 'c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51',
    'tokens.txt': 'f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc',
    'stream/model.int8.onnx': '68c9c943840f7d9cf3e8a4970ba50f404feb5277f611fa82b7e72267786fa84a',
    'stream/tokens.txt': '6fed8c6c248516f38e7faa19404b57413e8ce259f1cbc1fa4aebc86eac32fdfd',
    'punct/model.int8.onnx': '65a3fb9f5ad7bfb96bf69e0dc4481df97f6ee60513c1d94ce981ba6effd524b1',
}
LEXICON = 'a172c4429edf1536d527332501b7a33871b195c74e4812ef6c7ba34e08972997'


def check_file(path, expected, label):
    if not path.is_file():
        return f'缺少 {label}'
    try:
        with path.open('rb') as f:
            actual = hashlib.file_digest(f, 'sha256').hexdigest()
    except OSError:
        return f'文件不可读 {label}'
    if actual != expected:
        return f'文件校验不符 {label}'
    return None


def inspect_setup(model_root=ROOT / 'sv'):
    if sys.platform != 'win32' or sys.version_info[:2] != (3, 11) or struct.calcsize('P') != 8:
        return ['请使用 Windows 64 位和 Python 3.11 x64。']
    errors = []
    for module in ('tkinter', 'numpy', 'win32api', 'win32gui', 'PIL.ImageTk', 'sounddevice', 'sherpa_onnx'):
        try:
            importlib.import_module(module)
        except (ImportError, OSError, RuntimeError):
            errors.append(f'无法加载 {module}')
    for name, digest in MODEL_FILES.items():
        issue = check_file(model_root / name, digest, f'sv/{name}')
        if issue:
            errors.append(issue)
    issue = check_file(ROOT / 'sv/punct/terms.json.gz', LEXICON, 'sv/punct/terms.json.gz')
    if issue:
        errors.append(issue)
    return errors


if __name__ == '__main__':
    issues = inspect_setup()
    if issues:
        print(*issues, '请按照 README.md 准备对应版本的依赖和模型。', sep='\n')
        raise SystemExit(1)
    print('轻听的依赖、模型和基础词表检查通过。')

