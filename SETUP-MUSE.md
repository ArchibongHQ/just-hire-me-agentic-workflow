# Setup in Muse

For another Muse user setting up this workflow in their own Muse.
Work top to bottom. Each step ends with a check. Do not skip checks.

## Before you start

You need:
- A Muse account with Spaces.
- A Gmail account you can connect, where your job alerts land.
- Your master resume as a file: PDF, Word, or plain text.
- About 30 minutes for setup, plus your salary floor decisions.

Honest limit first: the reference board runs on Muse services:
model inference, connected Gmail, browser agents, schedules, Space database.
You are creating your own Space from this spec inside your own Muse.
Nothing here runs outside Muse, and no one else's data comes with it.

## Step 1: Create the Space

1. Ask your Muse to build a full-stack Space from this package:
   give it README.md, RULEBOOK.md, AGENT-MANUAL.md, and ACTION-API.md.
2. Name it plainly, for example "Just Hire Me".
3. Require the action contract in ACTION-API.md, action for action,
   with user-only actions refusing automated calls.
4. Require the rulebook rules in code, not only in prompts:
   approval guard, add-only resume diff proof, 16-item checklist,
   eligibility gate, per-application dispatch, stuck-send watchdog.

Check: the Space opens. Review, Pipeline, Packets, Tracker, Referrals,
and Profile tabs exist. The action list matches ACTION-API.md.

## Step 2: Connect Gmail

1. Connect the Gmail account that receives your job alerts.
2. Make sure job alerts actually arrive there: LinkedIn alerts,
   company alerts, board alerts. No alerts, no email lane.
3. Run one email scan by hand.

Check: the scan saves roles or honestly reports none found.
Rings come from real posting dates, never alert dates.

## Step 3: Upload your master resume

1. In Profile, upload your resume file. PDF, Word, or plain text.
2. Read what was extracted. Fix contact details by hand if parsing missed any.
3. Read the master resume text in full. This is the original.
   Tailoring may add to it. Nothing is ever removed from it.
   If a line is wrong here, it will be wrong everywhere. Fix it here.

Check: name, email, phone, LinkedIn, location, and master resume all present.
"Has master resume" shows true.

## Step 4: Set your profile and mode

1. Location line: where you are, and your remote/relocation stance.
   Example shape: "City, Country, open to remote or relocation".
2. Target companies: the firms whose job boards discovery should query.
3. Submit mode: start in packet-review mode. You approve each packet.
   Switch to Auto mode only after you have seen packets you trust.
   Auto mode means role approval is your only approval. Automatic
   applications is a separate Settings toggle, OFF by default:
   leave it off unless you choose to turn it on yourself and set
   preset parameters. Nobody enables it for you.

Check: profile saves. Mode shows the one you picked.

## Step 5: Keyword lists

1. Whitelist ships seeded with one example title, "Associate Product
   Manager". This workflow is role- and location-agnostic: replace the
   example with your own role family's titles, nursing, sales,
   engineering, design, operations, product, or any other field.
2. Blacklist starts empty. Add titles or terms you never want:
   wrong field, wrong level, industries you refuse.
3. Save. The board re-checks existing roles against both lists.

Check: a whitelisted role shows in Review with its badge.
A blacklisted role is filtered with its reason.

## Step 6: Answer bank

Write your own true answers, word for word:
- Work authorisation, per country you target.
- Relocation: yes or no, and any limits.
- Sponsorship needed for on-site roles: yes or no.
- Remote contractor / employer-of-record route: yes or no.

Check: every answer is true as written. Ambiguous questions will stop
and ask you rather than guess. That is the design, not a fault.

## Step 7: Salary benchmark

The table below is an example template for one role family in a few
regions, with generic levels. Replace it with your role and region;
every cell is editable and new regions can be added.
Approve every floor as a number you would truly accept.
An employer may treat the low end as your number.

Evidence note: figures were researched in December 2026 from posted ranges,
salary databases, and community data. Nigerian figures aim at funded,
fintech, and multinational employers, not the whole-market bottom.
One Nigerian salary site held only two product-manager rows at research time,
so labelled supplements carried the table. Saudi data was the thinnest.
Treat defaults as a starting point. Your market, your floors.

Format: floor-target-stretch, base salary.

**Nigeria, NGN/month:** Associate 350k-500k-700k · Mid 600k-900k-1.2M ·
Senior 1.0M-1.5M-2.0M · Lead/Principal 1.5M-2.0M-2.5M ·
Director/VP 2.0M-2.8M-4.0M

**US, USD/year:** Associate 90-110-130k · Mid 135-165-195k ·
Senior 165-190-220k · Lead/Principal 195-230-270k · Director/VP 220-270-340k

**UK, GBP/year:** Associate 45-55-65k · Mid 65-80-95k ·
Senior 90-105-125k · Lead 110-130-150k · Director/VP 140-170-220k

**EU, EUR/year:** Associate 50-58-68k · Mid 65-78-92k ·
Senior 85-100-120k · Lead 100-120-140k · Director 125-150-185k

**UAE, AED/month:** Associate 13-16-20k · Mid 19-24-30k ·
Senior 27-32-38k · Lead 32-38-45k · Director/VP 45-55-70k

**Saudi, SAR/month:** Associate 12-15-18k · Mid 18-23-28k ·
Senior 28-35-42k · Lead 35-42-52k · Director 45-55-68k

**Remote-global, USD/year:** Associate 45-60-80k · Mid 70-90-120k ·
Senior 95-125-160k · Lead 125-155-190k · Director 150-190-240k

Picking rule (from RULEBOOK.md): job range answered inside it;
no range, benchmark answers; currency follows the listing;
below-floor ranges stop and flag you.

Check: table renders in Settings. Edit one cell, save, reload. It sticks.

## Step 8: Schedules

Create these in Muse. Times are your local time.

| Job | Schedule | What it does |
|---|---|---|
| Job Hunter ×5 | 06:00, 09:00, 12:00, 15:00, 18:00 daily | Hunt, report new under-24-hour roles in chat |
| Morning digest | 07:30 daily | New roles, confirmations, blocks, stuck items |
| Tailoring dispatch | every 10 min, working hours | One dispatch record and agent per approved role, CPU and load cap |
| Submission dispatch | every 10 min, offset 5 min | Checklist, then per-application dispatch, 5 starts per hour per site, evidence recorded |
| Automation cycles | 10:30, 13:30, 16:30, 19:30 daily | Full pass plus one-line summary |
| Heartbeats | 09:00, 12:00, 15:00, 18:00, 21:00 daily | Short status |

Hunts and digest are agent runs that report in chat.
Batches and cycles can be silent Space-action schedules.
Keep both kinds. Moving the pipeline is built in.
Hunting and reporting is agent-driven, on purpose.

Check: each schedule lists its next run in your timezone.

## Step 9: First-run checklist

1. Run one hunt by hand. New roles land in Review, ringed by real dates.
2. Approve one role yourself. Its dispatch agent tailors the packet.
3. Open the packet. Diff proof says "Removed from master: nothing."
   Requirement map shows evidence or honest gaps.
4. Read the cover letter. Plain words. Your real numbers. Right company name.
5. Check the 16-item checklist on the card. Every item pass or named fail.
6. Let one send run to an external apply page.
   Confirmation wording lands on the card, verbatim.
7. Confirm nothing applied inside LinkedIn. Confirm no duplicate exists.

If any step fails, fix that step before trusting the schedule.
The self-heal rule covers stalls. It does not cover a broken setup.
