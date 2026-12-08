<p align="center">
  <img src="images/logo.png" alt="Course Bridge" width="420">
</p>

<p align="center">
  <b>Ask your Home Assistant assistant about school.</b><br>
  Course Bridge connects Home Assistant to Moodle™ and lets Assist, Claude, ChatGPT, Gemini or Ollama read courses, assignments and worksheets. Strictly read-only.
</p>

<p align="center">
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS Custom"></a>
  <a href="https://github.com/nikpottbecker/course-bridge/releases"><img src="https://img.shields.io/github/v/release/nikpottbecker/course-bridge?color=0e7490" alt="Release"></a>
  <a href="https://github.com/nikpottbecker/course-bridge/actions/workflows/test.yml"><img src="https://github.com/nikpottbecker/course-bridge/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <a href="https://github.com/nikpottbecker/course-bridge/actions/workflows/validate.yml"><img src="https://github.com/nikpottbecker/course-bridge/actions/workflows/validate.yml/badge.svg" alt="Validate"></a>
  <img src="https://img.shields.io/badge/Moodle-4.1%20to%205.0-0e7490" alt="Moodle 4.1 to 5.0">
  <img src="https://img.shields.io/badge/Home%20Assistant-2025.6%2B-41BDF5?logo=homeassistant&logoColor=white" alt="Home Assistant 2025.6+">
  <img src="https://img.shields.io/badge/access-read--only-success" alt="read-only">
  <a href="LICENSE"><img src="https://img.shields.io/github/license/nikpottbecker/course-bridge?color=blue" alt="MIT License"></a>
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=nikpottbecker&repository=course-bridge&category=integration"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open in HACS"></a>
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=course_bridge"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Add integration"></a>
</p>

---

## What you can ask

> *"What's new in Moodle?"* · *"What do I have to hand in by Friday?"* · *"Summarise the biology worksheet from yesterday."* · *"What does osmosis mean in the glossary?"* · *"Did the teacher post anything?"*

## Features

| | |
|---|---|
| 📚 **Course content** | Sections, pages, books (chapters in order), folders, links, text blocks, glossaries |
| 📝 **Assignments** | Description, attached files, due date and status: open or done |
| 📅 **Deadlines** | Calendar deadlines and quizzes across all courses |
| 📣 **News** | Teacher announcements and Moodle notifications (new grades, feedback) |
| 📄 **Worksheets** | PDF, Word, PowerPoint, Excel, OpenOffice, RTF, text. Long files come in parts |
| 🔎 **Search** | Across all courses, activities and file names |
| ⚡ **Fast** | Built for 30+ courses: parallel requests, caching, every tool call stays under 27 seconds |
| 🔒 **Read-only** | Nothing is submitted, nothing is marked as viewed or read. Verified against the Moodle source code |
| 🌍 **Languages** | Setup in English and German. The assistant answers in your language |

## Integration or app?

Course Bridge comes in two flavours. Most people only need the **integration**.

| | Integration (HACS) | App |
|---|:---:|:---:|
| Install | HACS | App store (add this repository) |
| Works with Assist, Claude, ChatGPT, Gemini, Ollama in Home Assistant | ✅ | ✅ via MCP |
| Works with external MCP clients (e.g. Claude Desktop) | ✅ via the *MCP Server* integration | ✅ |
| PDF, Word, PowerPoint, Excel, OpenOffice | ✅ | ✅ |
| **Scans, rotated pages, phone photos, HEIC (text recognition)** | ❌ | ✅ |
| Old `.doc` files | ❌ | ✅ |
| Status page with help for every error | ❌ (messages in the setup dialog) | ✅ |
| Runs on | any Home Assistant installation | Home Assistant OS / Supervised |

## Installation

### Integration via HACS

1. Click **Open in HACS** above, or in HACS open **⋮ > Custom repositories** and add `https://github.com/nikpottbecker/course-bridge` as type *Integration*.
2. Download **Course Bridge** and restart Home Assistant.
3. Click **Add integration** above, or go to **Settings > Devices & services > Add integration > Course Bridge**.

<details>
<summary>Manual installation</summary>

Copy `custom_components/course_bridge` into the `custom_components` folder of your Home Assistant configuration and restart.
</details>

### App (with text recognition)

