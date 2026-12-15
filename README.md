# Job Application Desk

Use this Debian VM to find jobs, compare them with your résumé, prepare applications in a visible Chromium window, and track submissions. You review the answers before the agent fills a form. **You make the final Submit click on the employer’s site.**

| What you want to open | Where to go on this VM |
| --- | --- |
| XFCE desktop and application browser | Connect your RDP client to `192.168.88.168:3389`. Select **Xorg** and sign in as `nala`. |
| Dashboard inside XFCE | Open **Applications → Office → Job Application Desk**, or visit `http://127.0.0.1:8740`. |
| Dashboard from your private network | Open `http://192.168.88.168:8740`. The dashboard has no login. Restrict TCP 8740 to your own device or private VPN. |
| Agent directory | `/home/nala/job-agent` |
| Default résumé directory | `/home/nala/job-agent/resumes/` |

## Start here on the configured VM

Playwright MCP registration and timer scheduling have been confirmed on this VM. The headed browser test reports its result in the terminal. If you already saw `PASS`, continue with the résumé and dashboard steps. **For daily use, open the dashboard.** Installation and activation are one-time tasks.

1. **Connect through RDP.** The dedicated Chromium window on the XFCE desktop is where you sign in, complete verification, and review the employer’s final form. You can use the dashboard from a separate device while keeping RDP open.
2. **Verify the browser once.** If you have not seen the success line below, run this command in an XFCE terminal.

   ```sh
   cd ~/job-agent
   bin/node-runtime test/browser-smoke.mjs
   ```

   Look for this final line.

   ```text
   PASS · headed MCP snapshot, field fill without submit, verification pause, profile persistence
   ```

   The test uses a temporary profile and a simulated application page. It tests the browser without contacting an employer. It can also run from SSH when it can reuse an open XFCE display. If it asks for a display, run the same command in the RDP desktop.
3. **Upload your résumé.** For example, run the following on the computer that holds your file. Replace `./resume.pdf` with its actual path.

   ```sh
   scp "./resume.pdf" nala@192.168.88.168:/home/nala/job-agent/resumes/
   ```

4. **Open the dashboard.** Choose **Search preferences**, confirm the résumé directory and search criteria, then select **Save preferences**. One supported file in the directory is selected automatically. If you keep several versions, enter the exact filename you want to use.
5. **Run your first search.** Open **Applications → Run search**. Refresh the queue and expand **Search status** to see each source’s result. Open one listing and choose **Compare résumé and prepare draft** to see the evidence behind its score.

