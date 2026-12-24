# Setting up the team in each project

Install once per PC (see README.md); then in each project do these three steps. They take about
5 minutes a project, or ask the team to do it: open the project and run
`claude --agent orchestrator`, then say "set up the project profile for the agent team".

1. Add a **Project profile** to the project's `CLAUDE.md` (template: PROJECT-TEMPLATE.md, also
   installed at `~/.claude/agent-kit/PROJECT-TEMPLATE.md`).
2. List private paths in `.claude/private-paths.txt` (one regex per line). The guard hook then
   blocks any commit that includes them.
3. Optional: put tailored copies of agents in the project's `.claude/agents/`. A project agent with
   the same name replaces the shared one there (Trade OS does this for all 18, with quant-validator in place of domain-validator).

## Starting points per project

These are guesses from the project names; correct them in each profile.

| Project | Likely private data | Correctness checks to list | Agents that matter most |
|---|---|---|---|
| Gym OS | member names, phones, health notes, payments | membership start/expiry and renewals, freeze days, attendance counts, GST on fees | domain-validator, security-auditor, designer |
| Short Film | unreleased script, cast contacts, contracts | scene and shot numbering, schedule vs locations, budget totals | product-manager, researcher, feature-planner, docs-writer (no code: skip coder/qa/deployer) |
| Restaurant OS | customer phones, staff pay, supplier prices | order states, KOT to bill match, GST 5% vs 18%, split bills, stock deduction per recipe | domain-validator, qa-tester, performance-engineer (rush hour) |
| Broker OS | client KYC (PAN, Aadhaar), deals, commissions | commission splits, brokerage and taxes, deal stages, follow-up dates | security-auditor, domain-validator |
| Shaadi OS | guest lists with phones, vendor contracts, budgets | guest counts per event, RSVP states, vendor payments vs budget, date and venue clashes | domain-validator, designer |
| CA Firm OS | client PAN, GST returns, bank statements, ITR files | GST/TDS rates and due dates, financial year April-March, invoice numbering, rounding | security-auditor (very high), domain-validator, researcher (rules change) |
| REA | property owners' and buyers' contacts, deal terms (check what REA covers) | listing states, prices and areas (sq ft vs sq m), commission, site-visit dates | domain-validator, designer |
| Cafe Order OS | customer phones, payment refs | cart totals, taxes, discounts, order states, idempotent payment callbacks | domain-validator, security-auditor (payments), qa-tester |
| Trade OS | data/, holdings, .env, local configs | look-ahead, holdout, survivorship, costs (quant-validator) | already set up with its own 18 agents |
| Abhijit Workspace OS | personal notes, tokens for connected apps | sync conflicts, dates and reminders, nothing deleted silently | security-auditor, platform-engineer, docs-writer |
