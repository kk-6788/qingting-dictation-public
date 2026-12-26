# 轻听 · Windows 离线语音输入

把光标放到输入框，按一次右 Alt 开始说话，再按一次结束。可以直接回填，也可以先在浮窗改字。轻听不会替你按回车发送。

![轻听听写浮窗](docs/preview.png)

## 开始使用

这是 Windows 64 位源码版。需要 Python 3.11 x64，安装时保留 Tk 支持。三个模型由使用者另行准备，依赖和模型备好后，日常识别可以离线完成。

1. [下载源码](https://github.com/kk-6788/qingting-dictation-public/archive/refs/heads/main.zip)，解压到有写入权限的文件夹。
2. 在该文件夹打开 PowerShell，运行下面两行，创建独立的 Python 环境。
3. 按下表放好模型，再双击 `start.cmd`。启动器会检查依赖、模型文件和通用词表。首次试用建议先在记事本开启「先校对」。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 模型放在哪里

把下载的文件放入已有的 `sv` 文件夹。压缩包请先解压，缺少的子文件夹可以自行新建。三个同名的模型文件要分别存放。

| 用途与来源 | 要放入的文件 |
| --- | --- |
| [SenseVoice 中英听写](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/tree/main) | `sv/model.int8.onnx` 和 `sv/tokens.txt` |
| [Zipformer 流式中文](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-streaming-zipformer-small-ctc-zh-int8-2025-04-01.tar.bz2) | `sv/stream/model.int8.onnx` 和 `sv/stream/tokens.txt` |
| [CT-Transformer 标点](https://github.com/k2-fsa/sherpa-onnx/releases/download/punctuation-models/sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12-int8.tar.bz2) | `sv/punct/model.int8.onnx` |

`tokens.txt` 是语音模型的字符表。请选择表中对应版本的量化模型，模型用途和许可见各自发布页。原始模型与运行库均未随仓库分发。若校验不符，请检查压缩包版本、是否多套了一层目录，以及是否误下了网页。

## 听写和隐私

- 托盘菜单可开启「先校对」，也可关闭词语记忆。按 Esc 取消当前编辑。详见[使用说明](使用说明.txt)。
- 本地词典和学习记录保存在 `词典.txt`、`轻听记忆.json`。它们可能含有你说过的名称和纠错内容，默认已排除在版本控制之外。不要上传或分享使用后的整个目录。
- 建议避开密码框、终端或高权限应用。焦点变化时请核对输入位置。开启兼容粘贴会把文字放到系统剪贴板。
- 通用词表由 [pypinyin](https://github.com/mozillazg/python-pinyin) 和 [结巴词典](https://github.com/fxsjy/jieba) 生成。保留了 [pypinyin 许可](sv/punct/pypinyin-license.txt) 和 [结巴许可](sv/punct/jieba-license.txt)。

## 本地检查

```powershell
.\.venv\Scripts\python.exe -X utf8 check_setup.py
.\.venv\Scripts\python.exe -X utf8 -m unittest -v test_dictation
```

这两项检查不采集麦克风。实际识别效果会受到输入设备、噪声和目标应用的影响。