For setup or repair, see [One-time setup](#one-time-setup). For a paused search or a missing browser, see [Troubleshooting](#troubleshooting).

## Configure your search

**Search preferences** controls the active configuration. Enter one item per line in list fields and click **Save preferences**. The JSON file in `config/preferences.json` supplies defaults when the database is first created. Later edits belong in the dashboard.

| Setting | Initial configuration |
| --- | --- |
| Target roles | Cybersecurity Analyst, Product Security Engineer, Firmware / Embedded Security Engineer, Vulnerability Researcher, Penetration Tester, Security Researcher, Network Security Engineer, Threat Researcher, Security Solutions Engineer, Cybersecurity Sales Engineer, Technical Security Consultant |
| Geography and work arrangements | Anywhere in the United States. Remote, hybrid, and on-site. Open to relocation and frequent travel. |
| Languages | Prioritize positions that require both Spanish and English. Your résumé supplies evidence of your own language skills. |
| Experience | Entry-level and intermediate. Senior positions receive lower priority below an editable **80/100** qualification fit. |
| Employers | Prioritize SpaceX/Starlink, cybersecurity vendors, technology companies, and security research organizations. |
| Freshness and salary | Prioritize postings published within **7 days**. The minimum annual salary field is blank. |
| Sources | Indeed, Greenhouse boards for SpaceX/Starlink and Cloudflare, and the Workable board for Trail of Bits. |

Employer priorities affect ranking. To search an additional employer’s supported board, add its board identifier under **Official Greenhouse boards** or **Official Workable boards**. Each line uses the format `token = employer`, for example `spacex = SpaceX / Starlink`. The token is the employer’s public board identifier. For other career portals, choose **Add listing**, paste the public HTTPS job URL, and enter the employer, title, location and full requirements.

Indeed searches the first results page for each configured role using the date window. Employer boards use available publication dates to prioritize recent listings. Unknown dates appear as **Unknown**. The worker matches stable posting IDs, normalized URLs and cross-source employer/title/location combinations to avoid duplicates. If you already applied outside the desk, open the listing, expand **Already applied to this role?**, and choose **Record previous submission**.

## Read a résumé comparison

The desk supports **text-based PDF, DOCX, TXT, and Markdown**. Use a text-readable copy for a scanned PDF. Files must be at most 12 MB and the extracted text must fit within 100,000 characters. If you change the selected résumé directory or filename, the desk clears pending assessments and form approvals. Recheck the new draft before filling.

The comparison sends the selected résumé text, job description and relevant preferences to the Codex provider using the VM’s authenticated account. Each assessment lists job requirements, matching résumé excerpts, missing or partial qualifications, and relevant certifications. The application draft uses excerpts from your résumé. Review the interpretation, especially equivalent experience, language proficiency and certification status.

Required qualifications carry two points of weight and preferred qualifications carry one. A supported match earns full credit, a partial match earns half, and a missing match earns zero. The final score is earned credit divided by available credit, scaled to **0–100**. A résumé citation the worker cannot find earns zero credit. An opportunity stays **Unscored** while it lacks a usable résumé or job description.

The queue uses ten-point fit bands and preference matches to order opportunities, with a lower-priority group for senior roles below your threshold. Each search run attempts up to eight outstanding comparisons. You can request an individual comparison from a listing at any time while it is listed or under résumé review.

## Prepare, approve, and submit an application

| Step | What to do |
| --- | --- |
| 1. Review the opportunity | Open the listing in **Pending**. Confirm the employer, location, full requirements, evidence, gaps and draft. Use **Edit job requirements** if the source description is incomplete. |
| 2. Open the employer’s form | Choose **Open in the application browser**. In the dedicated Chromium window, navigate to the form. If the portal opens a new tab, use **Choose a different application tab**, check its destination, then select **Use selected tab**. |
| 3. Sign in yourself | Enter passwords and MFA codes directly in Chromium. Complete CAPTCHA there. Keep credentials out of the dashboard, chat and application answer fields. After verification, choose **Inspect current form**. |
| 4. Review each page | Choose **Draft answers from résumé** or type your answers in the dashboard. Check the destination, each answer and the selected attachment. Choose **Approve and fill these answers** when ready. The portal may autosave answers immediately. |
| 5. Complete remaining fields | Handle custom controls, sensitive questions, signatures and attestations yourself. Advance pages in Chromium, then inspect the next page. If a fill is interrupted, check the actual values and inspect again before retrying. |
| 6. Submit once | On the employer’s final review screen, check the role, answers and documents. In the dashboard, check the review box and select **Approve final submission**. Return to the portal and click **Submit** yourself. |
| 7. Record the outcome | Wait for the portal’s confirmation, then click **Record confirmed submission** in the dashboard. Find the application under **Submitted**. If the outcome is unclear, check the employer’s application history before retrying. |

If a verification widget keeps automation paused after you solve it, complete the form in Chromium and use **Approve manual submission after verification**. The final portal click and receipt confirmation still belong to you.

## Scheduled searches and everyday commands

The user timer runs **Monday through Friday at 09:00 America/Chicago**. Its persistent setting catches up a missed run when the user manager is available again. Employer feeds can run without an open desktop. Indeed and interactive forms need the visible browser. Disconnecting RDP keeps the desktop session available under this VM’s XRDP configuration. Logging out ends the desktop.

Run the commands below **on the VM as `nala`**. The dashboard’s **Run search** button starts the same worker as the timer.

| Task | Command |
| --- | --- |
| See the next scheduled search | `systemctl --user list-timers job-agent-search.timer` |
| Start a search now | `systemctl --user start --no-block job-agent-search.service` |
| Pause scheduled searches | `systemctl --user disable --now job-agent-search.timer` |
| Resume scheduled searches | `systemctl --user enable --now job-agent-search.timer` |
| Check the dashboard, browser and timer | `systemctl --user status job-agent-dashboard.service job-agent-browser.service job-agent-search.timer` |
| Read the latest service logs | `journalctl --user -u job-agent-search -u job-agent-dashboard -u job-agent-browser -n 50 --no-pager` |

To change the schedule, run `systemctl --user edit job-agent-search.timer`. For example, to search weekdays at 08:30 Chicago time, use this override.

```ini
[Timer]
OnCalendar=
OnCalendar=Mon..Fri *-*-* 08:30:00 America/Chicago
```

The empty assignment clears the original schedule. Run `systemctl --user restart job-agent-search.timer` and check the next occurrence with `systemctl --user list-timers job-agent-search.timer`.

## One-time setup

These instructions apply to the provisioned Debian 13 VM, with the project in `/home/nala/job-agent`, the user units and XFCE launchers installed, and Node.js and Codex available to `nala`.

1. **Host packages and RDP.** The host setup has already been applied on this VM. For first-time setup or repair, run `/home/nala/job-agent/bin/install-host` from a **root console**. It installs Chromium and its sandbox helper, XFCE, XRDP and the Xorg backend, GNOME Keyring, and PDF text extraction. It applies the Chromium policy, configures XRDP TLS access, restarts XRDP and enables the user service manager at boot. Restarting XRDP can interrupt a remote connection. Compare the printed TLS certificate fingerprint with the one shown by your RDP client.
2. **Codex authentication.** As `nala`, run `codex login status`. If authentication is needed, run `codex login` and complete sign-in yourself. Portal sign-ins are separate and take place in the dedicated browser.
3. **Activate and test.** Run the launcher in an XFCE terminal as `nala`.

   ```sh
   cd ~/job-agent
   ./start
   ```

   On this VM, `cxx start` from the same directory runs the same file. The script runs `bin/activate` and then `bin/node-runtime test/browser-smoke.mjs`. Activation registers the protected MCP command, enables the dashboard and timer, and starts the browser when a display is available. **Added global MCP server 'playwright'** and a next timer date confirm registration and scheduling. The separate **PASS** line confirms the browser test. A failed browser test leaves the earlier activation in place.
4. **Inspect MCP if needed.** Run `codex mcp get playwright` and check for `/home/nala/job-agent/bin/mcp-readonly`. Restart an existing Codex session to load the registration. For a dedicated interactive session, run `~/job-agent/bin/job-codex`. Its browser tool exposes a guarded page snapshot. The dashboard handles form review and filling. Playwright MCP is pinned to `0.0.86` in the project lockfile.

### Dashboard network settings

The current LAN settings are stored in `~/.config/systemd/user/job-agent-dashboard.service.d/override.conf`.

```ini
[Service]
Environment=JOB_AGENT_BIND=0.0.0.0
Environment=JOB_AGENT_ORIGIN=http://192.168.88.168:8740
```

The bind address enables listening on all IPv4 interfaces. Open the **origin URL** in your browser. Anyone who can reach the dashboard can read résumé evidence and approve application actions. Use a private access path and restrict access to trusted devices. The application browser’s debugging port stays on loopback.

If the VM’s address changes, update the origin with `systemctl --user edit job-agent-dashboard.service`. Apply the change and check the listener on the VM.

```sh
systemctl --user daemon-reload
systemctl --user restart job-agent-dashboard.service
ss -ltn 'sport = :8740'
curl --fail --silent --show-error http://127.0.0.1:8740/ >/dev/null
```

For a loopback-only dashboard, set the bind address to `127.0.0.1` and the origin to `http://127.0.0.1:8740`, then restart the service. To reach that configuration from your computer, run `ssh -N -L 8740:127.0.0.1:8740 nala@192.168.88.168` and open `http://127.0.0.1:8740` on your computer.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| RDP accepts the password and immediately closes | Check whether `nala` already has XFCE open on the VM console. Save your work and choose **Log Out** in that local desktop. Once the desktop exits, reconnect by RDP using **Xorg**. An SSH shell can stay open. If the disconnect continues, check `~/.xsession-errors` and the XRDP session manager log for the latest attempt. |
| Browser test asks for an XFCE display | Sign in through RDP as `nala`, open a terminal in XFCE, and run `cd ~/job-agent && bin/node-runtime test/browser-smoke.mjs`. If the desktop is open but the application browser did not start, run `~/job-agent/bin/desktop-start` from that XFCE terminal. It imports the current display and Xauthority into the user service manager. |
| Dashboard is unreachable | On the VM, check `systemctl --user status job-agent-dashboard.service` and the listener with `ss -ltn 'sport = :8740'`. From your computer, test the specific port with `nmap -p 8740 192.168.88.168`. If the listener exists locally, check the private network path and firewall. |
| Dashboard returns HTTP 403 | Use the configured URL including scheme and port. After a service restart, reload the page before submitting a form. |
| Indeed search is paused | Resolve sign-in or verification in the existing search tab, then choose **Resume Indeed**. If you closed that tab, choose **Clear closed search tab** and run the search again. For a paused listing detail, open that listing and choose **Capture description from Indeed**. |
| No score or no draft | Check the résumé directory and filename, verify that the document contains selectable text, and confirm the full job description is present. If analysis fails, check `codex login status`, connectivity, and the application history on the listing. |
| A form changed or a fill was interrupted | Inspect the current portal page again and review the new fields. **Return to résumé review and clear form approval** lets you reopen the application if its tab was lost. |

## Storage and verification

| Data | Location |
| --- | --- |
| SQLite listings, preferences, approvals and application history | `~/.local/share/job-agent/jobs.sqlite3` |
| Persistent application browser profile and session cookies | `~/.local/share/job-agent/chromium/` |
| Résumé documents | `~/job-agent/resumes/` by default |
| User systemd units | `~/.config/systemd/user/job-agent-*` |
| XFCE startup | `~/.xsession` and `~/.config/autostart/job-agent.desktop` |
| Chromium managed policy | `/etc/chromium/policies/managed/job-agent.json` |

Keep the résumé, database backups and browser profile private. Chromium requests GNOME libsecret for key storage. The managed policy disables password saving and sync. Session cookies can keep an account signed in after a browser restart.

To verify the workflow and MCP registration protocol without using employer accounts, run the following from the project directory. The workflow test uses a temporary database and synthetic résumé. The protocol test checks tool discovery, rejection of click requests and the pause when the browser is unavailable.

```sh
cd ~/job-agent
python3 test/workflow.py
python3 test/protocol.py
```

For a live desktop check, use the headed browser test in [Start here](#start-here-on-the-configured-vm). A timer listed as scheduled confirms its next activation. **Search status** in the dashboard shows what actually happened for each source.

Implementation references include the [Codex MCP guide](https://developers.openai.com/codex/mcp/), [Playwright MCP documentation](https://github.com/microsoft/playwright-mcp), [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html), and [Workable public jobs API](https://workable.readme.io/reference/jobs-1).
