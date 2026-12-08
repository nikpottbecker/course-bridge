# Security policy

Please report security problems **privately** through GitHub's
[private vulnerability reporting](https://github.com/nikpottbecker/course-bridge/security/advisories/new),
not in a public issue.

Course Bridge is read-only by design: it can only call the Moodle web service functions listed in
`ALLOWED` in `custom_components/course_bridge/moodle.py`. A way to make it change anything in Moodle,
or to reach a function outside that list, counts as a security problem.
