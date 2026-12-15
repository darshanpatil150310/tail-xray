# Cleanup (borrowed laptop)

Delete these to put the laptop back the way it was. First push the code somewhere safe, such as a git remote.

1. This project folder: `C:\Users\asus\techfest-iitb-algo-trading-challenge`
2. Claude Code's per-project data for this folder: `C:\Users\asus\.claude\projects\C--Users-asus-techfest-iitb-algo-trading-challenge` (if it exists)
3. **Python 3.12.10**, installed for this user by winget on 15 Dec 2026 (`C:\Users\asus\AppData\Local\Programs\Python\Python312`). Uninstall it with:
   `winget uninstall --id Python.Python.3.12`
4. **Git 2.56.1**, installed by winget on 15 Dec 2026. It went in **system-wide** (`C:\Program Files\Git`), even though a per-user install was requested. Uninstall it with:
   `winget uninstall --id Git.Git`
5. The pip cache, if you want it gone: `C:\Users\asus\AppData\Local\pip\cache`
6. **Default browser** was changed from Microsoft Edge to Google Chrome on 15 Dec 2026 (Settings > Apps > Default apps). Set it back to Edge there if the owner wants.
7. **Saved GitHub sign-in** from Git Credential Manager: remove it in Windows Credential Manager (Windows Credentials > `git:https://github.com`).
8. Anything else that gets added later goes in this list. Keep it up to date.

Not created by this setup (the user installed it separately): the Claude Code skills pack.