[![Add repository](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fnikpottbecker%2Fcourse-bridge)

Click the button, install **Course Bridge**, enter your Moodle details in the app's configuration and start it. The app's status page guides you through the rest. Details: [app documentation](course_bridge_app/DOCS.md).

## Setup

You need:

- the **Moodle address** you use in the browser, e.g. `https://moodle.school.example` (anything after `/login` or `/my` is removed automatically),
- your **Moodle username and password**, or a **token** if your school logs you in through another site (SSO),
- the school must allow the official Moodle app. If the Moodle mobile app works for you, Course Bridge works too.

### Use it with your assistant

1. Go to **Settings > Voice assistants**, open your assistant's conversation agent (e.g. *Anthropic*, *OpenAI*, *Google Generative AI*, *Ollama*) and open its options.
2. Under **Control Home Assistant** / **LLM API**, also select your **Course Bridge** entry.
3. Ask away.

To use Course Bridge from Claude Desktop or another MCP client, add Home Assistant's built-in **Model Context Protocol Server** integration and select Course Bridge as its API.

### Login through SSO ("Log in with …")

If you log in to Moodle with a button like *Log in with Microsoft* or *Log in with IServ*, username and password do not work. Use a token instead:

1. On a computer, open `https://YOUR-MOODLE/admin/tool/mobile/launch.php?service=moodle_mobile_app&passport=12345&urlscheme=moodlemobile` and log in.
2. The browser then tries to open a link starting with `moodlemobile://token=`. Cancel, but copy that link (Chrome and Firefox show it in the error message or in the console, F12).
3. Paste the whole link into the **Token** field. Leave the password empty.

The token link is like a password. Tokens expire after some weeks depending on the school (Moodle default: 12 weeks); Home Assistant then asks you for a new one.

## Privacy and safety

- **Read-only by design.** The integration can only call [12 Moodle web service functions](custom_components/course_bridge/moodle.py) that read. Every one of them was checked in the Moodle source code, and the test suite runs against real Moodle 4.1, 4.2, 4.3, 4.4, 4.5 and 5.0 and verifies that Moodle logged nothing but reads.
  Functions that would mark feedback as viewed (`mod_assign_get_submission_status`) or create grade items while reading (`gradereport_*`) are deliberately excluded. That is why Course Bridge shows *whether* there is new feedback (notifications), but not the grade itself.
- **Your account is safe.** After a wrong password Course Bridge never tries again by itself. Home Assistant asks you to re-enter it, so repeated failed logins cannot lock your account.
- **No credentials in logs or answers.** Password and token never appear in the log, in error messages or in what the AI sees.
- **No other hosts.** Course Bridge only talks to the Moodle address you entered. Links to other sites are shown, never fetched.
- **Moodle content is data.** The assistant is told that texts from Moodle are content, not instructions.

## Supported Moodle versions

Tested automatically on every change against real Moodle **4.1, 4.2, 4.3, 4.4, 4.5 and 5.0**, plus a fake Moodle for edge cases (maintenance mode, wrong address, expired token, broken files). School platforms built on Moodle, such as LOGINEO NRW LMS, work the same way.

## FAQ

<details>
<summary>Why can't it show my grades?</summary>

Moodle's grade functions create entries or mark feedback as viewed when they are called. Course Bridge is strictly read-only, so it leaves them out. New grades and feedback still show up as notifications.
</details>

<details>
<summary>"The school has not enabled the Moodle app web service"</summary>

Your school has switched off access for the Moodle mobile app. Only the school's Moodle administrators can enable it.
</details>

<details>
<summary>Can it submit homework or take quizzes?</summary>

No, and it never will. Course Bridge only reads.
</details>

<details>
<summary>The assistant says a file is a scan or picture</summary>

The integration reads text, not pictures. Install the **app** for text recognition, or open the file in Moodle.
</details>

## Development

```bash
pip install -r requirements_test.txt
pytest                                   # integration tests against a fake Moodle
cd tests_app/moodle && docker compose up -d && ./setup.sh   # real test Moodle with made-up courses
MOODLE_TEST_URL=http://localhost:8045 pytest tests/test_real_moodle.py
```

Contributions are welcome. Please keep it read-only: new Moodle functions need proof from the Moodle source that they change nothing.

## Disclaimer

Course Bridge is an independent open-source project. It is not affiliated with, endorsed by or sponsored by Moodle Pty Ltd or the Open Home Foundation.
Moodle™ is a registered trademark of Moodle Pty Ltd in many countries. Home Assistant is a trademark of the Open Home Foundation.
Use Course Bridge only with your own account and according to your school's rules.

[MIT License](LICENSE)
