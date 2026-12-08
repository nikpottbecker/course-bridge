First release of Course Bridge: Moodle in Home Assistant, strictly read-only.

## Integration (HACS)

- **Calendar** with all due dates and quiz closing times.
- **To-do list** of open assignments with due dates (read-only).
- **Sensors**: open assignments, next deadline, unread notifications, new materials.
- **Binary sensor** that is on while something is due within 24 hours, plus a **blueprint** for a reminder notification.
- **AI tools** for Assist and the Model Context Protocol Server: overview, courses, course content, new materials, search, assignments, deadlines, announcements, glossary, notifications and reading worksheets (PDF, Word, PowerPoint, Excel, OpenOffice, RTF).
- Login with username and password or with a token (SSO). Reauthentication and reconfiguration in the UI, diagnostics without credentials or personal data.
- English and German.

## App (with text recognition)

- MCP server with the same tools, plus text recognition for scans and photos (also HEIC) and a status page with help for every error.

## Read-only by design

Only 12 Moodle web service functions that read are allowed. Tested against real Moodle 4.1, 4.2, 4.3, 4.4, 4.5 and 5.0; after every test run, Moodle's log is checked for anything but reads.

Not affiliated with or endorsed by Moodle Pty Ltd.
