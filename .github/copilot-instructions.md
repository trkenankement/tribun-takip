# Tribün Takip repository instructions

- Preserve the nine public calendar URLs, event UIDs and revision semantics. Never reset existing calendar history without a migration.
- Use offline public-data fixtures for tests; do not include unrelated private calendars, credentials or personal information.
- Keep Turkish documentation accurate and concise. Preserve source references and licenses.
- Long-lived branches are main and dev. Review code changes through pull requests; the scheduled calendar workflow alone may update generated docs on main.
- Release tags use YYYY.NN without a v prefix. A calendar data refresh is not a software release. Keep release and calendar publishing jobs separate and least-privileged.
