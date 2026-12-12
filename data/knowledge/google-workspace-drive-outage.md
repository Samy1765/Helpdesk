---
title: Google Workspace, Gmail or Drive external service disruption
category: Software
doc_type: guide
owner: Software Support
last_reviewed: 2026-11-27
applies_to: Google Workspace, Gmail, Google Drive, Google Meet, Google Calendar
---

# Google Workspace, Gmail or Drive external service disruption

If Google Workspace services return 5xx server errors or fail to load files across devices, check the Google Workspace status dashboard and recent outage reports before troubleshooting your browser.

## Symptoms
- Gmail, Google Drive, or Google Docs fail with temporary 500/502/503 errors.
- Shared Drive files refuse to sync or open across multiple team members.
- The Google Workspace Status Dashboard lists an active or recently resolved incident.

## Resolution
1. Check the External Cloud Services panel on the Incidents page to see if Google Workspace has an active incident.
2. Open the affected file in an incognito/private browser window to rule out a stale browser extension or cookie.
3. Enable Drive offline access only after the service stabilizes; avoid repeatedly signing out and clearing browser data while a vendor incident is active.

## Escalation criteria
Escalate to Software Support when:
- An active Google Workspace incident affects your department's workflow and requires an interim workaround.
- Files remain inaccessible after the vendor status dashboard returns to green.
