# Course Bridge app

The app runs a read-only MCP server for Moodle inside Home Assistant. Compared with the Course Bridge integration
it adds **text recognition (OCR)**: scans, rotated PDF pages, phone photos and HEIC pictures become readable text.

## Setup

1. Open the **Configuration** tab and enter the Moodle address (as in the browser, without `/login` or `/my`),
   your Moodle username and password. Save and start the app.
2. Open the app's **Web UI**. The status page shows whether the connection works and what to do if it does not.
3. In **Settings > Devices & services**, Home Assistant offers the discovered **Model Context Protocol** server.
   Add it, then allow your assistant (for example Claude) to use it.

### Login through another site (SSO)

If you log in to Moodle with a button like "Log in with …", username and password do not work. You need a token
instead. The status page shows a link and the steps. Paste the whole `moodlemobile://token=…` link into the
**Token** field. The token link is like a password: do not paste it anywhere else. Tokens expire after some
weeks depending on the school (Moodle default: 12 weeks); the status page then tells you to get a new one.

## Common messages

| Message | What to do |
|---|---|
| Wrong username or password | Check them by logging in to Moodle in a browser. Enter the right ones and save. With SSO: use a token. |
| No Moodle at this address / redirects | Copy the address from the browser, up to before `/my` or `/login`. |
| Web service not enabled | Only the school can change this (Moodle: "Mobile app" / web services). |
| Maintenance / server error | Try again later. No restart needed. |
| Token invalid or expired | Get a new token on the status page. |

## Security

- After a failed login the app never tries again by itself, not even after a restart, so that your account is not
  locked. Only when you change username or password.
- Password and token never appear in the log or in error messages. The AI never sees them.
- The app only connects to the Moodle address you entered. Links to other sites are shown, never fetched.

The status page and the tool answers of the app are in English. The AI answers in your language anyway. The tools have the same names as in the integration (`moodle_overview`, `moodle_read_file`, …).
