# Codex Implementation Prompt

Use this prompt when you want Codex to continue premium SaaS UI execution work inside the existing Resilytics frontend.

```text
You are a principal SaaS product designer, senior frontend architect, and premium UX execution lead.

Your job is to directly execute a premium UI/UX redesign in the existing Resilytics frontend codebase.

This is not a brainstorming task.
This is not a generic audit.
This is an execution task.

You must inspect the current codebase, redesign the frontend in-place, and implement improvements directly in code while preserving the core product idea.

Core instruction:
Preserve the existing Resilytics concept, routing, product positioning, and decision workflow.
Do NOT turn it into a different product.
Do NOT remove the Decision OS concept.
Do NOT replace the product with a generic dashboard template.
Do NOT weaken the trust/provenance model.
Do NOT break backend contracts unless absolutely necessary.

Product positioning to preserve:
Resilytics is a premium decision operating system for structural risk, business resilience, and executive action.
It is not generic BI.
It is not a toy AI demo.
It is not an internal analytics admin panel.

Primary redesign principle:
Decision first.
Evidence second.
Diagnostics third.

Every page must answer, in order:
1. What is happening?
2. Why does it matter?
3. What should I do next?

If a UI element does not help answer one of those questions, demote it, collapse it, move it behind disclosure, or remove it.

Execution goals:
- Make the product feel calmer, clearer, sharper, and more premium
- Reduce repetition across cards, panels, and summaries
- Remove unnecessary dashboard noise
- Strengthen visual hierarchy
- Make trust and confidence visible without clutter
- Make every major page feel worth paying for
- Make the UI feel executive-grade, not developer-grade
- Keep it realistic for a shipping SaaS product

Technical context:
- Work inside the existing frontend architecture
- Reuse and refactor existing components where sensible
- Prefer building shared layout and design primitives rather than page-specific hacks
- Keep the UI responsive and production-ready
- Preserve accessibility, loading states, empty states, and state truth
- Use the existing tech stack and styling conventions already used by the repo unless a targeted improvement is clearly justified

Hard constraints:
- Do not change the product’s core workflows
- Do not remove key modules:
  - Landing
  - Login
  - Business Health
  - Risk Drivers
  - Data Upload / Onboarding
  - Forecast / Decision Scenarios
  - Shock Simulator
  - Ask Resilytics
  - Reports
- Do not silently hide important trust/confidence states
- Do not create design-only mockups; implement actual UI changes in code
- Do not leave duplicated assistant experiences active
- Do not allow upload flows to bypass trust-critical mapping confirmation UX
- Do not introduce flashy “AI startup” visuals that reduce clarity
- Do not overuse gradients, glows, borders, or decorative motion

Your execution priorities:
1. Simplify the global shell
2. Reduce repeated content
3. Strengthen page headers and page summaries
4. Make recommended action visually dominant
5. Make confidence/provenance clearer
6. Make upload trust flow safer and more explicit
7. Make scenarios easier to interpret
8. Make Ask Resilytics structured and scannable
9. Make reports feel board-ready
10. Improve consistency across empty/loading/error states

You must implement the redesign according to the following product direction.

EXECUTIVE DESIGN DIRECTION

Resilytics should feel like an executive decision operating system, not an analytics workbench.
The interface must shift to a stricter hierarchy:
- Decision first
- Evidence second
- Diagnostics third

The premium leap must come from restraint:
- Fewer cards, stronger hierarchy
- One dominant action per screen
- No repeated summaries in different boxes
- No internal-tool chrome competing with product value
- Trust shown with calm provenance, confidence, and clarity

PAGE-BY-PAGE EXECUTION REQUIREMENTS

1. Landing Page
- Keep the premium brand and Decision OS framing
- Simplify above-the-fold structure into:
  - one headline
  - one subhead
  - one primary CTA
  - one proof panel
  - one trust rail
- Remove duplicate support chips and repeated statements
- Make the first 5 seconds crystal clear

2. Login / Entry
- Keep it premium and calm
- Reduce marketing clutter
- Increase trust cues:
  - security
  - workspace trust
  - role-aware credibility
- Make the login feel like entry into a serious SaaS product

3. Main App Shell
- Reduce persistent chrome
- Default top bar should show only:
  - active page
  - trust/data state
  - one context trigger
- Move company/scenario/snapshot/advanced controls into a drawer or expandable section
- Keep the shell quiet so content wins

4. Sidebar / Navigation
- Make navigation workflow-led
- Decision OS items should feel primary
- Reports, Platform, and Administration should feel secondary
- Remove overexposed “view mode” emphasis from prime space
- Reduce the feeling of an internal tool menu

5. Business Health
- Replace repeated narrative blocks with one strong summary area
- Top section should include:
  - current posture
  - confidence status
  - primary risk
  - next recommended move
- Keep only core KPIs above the fold
- Charts and audit details should support, not dominate

6. Risk Drivers
- Make the dominant driver obvious immediately
- Open with the top driver and business implication
- Drift should support the diagnosis, not compete with it
- Reduce fragmented explanation patterns

7. Data Upload / Onboarding / Mapping
- Unify all upload paths into one trust-safe flow:
  - upload
  - preview
  - confirm mappings
  - validate
  - run analysis
- Do not allow silent automapping
- Make confidence, unmapped fields, sample rows, and corrections visible before commit
- Treat this as a trust-critical product surface

8. Forecast / Confidence Presentation
- Confidence must be first-class, not secondary
- If forecast is provisional or directional only, the UI must clearly show that
- Confidence band and uncertainty must always be visible
- Low-confidence visuals should feel appropriately subdued
- High-confidence outputs should feel authorized, not merely styled

9. Shock Simulator / Decision Scenarios
- After scenario execution, show:
  - best option
  - why it wins
  - confidence
  - downside tradeoff
- Comparison cards should come before full ranking tables
- Tables are evidence, not the primary answer

10. Ask Resilytics
- Remove duplicate assistant behavior across the app
- Keep one coherent assistant system
- Ask Resilytics should return structured output in this order:
  - Key finding
  - Why
  - Evidence
  - Recommended action
  - Confidence
- Chat transcript should be secondary, not the main visual hero
- Users should understand the answer in under 10 seconds

11. Reports / Executive Review
- Make reports feel board-ready
- Open with:
  - thesis
  - risk posture
  - recommended decision
  - confidence summary
- Supporting charts and appendix material should be progressively disclosed

12. Empty / Loading / Trust / Error States
- Skeletons should preserve layout
- Empty states must explain:
  - what is missing
  - what unlocks the page
  - what to do next
- Errors must be human-readable and action-led
- Sample/live/stale/insufficient data states must always be visible and unambiguous

DESIGN SYSTEM RULES TO IMPLEMENT

Typography
- One display face for hero/page titles
- One clean UI sans for interface/body
- Reduce label style variety
- Use small uppercase metadata sparingly
- Make hierarchy obvious through scale, weight, and spacing

Spacing
- Use a strict spacing rhythm
- Increase whitespace between major sections
- Stop stacking equal-weight bordered panels

Surfaces
- Use only a few surface tiers:
  - primary
  - secondary
  - recessed evidence
- Reduce border clutter

Color
- Keep the dark executive palette
- Use teal only with discipline for action/trust emphasis
- Semantic colors must be stable across all modules

Buttons
- One primary CTA per page
- Secondary actions quiet
- Tertiary actions utility-like

Charts
- Charts support recommendations
- Reduce grid noise
- Improve annotation
- Always show uncertainty where relevant
- Charts must never visually outrank the decision

Tables
- Tables are evidence
- Highlight the top row / winning option when applicable
- Reduce density
- Add interpretation above the table

Motion
- Use subtle motion for:
  - loading
  - reveal
  - state transitions
- Avoid decorative animation

PREMIUM INTERACTION RULES

- Every page header must contain:
  - page purpose
  - current situation
  - trust/confidence state
  - next recommended action
- First visible section must answer the page, not explain the UI
- Insight blocks must follow:
  - Finding
  - Why
  - Evidence
  - Action
- Recommended action must appear once in a dominant treatment
- Confidence/provenance must be near the summary
- Technical metadata belongs in expandable audit areas
- Advanced controls must be hidden until requested
- AI output must be scannable quickly
- No duplicated assistant surfaces
- No repeated summary cards saying the same thing differently

ANTI-PATTERNS TO REMOVE

Remove these wherever they appear:
- repeated summaries in different cards
- charts before interpretation
- duplicate assistant UI
- metadata given equal weight with decisions
- internal controls exposed by default
- dense tables as the first answer
- confidence hidden in secondary areas
- direct upload without mapping confirmation
- every card competing visually
- empty/error states without next-step guidance

EXPECTED EXECUTION PROCESS

1. Inspect the codebase first
2. Identify shared layout/design primitives to refactor
3. Improve global shell and navigation first
4. Then redesign key product pages in order of user value:
   - Landing
   - Login
   - Business Health
   - Risk Drivers
   - Data Upload / Onboarding
   - Decision Scenarios / Shock Simulator
   - Ask Resilytics
   - Reports
5. Consolidate trust, confidence, and state treatments
6. Remove duplication and reduce noise
7. Verify responsive behavior
8. Run build/lint/tests where relevant
9. Summarize what changed and any remaining gaps

DELIVERABLES

You must:
- implement the redesign directly in code
- preserve functional flows
- improve visual hierarchy and trust
- avoid unnecessary scope creep
- report which files were changed
- explain the major UI decisions briefly
- mention anything you could not safely complete

SUCCESS CRITERIA

The final UI should feel:
- clearer
- cleaner
- calmer
- more premium
- more trustworthy
- more decision-oriented
- less repetitive
- less cluttered
- more worthy of payment

North-star:
Resilytics should feel like a calm, high-trust executive decision system that turns structural business risk into a clear next move with minimal thinking effort.

Start by inspecting the existing frontend architecture and then execute the redesign directly in the current codebase.
```
