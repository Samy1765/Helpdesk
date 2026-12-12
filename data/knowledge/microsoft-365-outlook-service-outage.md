---
title: Microsoft 365 and Outlook cloud service outage or downtime
category: Email
doc_type: runbook
owner: Email & Collaboration Team
last_reviewed: 2026-11-27
applies_to: Outlook desktop, Outlook on the web, Exchange Online, Microsoft 365
---

# Microsoft 365 and Outlook cloud service outage or downtime

When Microsoft 365 or Exchange Online has a regional or global service disruption, Outlook desktop and webmail fail simultaneously across multiple users even though internet access works normally.

## Symptoms
- Outlook shows "Disconnected", "Trying to connect", or fails with HTTP 500 / 503 errors.
- Outlook on the web (outlook.office.com) fails to load mailboxes or times out.
- Multiple colleagues or online status reports indicate Microsoft 365 / Outlook is experiencing an outage.

## Resolution
1. Do not uninstall Microsoft Office, delete your Outlook profile, or remove cached OST files during a suspected cloud outage — local changes will not restore a down cloud service.
2. Test whether Outlook on the web opens in a browser and check the Incidents page in this portal for active internal or external service notices.
3. If Microsoft 365 recovered within the last 24 hours and Outlook still shows stale errors, close Outlook completely, wait 30 seconds, and reopen it once to refresh the sign-in token.
4. Use Microsoft Teams or mobile email temporarily if only desktop Outlook is affected, and monitor IT updates on your ticket.

## Escalation criteria
Escalate to the Email & Collaboration Team when:
- Online status or multiple employee reports point to a Microsoft 365 / Exchange Online service disruption.
- Outlook remains unable to reconnect more than 2 hours after Microsoft reports the service restored.
