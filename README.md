# Ember

A voice-controlled Windows assistant. Say "Hey Ember", then tell her what to do: open apps, search, type, scroll, or just chat.
Built on top of [Freefall](https://github.com/walidboulanouar/freefall) (MIT) by Walid Boulanouar. Presented by Manthan DK.

## What she does
- **Fast commands with no model:** open any app or desktop icon, open websites and GitHub pages, search a site, scroll, press keys, type into a search bar. Most take under a second.
- **Chat:** ask her anything; she answers out loud and keeps listening. She can also describe what is on your screen.
- **Hard tasks:** use your own Claude API key (optional) or an offline model you download from her settings.
- **Messaging:** "message Rahul on Instagram: I will be late" (also WhatsApp Web). She reads your own chats list, never a search box, and sends only to a chat whose name matches exactly. If there is no match or two similar names, she types nothing and asks.
- **Drawing:** "open Paint and draw a house" (circle, square, triangle, star, heart, smiley, flower...).
- **Safety:** she asks before closing apps, deleting or paying. Say "stop Ember" (or press Esc twice) to stop at any time.
- **Privacy:** voice recognition (Parakeet) and her voice (Kokoro) run on your PC. Nothing is sent anywhere unless you connect Claude. Your key stays on your PC, encrypted.
- **AI link (off by default):** in settings you can let another AI assistant send her tasks over a local, secret-code-protected link.

## Install
Download `Ember-Setup.exe` from the Releases page and run it (no admin rights needed).
Needs Windows 10/11, about 3 GB of disk, 8 GB RAM. Only tested on one laptop (RTX 4050, 16 GB RAM).

## Honest limits (and where you can help)
This started as one person's weekend-and-nights project on one laptop, so a lot is rough. These are the open problems, roughly in order of how much they would help:
- **Slow on open-ended screen tasks.** Anything that needs the small local vision model (`qwen3-vl:4b`) to look at the screen takes 30+ s or fails. A faster planner, or more native Windows (UI Automation) shortcuts like the ones in `glide/ember_chat.py` and `ember_uia.py`, would help most.
- **Her voice is slow on CPU.** Kokoro makes speech at about 0.6x real time on a laptop CPU. A GPU build (DirectML/CUDA) or a faster voice would remove the pause between sentences.
- **Wake word.** The speech model sometimes writes "Ember" as "member" or "remember"; `wake_split` in `ember_web.py` handles the common cases. More accents and real-microphone tests wanted. The word can be changed in Settings.
- **Barge-in** (talk over her) is built but unproven on real hardware, so it is off by default.
- **Messaging** covers WhatsApp Web and Instagram only, in the browser, and the chat search takes 15-40 s on long chat lists. Other apps, and a quicker list reader, are welcome.
- **Only tested on one laptop** (RTX 4050, 16 GB RAM, Windows 11). Please try it on yours and open an issue.
- No automated end-to-end tests for the UI Automation flows yet.

## Contributing
Pull requests are very welcome, small ones too. Good first tasks: more drawable shapes, more websites in `_SITES`, wake-word test clips, translations of her spoken lines. Please keep it local-first and private: no cloud services by default, no telemetry, no personal data in tests, and never test messaging against someone else's chat.

## Build from source
`glide/` is the app, `build-tools/` builds the installer, `freefall-changes.patch` holds the changes made to Freefall (MIT).
Apply the patch to a Freefall checkout (`git apply freefall-changes.patch`), then run `python glide/ember_web.py`.
The offline voice (Kokoro) and speech (Parakeet) models are downloaded separately and are not part of this repo.
