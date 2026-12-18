# Ember

**A voice and screen agent for Windows.** Say "Hey Ember", tell her what to do, and she opens apps, types, scrolls, draws and messages for you. She runs on your own PC, with local models (Qwen 3 as the brain), and nothing leaves your machine.

> Built on [**Freefall**](https://github.com/walidboulanouar/freefall) by Walid Boulanouar and the Freefall contributors (MIT), an open-source voice-and-screen agent for macOS. Ember is a Windows version of that idea. Thank you to the Freefall team, this project exists because of your work.

## Early stage: help wanted

**Ember is at the very start.** She hears you, thinks, and does the quick things well, but she does **not finish open-ended tasks yet**, and a lot of her is rough. I'd love collaborators. If you want to contribute, fix a bug, try it on your own PC, or just share ideas, you are very welcome, and beginners too.

- Good places to start: [open issues](https://github.com/ManthanDk/ember/issues) (look for `good first issue`)
- How to get involved: [CONTRIBUTING.md](CONTRIBUTING.md)

> **Demo GIF coming soon.**
<!-- TODO: record a short screen capture of "Hey Ember, open Paint and draw a house" and replace the placeholder above. -->

## Current status

| Works today | Does not work yet |
|---|---|
| Hears you (local Parakeet speech-to-text) and answers out loud (local Kokoro voice) | Open-ended tasks that need her to look at the screen and decide ("find the settings and change X") often take 30+ s and then say they did not finish |
| Instant commands, no model: open apps and websites, search a site, scroll, press keys, type | She speaks only short ready-made lines for task results; the model's own words are spoken only in chat |
| Messages on WhatsApp Web and Instagram, to an exact chat name from your chats list | She is slow and heavy on a laptop while the model is loaded |
| Draws simple shapes in Paint | Only tested on one laptop |

Honest summary: **she hears and thinks, and finishes the quick tasks, but not the hard ones.**

## What you need
- Windows 10 or 11, 16 GB RAM recommended, an NVIDIA GPU helps (tested on an RTX 4050)
- Python 3.12 or 3.13
- [Rust](https://rustup.rs) (to build the small Windows client)
- [Ollama](https://ollama.com/download) for the Qwen 3 brain (about 3 GB)
- About 3 GB of disk for the models

## Set up Qwen 3 (the brain)
1. Install [Ollama](https://ollama.com/download).
2. Run `build-tools\setup-planner.cmd`. It runs two commands: `ollama pull qwen3-vl:4b-instruct`, then `ollama create glide-qwen -f Modelfile.glide` (same model, with a smaller context window so it fits a laptop GPU).

## Install and run from source
These steps match the code, but I have only run them on my own PC, so please open an issue if one fails.

```powershell
git clone https://github.com/ManthanDk/ember
cd ember
git clone https://github.com/walidboulanouar/freefall
cd freefall
git checkout 8fc22dd0255aebf05d1aa777dd2920ebdcdd472a
git apply ..\freefall-changes.patch
py -3.12 -m venv .venv
.venv\Scripts\pip install -e ".[voice,local-stt]" kokoro-onnx soundfile uiautomation pywebview pillow comtypes
cd clients
cargo build --release -p freefall-windows
cd ..\..
glide\start-ember.bat
```

- **Her voice:** download `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) project and put them in a folder named `kokoro-model` next to `glide` (so `ember\kokoro-model\`).
- **Her ears:** the Parakeet speech model downloads by itself the first time, from Hugging Face (about 650 MB).
- Say "Hey Ember". To stop her at any time: press Esc twice, say "stop Ember", or press Ctrl+Alt+Q to quit.

## Safety and privacy
- Local first: speech, voice and the brain run on your PC. No cloud, no telemetry.
- She asks before closing apps. She never presses Send on a message unless the exact chat name matches; with no match or two similar names, she types nothing and asks you.
- Tests must never message real people other than yourself.

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md). Beginners are welcome.

## License
MIT. Freefall's copyright notice is kept in [LICENSE](LICENSE), with Ember's changes added below it.
