# Job discovery desk

The desk finds jobs, ranks them against your résumé and tracks the opportunities you choose to pursue. Open **Application link** to take a posting to ChatGPT for help applying. After applying externally, set its status to **Applied** in the desk.

## macOS

The desk runs in your macOS login session on Apple Silicon or Intel. It needs Python 3.9 or newer. Scoring uses the authenticated Codex CLI. Indeed discovery also needs Node.js 18 or newer, the locked npm dependencies and Chrome, Chromium, Brave or Edge. Greenhouse and Workable searches run without a browser. macOS can read text-based PDFs using PDFKit.

For this checkout, install dependencies and activate the per-user services from Terminal.

```sh
cd /Users/simba/GitHub/trabajos-mcp
npm ci
codex login status
/Users/simba/GitHub/trabajos-mcp/start
```

Open **http://127.0.0.1:8740**. In **Search preferences**, select your résumé directory and filename, review your roles and sources, then choose **Run search** on the recommendations page. If Codex needs authentication, use `codex login` with your own account.

Activation installs three LaunchAgents under your user's Library/LaunchAgents directory. It preserves existing property lists, including edited schedules. The dashboard starts at login. **Run search** starts the same worker used by the calendar. The default Mac schedule is Monday through Friday at 09:00 local time. The dedicated discovery browser starts on demand when Indeed is enabled. Its profile is separate from your usual browser.

On this Mac the service logs are in `/Users/simba/Library/Logs/job-agent`. To inspect the installed calendar or run it immediately, use the commands below.

```sh
launchctl print "gui/$(id -u)/org.job-agent.search"
launchctl kickstart "gui/$(id -u)/org.job-agent.search"
```

To change the Mac schedule, edit **StartCalendarInterval** in `/Users/simba/Library/LaunchAgents/org.job-agent.search.plist`, then reload the agent with `launchctl bootout` and `launchctl bootstrap` in your GUI domain. Specify a nonstandard browser executable with `JOB_AGENT_BROWSER` before first activation. Agent definitions capture the selected Python and runtime paths during installation.

## Debian VM

The provisioned VM uses the existing systemd user services and `job-agent-search.timer`. Its default calendar is Monday through Friday at **09:00 America/Chicago**, with catch-up after a missed run. Existing timer overrides continue to apply. Run `/home/nala/job-agent/start` as the provisioned user to activate. From the desktop, `/home/nala/job-agent/bin/desktop-start` imports the XFCE display for Indeed. The board feeds and résumé comparison can run without XFCE. The optional host provisioning script at `/home/nala/job-agent/bin/install-host` is for Debian.

```sh
systemctl --user list-timers job-agent-search.timer
systemctl --user start --no-block job-agent-search.service
journalctl --user -u job-agent-search -u job-agent-dashboard -u job-agent-browser -n 50
```

The dashboard binds to loopback by default. Existing `JOB_AGENT_BIND` and `JOB_AGENT_ORIGIN` settings still apply. The dashboard has no login. Use the configured origin when accessing an existing private deployment.

## Discovery and scoring

- Set roles, geography, preferred levels, work arrangements, travel, relocation, employer and language priorities, salary, freshness and the senior-role threshold in **Search preferences**. Board entries use one `token = employer` per line. Defaults apply to new databases.
- Greenhouse and Workable use configured public employer boards. Indeed searches a results page per role with the configured location and date window. An unrecognized page pauses the search. Return to the dedicated browser, then choose **Resume Indeed** or **Check Indeed listing**. You can also import a public HTTPS posting and an optional direct application URL.
- Stable posting IDs, normalized URLs and cross-source employer/title/location matches identify duplicates. When an official board supplies a matching listing, the desk prefers its link. The application link uses a source-provided destination when available and otherwise opens the posting.
- A complete official board inventory can mark missing posting IDs expired and restore returning IDs. Failed requests, partial inventories and changes to the role or location filters do not establish expiry. Indeed checks up to eight active listings per completed search for explicit expiry, a past structured deadline or an original listing returning HTTP 404/410. Absence from search results is inconclusive. Check manually imported postings at the source and use **Mark expired** or **Mark available** on the detail page.
- Scoring supports text PDF, DOCX, TXT and Markdown up to 12 MB and 100,000 extracted characters. With several documents in one directory, specify a filename. Each search compares up to eight outstanding opportunities. **Compare résumé** runs an individual assessment.
- Comparison sends résumé text, the posting and scoring preferences to the configured Codex provider. Each required qualification weighs two points and each preferred one weighs one. Supported matches earn full credit and partial matches earn half. Missing or unverifiable résumé evidence earns zero. Posting evidence must be verifiable. Open a job to inspect the calculation, evidence, missing qualifications and preferences.
- The queue includes available **New** and **Interested** jobs. Discovered postings must still match the enabled sources, role and location filters. Manually imported jobs remain eligible. It ranks by ten-point fit bands, preferences and exact score. Senior roles below the configured threshold move to the lower-priority group. A score becomes stale when résumé content or scoring preferences change. The detail page labels a previous comparison until the worker reassesses the job.

## Tracking, exports and upgrades

**Tracking** includes every listing, including expired jobs. On any detail page, select **New**, **Interested**, **Applied**, **Interview**, **Rejected** or **Accepted**. Changes are reversible and recorded in the job's history. Opening a link, running a search or scoring a job leaves its tracking status intact.

**Export JSON** and **Export CSV** download the recommendation queue in dashboard order. Both contain status, application URL, score, justification, missing qualifications and per-requirement evidence. In CSV the evidence lists are JSON-encoded cells. Unscored jobs have an empty CSV score or a JSON null. Exports can contain résumé excerpts.

Storage uses the existing SQLite database. On this Mac its default path is `/Users/simba/.local/share/job-agent/jobs.sqlite3`. On the provisioned VM it is `/home/nala/.local/share/job-agent/jobs.sqlite3`. Set `JOB_AGENT_DATA` to use another directory. When moving from another computer, transfer a consistent SQLite backup and the résumé separately, and select the résumé's new location. A new Mac installation cannot automatically access a database on another host.

The first start adds tracking and availability fields in place. Legacy **Submitted** records become **Applied**. Selected jobs and unfinished form workflows become **Interested**. Other listings become **New**. Existing assessments, preferences, selections, form records and history are retained. Old form controls and MCP launchers have been retired. If a previous installation registered a global Playwright MCP server, inspect its command before removing that registration from your own Codex configuration.

## Verification

The Python workflow suite uses a disposable database, fixture feeds and a synthetic résumé. The browser smoke test opens a temporary discovery profile and intercepts listing pages locally. The macOS service test registers temporary launch agents, exercises the dashboard over loopback and unloads the agents afterward.

```sh
python3 /Users/simba/GitHub/trabajos-mcp/test/workflow.py
node /Users/simba/GitHub/trabajos-mcp/test/browser-smoke.mjs
python3 /Users/simba/GitHub/trabajos-mcp/test/macos-smoke.py
```
