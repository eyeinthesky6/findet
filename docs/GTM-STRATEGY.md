# FinDet Go-To-Market and Distribution Plan

**Product** FinDet, an India-first financial detective for founders, finance teams and chartered accountants.

**Positioning** Follow the money. Find what doesn’t add up. Run reconciliation and financial control checks on approved records, show the source rows behind each finding, and save a case you can pick up again.

**Distribution proposal** Ship one versioned [Agent Skills](https://agentskills.io/specification) package. Start by validating it in Codex and Claude Code with the existing Python checks running locally. Add host-specific listings after validating the install and update path. Consider hosted MCP when there is a specific tool a launch customer needs to run remotely.

## 1. Launch focus

Start with vendor-bill duplicates, purchase-register versus GSTR-2B reconciliation, and bank-to-book matching. These are recurring jobs with concrete follow-up decisions and familiar exports from Indian finance teams. Lead with one exercise a user can complete on sample data. Offer a scoped review when the user has a real question and can supply the relevant records.

The current release evidence covers six scripted synthetic cases, with 39 of 39 planted patterns found and no false positives across 21 lookalike and scope controls. Separate format pilots cover selected Indian bank, Tally and GST exports. Those results support claims about the tested cases and formats. Finding rates on new companies, response times on unfamiliar data, and hands-off investigation across live apps still need measurement. [Evaluation results](EVALUATION-RESULTS.md) · [India format pilots](REAL-WORLD-PILOT-AND-LESSONS.md)

## 2. Who to reach

| Audience | Job to be done | First offer |
| --- | --- | --- |
| Fractional CFOs and outsourced controllers | Run the same intake checks across clients and give founders leads they can act on. | A repeatable sample diagnostic and a reviewed report that shows its source rows and outstanding evidence. |
| Founders and finance leads | Find duplicate bills, unresolved settlements and GST reconciliation differences before deciding what to investigate. | A self-serve synthetic exercise, followed by a run on an approved export. |
| CA and internal audit teams | Screen supplied records, document exceptions and prioritize testing. | A walkthrough of a purchase-register and GSTR-2B case with its evidence trail and scope limits. |

Start outreach with fractional CFOs and CAs who can give workflow feedback and reuse the same check across clients. Use founder-facing demos and articles to make the self-serve route discoverable. Reach out to ICAI study circles, founder communities and incubators for educational sessions. Advertise CPE credit or a partnership after confirmation from the organizer.

## 3. What to promise

- **Evidence-backed leads.** Show the check, amount, currency, cited records and open evidence gaps. A duplicate invoice is a reason to check settlement. A payment record or other independent evidence can establish whether money moved.
- **Local execution.** The Python checks and saved case run on the host. The agent may send inspected excerpts to the configured model provider. Explain that behavior before using company records. [Privacy and case storage](../README.md#where-case-files-live)
- **Read-only collection through the host.** Use the host’s authorized connectors and plugins for the records in scope. If the connector is unavailable, ask for the named export or request scoped computer use after the user signs in. Keep the case, downloads, work in progress and reports inside the user-selected or host-authorized workspace. [Evidence collection](../playbooks/connected-evidence-and-public-research.md) · [Workspace rules](../SKILL.md#workspace-and-saved-files)
- **Screening and follow-up.** Describe statutory findings as items for practitioner review. Describe the evidence and the control failure observed, and avoid assigning intent. Use the supplied period, evidence coverage and check list when describing how much was screened. [Capability coverage and limits](CODEBASE-MATH-LOGIC-AUDIT.md#capability-coverage-and-limits)

## 4. Distribution and updates

| Route | Status and role | How users get updates |
| --- | --- | --- |
| Repository copy installer | Available with repository access. The README documents Codex and Claude Code targets and Python 3.11 or 3.13. | Pull the approved source revision and rerun the copy installer. [Current setup](../README.md#1-install-once) |
| Versioned Agent Skills package on GitHub | Proposed primary route. Keep a release-only package source with its own access settings and versioned releases. Target Codex and Claude Code first. Use the Vercel `skills` CLI as a cross-host installer where Node.js is available. The standard defines the package and each host still needs to support its execution and permissions. | Publish tagged revisions with Python requirements and a documented rollback target. Call out changes to calculations, statutory rules and supported formats in the changelog. Verify `npx skills check` and `npx skills update findet` against the release source. [Agent Skills specification](https://agentskills.io/specification) · [Installer commands](https://github.com/vercel-labs/skills/blob/main/docs/commands.md) |
| Versioned release archive | Proposed manual and offline alternative built from the same package files. | Download the next versioned archive, verify its checksum and replace the installed copy as documented. The case stays in its own workspace. [GitHub Releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases) |
| Host plugin listings | Follow-on for easier discovery and installation. Reuse the same validated package in a thin wrapper. A desktop-only listing is a possible OpenAI route for local execution. A Claude Code plugin marketplace is another option. | Publish the corresponding plugin version through each platform’s release process. Test its update behavior with a real client. [OpenAI desktop-only plugins](https://developers.openai.com/plugins/deploy/desktop-only) · [Claude Code plugin distribution](https://code.claude.com/docs/en/plugins/publish) |

### Release package and acceptance

1. Stage `findet/SKILL.md`, the Python runtime, the required playbooks and references, and the minimum user docs and dependency files from one source revision. Build from an explicit allowlist. The current copy installer copies the full `docs/` directory. Keep commercial plans, development-only materials and case data out of the release bundle. Check every relative link users or the agent need in the staged package. [Current installer](../scripts/install_skill.py)
2. Decide the release audience, license and commercial terms before opening access. A broadly accessible package can have a different visibility from the engineering repository. Private source installs require the recipient’s repository access.
3. Install the staged artifact on clean Codex and Claude Code setups. Confirm the skill appears in the host, an operator can invoke it, and it works from a case folder outside the repository. Run the [two-row sample](../README.md#2-try-it-with-sample-data) and expect one duplicate invoice finding for INR 1,000 citing rows 2 and 3. Verify the original evidence hash stays unchanged and the generated case report passes review.
4. Test a release update and rollback from tagged artifacts on both hosts. Open the existing case after each operation and verify the case files, findings and profile settings are intact. Record the exact versions, hosts, commands and outcomes. Test the manual archive separately if offering it.

The existing first-run check covers an authenticated clone and a copied local CLI install. Native host invocation, updates and rollback from the planned release channel still need end-to-end verification. [First-run launch check](EVALUATION-RESULTS.md#7-first-run-launch-check)

### Optional hosted MCP

Use MCP when there is a specific remote job to support, such as running one check from a client without a local Python executor or querying versioned public rules. It would expose selected tools over Streamable HTTP. Skill instructions, their distribution and ordinary local case storage follow the release routes above. FinDet continues to use the host’s approved connectors to access business systems. [MCP transport](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports)

| Hosting option | Fit |
| --- | --- |
| Google Cloud Run | First option for an existing Python check in a container. Google provides a remote MCP deployment walkthrough. [Cloud Run MCP](https://docs.cloud.google.com/run/docs/tutorials/deploy-remote-mcp-server) |
| Cloudflare Workers and Containers | Consider when Cloudflare is already the deployment platform. Use the container path when the selected Python check needs dependencies beyond the Worker runtime. [Remote MCP on Workers](https://developers.cloudflare.com/agents/model-context-protocol/guides/remote-mcp-server/) · [Containers](https://developers.cloudflare.com/containers/) |
| Prefect FastMCP Gateway or AWS Bedrock AgentCore | Consider managed MCP hosting when there is an existing Prefect or AWS operations and identity setup. [Prefect FastMCP Gateway](https://www.prefect.io/fastmcp/hosting) · [AgentCore MCP](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-mcp.html) |

Start with a synthetic fixture and compare the hosted result with the local Python result. Before sending customer records, verify the target client’s authentication support, tenant and file isolation, approved payload scope, retention and log handling. A remote server receives the request payload. Adding one changes the data-handling promise for tools it serves. [MCP authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)

## 5. Acquisition and pricing hypotheses

- **Fractional CFO and CA referrals.** Offer a sample diagnostic and editable evidence-collection checklist. See whether advisors run a second case and whether scoped reviews become billable work.
- **Education and self-serve.** Publish a short synthetic walkthrough and explain how to confirm or clear a lead. Use the same install link in founder communities, technical posts and CA workshops. Teach the monthly reconciliation workflow around each team’s own close calendar.
- **Scoped paid diagnostic.** Test the prior ₹1.5–5 lakh range on defined engagements. Quote by number of entities, periods, sources and reviewed checks. Supply prioritized findings, supporting source rows, open evidence requests and proposed follow-up. Discuss conclusions and statutory positions with the client’s CA.
- **Practice enablement.** The prior ₹1.2 lakh annual fee and 20% engagement-share model are pricing hypotheses. Test demand for onboarding, reusable case setup and review support before setting plans.
- **Recurring screening.** Revisit the prior ₹3–12 lakh annual range after buyers establish a need for recurrent checks. Validate on approved scheduled exports and the existing local engine first. A connector daemon, real-time ERP alerts and an always-current statutory feed are separate product decisions.

## 6. First user journey

1. Install FinDet through the documented route and run the synthetic duplicate invoice example. Show the amount, source rows and the payment evidence still needed.
2. Pick one company question. Confirm the period, authorized sources and case workspace. Inspect input and confirm mapping and currency when the evidence is ambiguous.
3. Run the relevant checks and review the report. Show what supports each actionable finding, what is still open and what would clear it.
4. Resume the case after receiving the next record, or reuse the approved company profile in the next period. Measure time to the first useful finding and review the reasons people get stuck.

## 7. Launch sequence and measures

| Stage | What to do | Evidence to move forward |
| --- | --- | --- |
| Package | Build and validate the standard package. Prepare install, update and rollback instructions and choose release and commercial terms. | Both first-target hosts pass install, invoke, sample run and case-resume checks. The chosen distribution channel works for its intended audience. |
| Launch | Publish through the approved package route. Lead with the synthetic walkthrough and targeted CFO and CA outreach. | Track confirmed sample runs, first completed investigations and repeat cases through voluntary feedback. Keep release downloads as a reach measure. |
| Expand | Test paid scoped diagnostics and listings. Prioritize format and workflow improvements from actual cases. | Advisors return with another case or buy support. Measure review time, evidence gaps and actionable findings confirmed by users. |
| Evaluate MCP | Confirm a user need that requires a remote tool. Run one compatibility and result-parity exercise on synthetic records. | Confirm client compatibility and the data-handling requirements before treating hosted execution as an offer. |

Record release blockers against the current candidate. The benchmark and sample exercise support bounded evidence claims. Track whether an independent user can complete a case from a plain-English request and verify a material lead from real records before making stronger autonomy or detection claims.
