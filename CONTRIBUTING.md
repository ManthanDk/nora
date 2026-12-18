# Contributing to Ember

Thank you for being here. Ember is early and rough, so every bit of help counts: a bug fix, a typo, a test on your own PC, or an idea. **Beginners are very welcome**, you do not need to know everything to help.

## Set up and run
Follow "Install and run from source" in the [README](README.md). If any step fails for you, that is a useful bug report. Please open an issue.

## Pick something to work on
1. Open the [issues](https://github.com/ManthanDk/ember/issues) and look for `good first issue` or `help wanted`.
2. Comment on the one you want ("I'll take this") so we do not do the same work twice.
3. Not sure where to start? Ask in the issue. No question is too small.

## Send a pull request
1. Fork the repo and create a branch (`git checkout -b fix-settings-scroll`).
2. Make your change. Keep it small and focused.
3. Test it. For the parts that do not touch the screen there are tests in the Freefall checkout (`pytest`). For anything else, tell us in the PR what you tried.
4. Open a pull request and say what you changed and why. It is fine if it is not perfect.

## Ground rules
- Local first and private: no cloud services by default, no telemetry, no personal data in code, tests or screenshots.
- **Never test messaging on someone else's chat.** Test only with your own account, or a person who has agreed.
- Do not commit models, installers, `.env` files or API keys.
- Be kind. Everyone here is learning.

The `glide/` folder is the Ember app. Changes to Freefall itself are kept as a patch in `freefall-changes.patch`.
